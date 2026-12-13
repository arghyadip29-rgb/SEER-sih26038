"""SEER paper experiments: IDRiD lesion segmentation, ablation, DR grading.

    python run_experiments.py --idrid-seg "<A. Segmentation>" --aptos <aptos dir> \
        [--messidor <messidor dir>] --out results

Finished stages are saved in --out and skipped on rerun, so an interrupted
session can be resumed with the same command.

Protocol
  * IDRiD IDs 55-81 are the test set. 10 of the 54 training images are held out
    for choosing the best epoch and the decision threshold.
  * APTOS is split stratified into train / 365 validation / 365 test.
  * Test sets are only scored with the checkpoint and threshold chosen on
    validation. Messidor-2 is never used for any choice.
  * Dice, IoU and AUPR are pooled over all test pixels, at the original
    resolution of the fundus crop.
"""
import argparse
import json
import platform
import random
import re
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision
from sklearn.metrics import cohen_kappa_score, confusion_matrix, roc_auc_score
from sklearn.model_selection import train_test_split
from torch.utils.data import DataLoader, Dataset

LESIONS = ["MA", "HE", "EX", "SE"]
NAMES = {"MA": "Microaneurysm", "HE": "Haemorrhage", "EX": "Hard exudate", "SE": "Soft exudate"}
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
BINS = 1000
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def seed_all(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def to_tensor(rgb):
    return torch.from_numpy(((rgb.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1).copy())


def fundus_box(rgb):
    ys, xs = np.where(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) > 15)
    if len(ys) == 0:
        return 0, rgb.shape[0], 0, rgb.shape[1]
    return ys.min(), ys.max() + 1, xs.min(), xs.max() + 1


def read_rgb(path):
    img = cv2.imread(str(path))
    if img is None:
        raise FileNotFoundError(f"Cannot read image {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def resize_long(img, long_side, interp=cv2.INTER_AREA):
    s = long_side / max(img.shape[:2])
    return cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=interp)


def clahe(rgb):
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


# ───────────────────────── IDRiD segmentation data ─────────────────────────

def index_idrid(root):
    images, masks = {}, {}
    for p in Path(root).rglob("*"):
        m = re.fullmatch(r"IDRiD_(\d{2})\.(jpg|jpeg|png)", p.name, re.I)
        if m:
            images[int(m.group(1))] = p
        m = re.fullmatch(r"IDRiD_(\d{2})_(MA|HE|EX|SE|OD)\.(tif|tiff|png)", p.name, re.I)
        if m:
            masks[(int(m.group(1)), m.group(2).upper())] = p
    if not images or not masks:
        raise SystemExit(f"No IDRiD segmentation images/masks under {root}")
    return images, masks


def load_case(i, images, masks):
    """Fundus crop at original resolution and its 5 masks (4 lesions + optic disc)."""
    rgb = read_rgb(images[i])
    y0, y1, x0, x1 = fundus_box(rgb)
    gt = []
    for key in LESIONS + ["OD"]:
        if (i, key) in masks:
            m = cv2.imread(str(masks[(i, key)]), cv2.IMREAD_UNCHANGED)
            if m.ndim == 3:
                m = m[..., :3].max(axis=2)
            gt.append((m > 0)[y0:y1, x0:x1])
        else:  # IDRiD ships no file when the lesion is absent
            gt.append(np.zeros((y1 - y0, x1 - x0), bool))
    return rgb[y0:y1, x0:x1], np.stack(gt, axis=2)


def prepare(ids, images, masks, long_side):
    out = {}
    for i in ids:
        rgb, gt = load_case(i, images, masks)
        small = resize_long(rgb, long_side)
        h, w = small.shape[:2]
        m = np.stack([cv2.resize(gt[..., c].astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_AREA) > 64
                      for c in range(gt.shape[2])], axis=2)
        out[i] = (clahe(small), m.astype(np.uint8))
    return out


class Patches(Dataset):
    def __init__(self, data, ids, channels, size, per_image):
        self.data, self.ids, self.channels, self.size = data, ids, channels, size
        self.n = len(ids) * per_image

    def __len__(self):
        return self.n

    def __getitem__(self, k):
        img, mask = self.data[self.ids[k % len(self.ids)]]
        mask = mask[..., self.channels]
        s = self.size
        pad_h, pad_w = max(0, s - img.shape[0]), max(0, s - img.shape[1])
        if pad_h or pad_w:
            img = np.pad(img, ((0, pad_h), (0, pad_w), (0, 0)))
            mask = np.pad(mask, ((0, pad_h), (0, pad_w), (0, 0)))
        h, w = img.shape[:2]
        ys, xs = np.where(mask.any(axis=2))
        if len(ys) and random.random() < 0.7:  # mostly sample around lesions
            j = random.randrange(len(ys))
            y = int(np.clip(ys[j] - random.randrange(s), 0, h - s))
            x = int(np.clip(xs[j] - random.randrange(s), 0, w - s))
        else:
            y, x = random.randrange(h - s + 1), random.randrange(w - s + 1)
        a, m = img[y:y + s, x:x + s], mask[y:y + s, x:x + s]
        turns = random.randrange(4)
        a, m = np.rot90(a, turns), np.rot90(m, turns)
        if random.random() < 0.5:
            a, m = a[:, ::-1], m[:, ::-1]
        a = np.clip(a.astype(np.float32) * random.uniform(0.85, 1.15), 0, 255)
        return to_tensor(a), torch.from_numpy(m.transpose(2, 0, 1).astype(np.float32).copy())


# ───────────────────────────────── U-Net ───────────────────────────────────

def conv_block(i, o):
    return nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(True),
                         nn.Conv2d(o, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(True))


class UNet(nn.Module):
    def __init__(self, out_channels, pretrained):
        super().__init__()
        e = torchvision.models.resnet34(weights="IMAGENET1K_V1" if pretrained else None)
        self.stem = nn.Sequential(e.conv1, e.bn1, e.relu)
        self.pool = e.maxpool
        self.layers = nn.ModuleList([e.layer1, e.layer2, e.layer3, e.layer4])
        self.up = nn.ModuleList([conv_block(512 + 256, 256), conv_block(256 + 128, 128),
                                 conv_block(128 + 64, 64), conv_block(64 + 64, 64)])
        self.head = nn.Sequential(conv_block(64, 32), nn.Conv2d(32, out_channels, 1))
        nn.init.constant_(self.head[1].bias, -4.0)  # lesions are rare

    def forward(self, x):
        size = x.shape[2:]
        skips = [self.stem(x)]
        y = self.pool(skips[0])
        for layer in self.layers:
            y = layer(y)
            skips.append(y)
        y = skips.pop()
        for block in self.up:
            s = skips.pop()
            y = block(torch.cat([F.interpolate(y, size=s.shape[2:], mode="bilinear", align_corners=False), s], 1))
        return self.head(F.interpolate(y, size=size, mode="bilinear", align_corners=False))


@torch.no_grad()
def predict_full(model, img, size):
    """Sliding-window probabilities, shape C x H x W."""
    model.eval()
    h, w = img.shape[:2]
    padded = np.pad(img, ((0, max(0, size - h)), (0, max(0, size - w)), (0, 0)))
    x = to_tensor(padded)
    H, W = x.shape[1:]
    step = size * 3 // 4
    starts = lambda n: sorted(set(list(range(0, n - size + 1, step)) + [n - size]))
    total, count = None, torch.zeros((H, W))
    for y0 in starts(H):
        for x0 in starts(W):
            p = torch.sigmoid(model(x[None, :, y0:y0 + size, x0:x0 + size].to(DEVICE)))[0].float().cpu()
            if total is None:
                total = torch.zeros((p.shape[0], H, W))
            total[:, y0:y0 + size, x0:x0 + size] += p
            count[y0:y0 + size, x0:x0 + size] += 1
    return (total / count)[:, :h, :w].numpy()


# ───────────────────────────── Pixel metrics ───────────────────────────────

class PixelStats:
    def __init__(self):
        self.pos = np.zeros(BINS, np.int64)
        self.neg = np.zeros(BINS, np.int64)

    def add(self, prob, truth):
        b = np.minimum((prob * BINS).astype(np.int32), BINS - 1)
        self.pos += np.bincount(b[truth], minlength=BINS)
        self.neg += np.bincount(b[~truth], minlength=BINS)

    def curves(self):  # index 0 = highest threshold
        return np.cumsum(self.pos[::-1]).astype(float), np.cumsum(self.neg[::-1]).astype(float)

    def aupr(self):
        tp, fp = self.curves()
        if tp[-1] == 0:
            return float("nan")
        precision = tp / np.maximum(tp + fp, 1)
        recall = tp / tp[-1]
        return float(np.sum(np.diff(np.concatenate([[0], recall])) * precision))

    def best_threshold(self):
        tp, fp = self.curves()
        dice = 2 * tp / np.maximum(tp + fp + tp[-1], 1)
        return (BINS - 1 - int(np.argmax(dice))) / BINS

    def at(self, threshold):
        k = int(round(threshold * BINS))
        tp, fp = self.pos[k:].sum(), self.neg[k:].sum()
        fn = self.pos[:k].sum()
        return {"dice": float(2 * tp / max(2 * tp + fp + fn, 1)),
                "iou": float(tp / max(tp + fp + fn, 1)),
                "aupr": self.aupr()}


# ────────────────────────── Segmentation training ──────────────────────────

def train_unet(tag, channels, data, train_ids, val_ids, args, seed, out):
    ckpt = out / f"seg_{tag}.pt"
    seed_all(seed)
    model = UNet(len(channels), not args.smoke).to(DEVICE)
    if ckpt.exists():
        model.load_state_dict(torch.load(ckpt, map_location=DEVICE))
        return model
    loader = DataLoader(Patches(data, train_ids, channels, args.patch, args.patches_per_image),
                        batch_size=args.seg_batch, shuffle=True, num_workers=args.workers, drop_last=True)
    opt = torch.optim.AdamW(model.parameters(), lr=args.seg_lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.seg_epochs)
    scaler = torch.amp.GradScaler(enabled=DEVICE == "cuda")
    best = -1.0
    part = ckpt.with_suffix(".part")  # renamed only when training finishes
    for epoch in range(args.seg_epochs):
        model.train()
        running = 0.0
        for x, y in loader:
            x, y = x.to(DEVICE), y.to(DEVICE)
            with torch.autocast(DEVICE, enabled=DEVICE == "cuda"):
                logits = model(x)
            logits = logits.float()
            p = torch.sigmoid(logits)
            dice = 1 - (2 * (p * y).sum((0, 2, 3)) + 1) / ((p + y).sum((0, 2, 3)) + 1)
            loss = F.binary_cross_entropy_with_logits(logits, y) + dice.mean()
            opt.zero_grad()
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            running += loss.item()
        sched.step()
        if (epoch + 1) % args.val_every == 0 or epoch + 1 == args.seg_epochs:
            stats = [PixelStats() for _ in channels]
            for i in val_ids:
                img, mask = data[i]
                prob = predict_full(model, img, args.patch)
                for c, ch in enumerate(channels):
                    stats[c].add(prob[c], mask[..., ch].astype(bool))
            score = float(np.nanmean([s.aupr() for s in stats]))
            score = 0.0 if np.isnan(score) else score
            print(f"[{tag}] epoch {epoch + 1} loss {running / max(len(loader), 1):.3f} val AUPR {score:.4f}", flush=True)
            if score > best:
                best = score
                torch.save(model.state_dict(), part)
    part.replace(ckpt)
    model.load_state_dict(torch.load(ckpt, map_location=DEVICE))
    return model


# ───────────────────────── Vessel / disc suppression ───────────────────────

def vessel_mask(rgb):
    """Dark, elongated structures in the green channel (morphological black-hat)."""
    k = max(7, max(rgb.shape[:2]) // 90) | 1
    hat = cv2.morphologyEx(rgb[..., 1], cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    _, binary = cv2.threshold(hat, 0, 255, cv2.THRESH_OTSU)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    min_area = max(rgb.shape[:2]) ** 2 // 7000
    keep = [i for i in range(1, n)
            if stats[i, cv2.CC_STAT_AREA] >= min_area
            and stats[i, cv2.CC_STAT_AREA] / (stats[i, cv2.CC_STAT_WIDTH] * stats[i, cv2.CC_STAT_HEIGHT]) < 0.35]
    return np.isin(labels, keep)


def disc_mask(od_model, img, size):
    binary = (predict_full(od_model, img, size)[0] > 0.5).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    if n <= 1:
        return np.zeros(img.shape[:2], bool)
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return cv2.dilate((labels == largest).astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)


def suppress(prob, lesion, vessels, disc):
    out = prob.copy()
    out[vessels if lesion in ("MA", "HE") else disc] = 0  # red lesions: vessels; bright: disc
    return out


# ───────────────────────── Segmentation experiments ────────────────────────

def run_segmentation(args, seed, out):
    images, masks = index_idrid(args.idrid_seg)
    all_train = sorted(i for i in images if i <= 54)
    test_ids = sorted(i for i in images if i > 54)
    if not args.smoke and (len(all_train), len(test_ids)) != (54, 27):
        raise SystemExit(f"Expected 54 train / 27 test IDRiD images, found {len(all_train)} / {len(test_ids)}")
    train_ids, val_ids = train_test_split(all_train, test_size=2 if args.smoke else 10, random_state=seed)
    data = prepare(all_train + test_ids, images, masks, args.seg_size)

    multi = train_unet("multi", [0, 1, 2, 3], data, train_ids, val_ids, args, seed, out)
    single = {l: train_unet(l, [c], data, train_ids, val_ids, args, seed, out) for c, l in enumerate(LESIONS)}
    od = train_unet("OD", [4], data, train_ids, val_ids, args, seed, out)

    variants = ["multi", "per_lesion", "suppressed"]

    def probabilities(i):
        img = data[i][0]
        vessels, disc = vessel_mask(img), disc_mask(od, img, args.patch)
        joint = predict_full(multi, img, args.patch)
        res = {v: {} for v in variants}
        for c, l in enumerate(LESIONS):
            own = predict_full(single[l], img, args.patch)[0]
            res["multi"][l] = joint[c]
            res["per_lesion"][l] = own
            res["suppressed"][l] = suppress(own, l, vessels, disc)
        return res

    val_stats = {v: {l: PixelStats() for l in LESIONS} for v in variants}
    for i in val_ids:
        probs = probabilities(i)
        for v in variants:
            for c, l in enumerate(LESIONS):
                val_stats[v][l].add(probs[v][l], data[i][1][..., c].astype(bool))
    thresholds = {v: {l: val_stats[v][l].best_threshold() for l in LESIONS} for v in variants}

    test_stats = {v: {l: PixelStats() for l in LESIONS} for v in variants}
    for i in test_ids:
        probs = probabilities(i)
        _, truth = load_case(i, images, masks)
        h, w = truth.shape[:2]
        for v in variants:
            for c, l in enumerate(LESIONS):
                full = cv2.resize(probs[v][l], (w, h), interpolation=cv2.INTER_LINEAR)
                test_stats[v][l].add(full, truth[..., c])
        print(f"scored IDRiD test image {i}", flush=True)

    metrics = {v: {l: test_stats[v][l].at(thresholds[v][l]) for l in LESIONS} for v in variants}
    return {"metrics": metrics, "thresholds": thresholds, "n_train": len(train_ids),
            "n_val": len(val_ids), "n_test": len(test_ids)}, single, od


# ──────────────────────────────── Grading ──────────────────────────────────

def grade_image(rgb, size):
    """Fundus crop, square resize, local-average colour normalisation."""
    y0, y1, x0, x1 = fundus_box(rgb)
    img = cv2.resize(rgb[y0:y1, x0:x1], (size, size), interpolation=cv2.INTER_AREA)
    return cv2.addWeighted(img, 4, cv2.GaussianBlur(img, (0, 0), size / 30), -4, 128)


def lesion_features(path, single, od, thresholds, args):
    rgb = read_rgb(path)
    y0, y1, x0, x1 = fundus_box(rgb)
    img = clahe(resize_long(rgb[y0:y1, x0:x1], args.seg_size))
    fundus = max(int((img.max(axis=2) > 15).sum()), 1)
    vessels, disc = vessel_mask(img), disc_mask(od, img, args.patch)
    feats = []
    for l in LESIONS:
        p = suppress(predict_full(single[l], img, args.patch)[0], l, vessels, disc)
        binary = (p >= thresholds[l]).astype(np.uint8)
        feats += [np.log1p(1000 * binary.sum() / fundus),
                  np.log1p(cv2.connectedComponents(binary)[0] - 1),
                  float(np.percentile(p, 99.9))]
    return feats


class Grades(Dataset):
    def __init__(self, images, feats, labels, augment):
        self.images, self.feats, self.labels, self.augment = images, feats, labels, augment

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, i):
        img = self.images[i]
        if self.augment:
            h, w = img.shape[:2]
            matrix = cv2.getRotationMatrix2D((w / 2, h / 2), random.uniform(-180, 180), random.uniform(0.9, 1.1))
            img = cv2.warpAffine(img, matrix, (w, h), borderValue=(128, 128, 128))
            if random.random() < 0.5:
                img = img[:, ::-1]
        return to_tensor(img), torch.from_numpy(self.feats[i]), int(self.labels[i])


class Grader(nn.Module):
    def __init__(self, n_features, pretrained):
        super().__init__()
        self.backbone = torchvision.models.resnet50(weights="IMAGENET1K_V2" if pretrained else None)
        self.backbone.fc = nn.Identity()
        self.head = nn.Sequential(nn.Dropout(0.3), nn.Linear(2048 + n_features, 5))

    def forward(self, x, f):
        return self.head(torch.cat([self.backbone(x), f], 1))


@torch.no_grad()
def grade_probs(model, ds, args):
    model.eval()
    out = [torch.softmax(model(x.to(DEVICE), f.to(DEVICE)), 1).cpu()
           for x, f, _ in DataLoader(ds, batch_size=args.grade_batch, num_workers=args.workers)]
    return torch.cat(out).numpy()


def grade_metrics(y, probs, threshold):
    pred = probs.argmax(1)
    truth = y >= 2
    score = probs[:, 2:].sum(1)
    ref = score >= threshold
    tp, fn = int((ref & truth).sum()), int((~ref & truth).sum())
    tn, fp = int((~ref & ~truth).sum()), int((ref & ~truth).sum())
    both = truth.any() and (~truth).any()
    return {"n": int(len(y)), "accuracy": float((pred == y).mean()),
            "qwk": float(cohen_kappa_score(y, pred, weights="quadratic", labels=range(5))),
            "sensitivity": tp / max(tp + fn, 1), "specificity": tn / max(tn + fp, 1),
            "auc": float(roc_auc_score(truth, score)) if both else float("nan"),
            "tp": tp, "tn": tn, "fp": fp, "fn": fn, "threshold": float(threshold),
            "confusion_matrix": confusion_matrix(y, pred, labels=range(5)).tolist()}


def train_grader(tag, sets, n_features, args, seed, out):
    ckpt = out / f"grader_{tag}.pt"
    seed_all(seed)
    model = Grader(n_features, not args.smoke).to(DEVICE)
    if ckpt.exists():
        model.load_state_dict(torch.load(ckpt, map_location=DEVICE))
        return model
    train, val = sets
    counts = np.bincount(train.labels, minlength=5)
    weights = torch.tensor(np.sqrt(counts.sum() / (5 * np.maximum(counts, 1))), dtype=torch.float32).to(DEVICE)
    loader = DataLoader(train, batch_size=args.grade_batch, shuffle=True, num_workers=args.workers, drop_last=True)
    opt = torch.optim.AdamW(model.parameters(), lr=args.grade_lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.grade_epochs)
    scaler = torch.amp.GradScaler(enabled=DEVICE == "cuda")
    best = -2.0
    part = ckpt.with_suffix(".part")
    for epoch in range(args.grade_epochs):
        model.train()
        for x, f, y in loader:
            with torch.autocast(DEVICE, enabled=DEVICE == "cuda"):
                loss = F.cross_entropy(model(x.to(DEVICE), f.to(DEVICE)), y.to(DEVICE), weight=weights)
            opt.zero_grad()
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
        sched.step()
        pred = grade_probs(model, val, args).argmax(1)
        kappa = float(cohen_kappa_score(val.labels, pred, weights="quadratic", labels=range(5)))
        kappa = -1.0 if np.isnan(kappa) else kappa
        print(f"[grader {tag}] epoch {epoch + 1} val QWK {kappa:.4f}", flush=True)
        if kappa > best:
            best = kappa
            torch.save(model.state_dict(), part)
    part.replace(ckpt)
    model.load_state_dict(torch.load(ckpt, map_location=DEVICE))
    return model


def load_set(paths, labels, single, od, thresholds, args, cache):
    images = [grade_image(read_rgb(p), args.grade_size) for p in paths]
    if cache.exists():
        feats = np.load(cache)
    else:
        rows = []
        for k, p in enumerate(paths):
            rows.append(lesion_features(p, single, od, thresholds, args))
            if (k + 1) % 100 == 0:
                print(f"lesion features {k + 1}/{len(paths)}", flush=True)
        feats = np.array(rows, np.float32)
        np.save(cache, feats)
    return images, feats, np.asarray(labels)


def run_grading(args, seed, out, single, od, thresholds):
    root = Path(args.aptos)
    table = pd.read_csv(root / "train.csv")
    holdout = 10 if args.smoke else 365
    rest, test = train_test_split(table, test_size=holdout, stratify=table.diagnosis, random_state=seed)
    train, val = train_test_split(rest, test_size=holdout, stratify=rest.diagnosis, random_state=seed)

    splits = {}
    for name, frame in (("train", train), ("val", val), ("test", test)):
        paths = [root / "train_images" / f"{i}.png" for i in frame.id_code]
        splits[name] = load_set(paths, frame.diagnosis.to_numpy(), single, od, thresholds, args,
                                out / f"features_{name}.npy")
    if args.messidor:
        mroot = Path(args.messidor)
        m = pd.read_csv(mroot / "messidor_data.csv")
        m = m[(m.adjudicated_gradable == 1) & m.adjudicated_dr_grade.notna()]
        paths = [mroot / "images" / n for n in m.image_id]
        splits["messidor2"] = load_set(paths, m.adjudicated_dr_grade.astype(int).to_numpy(), single, od,
                                       thresholds, args, out / "features_messidor2.npy")

    mu = splits["train"][1].mean(0)
    sigma = splits["train"][1].std(0) + 1e-6

    results = {"n_train": len(train), "n_val": len(val), "n_test": len(test)}
    for tag, use_features in (("image_only", False), ("fusion", True)):
        def dataset(name, augment=False):
            images, feats, labels = splits[name]
            f = ((feats - mu) / sigma).astype(np.float32) if use_features else np.zeros((len(labels), 0), np.float32)
            return Grades(images, f, labels, augment)

        sets = dataset("train", True), dataset("val")
        model = train_grader(tag, sets, 12 if use_features else 0, args, seed, out)
        # referral threshold: highest one keeping >= 92% sensitivity on validation
        val_scores = grade_probs(model, sets[1], args)[:, 2:].sum(1)
        positives = np.sort(val_scores[sets[1].labels >= 2])[::-1]
        threshold = positives[int(np.ceil(0.92 * len(positives))) - 1] if len(positives) else 0.5
        results[tag] = {}
        for name in ("test", "messidor2"):
            if name in splits:
                ds = dataset(name)
                results[tag][name] = grade_metrics(ds.labels, grade_probs(model, ds, args), threshold)
    return results


# ──────────────────────────────── Report ───────────────────────────────────

def summarise(values, scale=1.0):
    v = np.array(values, float) * scale
    digits = 2 if scale == 100 else 4
    if len(v) == 1:
        return f"{v[0]:.{digits}f}"
    return f"{v.mean():.{digits}f} ± {v.std(ddof=1):.{digits}f}"


def write_report(runs, setup, out):
    seg = [r["segmentation"] for r in runs]
    grd = [r["grading"] for r in runs]
    acc = lambda tag: summarise([g[tag]["test"]["accuracy"] for g in grd], 100)

    lines = ["# Results" + ("  (SMOKE TEST: meaningless numbers, do not use)" if setup["smoke"] else ""), "",
             "## Setup", "```", json.dumps(setup, indent=2), "```", "",
             "## Table II. Lesion segmentation, IDRiD test set (per-lesion models with suppression)", "",
             "| Lesion | Dice | IoU | AUPR |", "|---|---|---|---|"]
    for l in LESIONS:
        cells = [summarise([s["metrics"]["suppressed"][l][k] for s in seg]) for k in ("dice", "iou", "aupr")]
        lines.append(f"| {NAMES[l]} | {' | '.join(cells)} |")

    lines += ["", "## Table VI. Ablation", "",
              "| Variant | MA Dice | HE Dice | EX Dice | SE Dice | Accuracy (%) |", "|---|---|---|---|---|---|"]
    rows = [("Single multi-class U-Net", "multi", "image_only"),
            ("Per-lesion models", "per_lesion", "image_only"),
            ("+ vessel and optic disc suppression", "suppressed", "image_only"),
            ("+ lesion-feature fusion in the grader", "suppressed", "fusion")]
    for label, variant, grader in rows:
        cells = [summarise([s["metrics"][variant][l]["dice"] for s in seg]) for l in LESIONS]
        lines.append(f"| {label} | {' | '.join(cells)} | {acc(grader)} |")
    lines += ["", "Accuracy is 5-grade accuracy on the held-out APTOS images. The first three rows share the",
              "image-only grader, because segmentation does not feed into it. The fourth row changes only",
              "the grader, so its Dice values equal the third row's.", "",
              "## Grading detail", "",
              "| Grader | Set | n | Accuracy (%) | QWK | Referable sens. (%) | Referable spec. (%) | AUC |",
              "|---|---|---|---|---|---|---|---|"]
    for tag in ("image_only", "fusion"):
        for name in grd[0][tag]:
            g = [x[tag][name] for x in grd]
            lines.append(f"| {tag} | {name} | {g[0]['n']} | {summarise([m['accuracy'] for m in g], 100)} | "
                         f"{summarise([m['qwk'] for m in g])} | {summarise([m['sensitivity'] for m in g], 100)} | "
                         f"{summarise([m['specificity'] for m in g], 100)} | {summarise([m['auc'] for m in g])} |")
    (out / "tables.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps({"setup": setup, "runs": runs}, indent=2), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--idrid-seg", required=True)
    p.add_argument("--aptos", required=True)
    p.add_argument("--messidor")
    p.add_argument("--out", default="results")
    p.add_argument("--seeds", type=int, nargs="+", default=[42])
    p.add_argument("--smoke", action="store_true", help="tiny run to check the code; numbers are meaningless")
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()

    full = dict(seg_size=1440, patch=512, patches_per_image=8, seg_batch=8, seg_epochs=60, val_every=5,
                seg_lr=1e-4, grade_size=384, grade_batch=32, grade_epochs=20, grade_lr=1e-4)
    tiny = dict(seg_size=192, patch=128, patches_per_image=1, seg_batch=2, seg_epochs=1, val_every=1,
                seg_lr=1e-4, grade_size=64, grade_batch=4, grade_epochs=1, grade_lr=1e-4)
    for k, v in (tiny if args.smoke else full).items():
        setattr(args, k, v)
    if DEVICE == "cpu" and not args.smoke:
        raise SystemExit("No GPU found. Turn on a GPU runtime, or use --smoke to check the code.")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    gpu = torch.cuda.get_device_properties(0) if DEVICE == "cuda" else None
    setup = {"smoke": args.smoke, "gpu": gpu.name if gpu else "none",
             "gpu_memory_gb": round(gpu.total_memory / 1e9, 1) if gpu else 0,
             "python": platform.python_version(), "pytorch": torch.__version__, "seeds": args.seeds,
             "optimiser": "AdamW, weight decay 1e-4, cosine schedule",
             "segmentation": {"model": "U-Net, ResNet-34 encoder (ImageNet)", "loss": "BCE + Dice",
                              "long_side": args.seg_size, "patch": args.patch, "batch": args.seg_batch,
                              "epochs": args.seg_epochs, "lr": args.seg_lr},
             "grading": {"model": "ResNet-50 (ImageNet)", "loss": "class-weighted cross-entropy",
                         "input": args.grade_size, "batch": args.grade_batch,
                         "epochs": args.grade_epochs, "lr": args.grade_lr}}

    runs = []
    for seed in args.seeds:
        seed_dir = out / f"seed_{seed}"
        seed_dir.mkdir(exist_ok=True)
        segmentation, single, od = run_segmentation(args, seed, seed_dir)
        grading = run_grading(args, seed, seed_dir, single, od, segmentation["thresholds"]["suppressed"])
        runs.append({"seed": seed, "segmentation": segmentation, "grading": grading})
        write_report(runs, setup, out)
    print((out / "tables.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
