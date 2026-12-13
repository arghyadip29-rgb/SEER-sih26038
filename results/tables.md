# Results

## Setup
```
{
  "smoke": false,
  "gpu": "Tesla T4",
  "gpu_memory_gb": 15.6,
  "python": "3.13.16",
  "pytorch": "2.11.0+cu130",
  "seeds": [
    42
  ],
  "optimiser": "AdamW, weight decay 1e-4, cosine schedule",
  "segmentation": {
    "model": "U-Net, ResNet-34 encoder (ImageNet)",
    "loss": "BCE + Dice",
    "long_side": 1440,
    "patch": 512,
    "batch": 8,
    "epochs": 60,
    "lr": 0.0001
  },
  "grading": {
    "model": "ResNet-50 (ImageNet)",
    "loss": "class-weighted cross-entropy",
    "input": 384,
    "batch": 32,
    "epochs": 20,
    "lr": 0.0001
  }
}
```

## Table II. Lesion segmentation, IDRiD test set (per-lesion models with suppression)

| Lesion | Dice | IoU | AUPR |
|---|---|---|---|
| Microaneurysm | 0.2837 | 0.1653 | 0.1538 |
| Haemorrhage | 0.5997 | 0.4282 | 0.5492 |
| Hard exudate | 0.8074 | 0.6769 | 0.8692 |
| Soft exudate | 0.6543 | 0.4862 | 0.5883 |

## Table VI. Ablation

| Variant | MA Dice | HE Dice | EX Dice | SE Dice | Accuracy (%) |
|---|---|---|---|---|---|
| Single multi-class U-Net | 0.4780 | 0.6335 | 0.7982 | 0.6304 | 81.92 |
| Per-lesion models | 0.4657 | 0.6429 | 0.8074 | 0.6543 | 81.92 |
| + vessel and optic disc suppression | 0.2837 | 0.5997 | 0.8074 | 0.6543 | 81.92 |
| + lesion-feature fusion in the grader | 0.2837 | 0.5997 | 0.8074 | 0.6543 | 83.29 |

Accuracy is 5-grade accuracy on the held-out APTOS images. The first three rows share the
image-only grader, because segmentation does not feed into it. The fourth row changes only
the grader, so its Dice values equal the third row's.

## Grading detail

| Grader | Set | n | Accuracy (%) | QWK | Referable sens. (%) | Referable spec. (%) | AUC |
|---|---|---|---|---|---|---|---|
| image_only | test | 365 | 81.92 | 0.9099 | 96.62 | 93.09 | 0.9881 |
| fusion | test | 365 | 83.29 | 0.9032 | 92.57 | 96.31 | 0.9918 |
