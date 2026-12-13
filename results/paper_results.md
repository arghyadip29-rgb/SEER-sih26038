# Section V results

Source: Kaggle run, Version 1 (finished successfully in 6 h 19 min, one seed, 42).

## Table II. Lesion segmentation, IDRiD test set (27 images)

Per-lesion models with vessel and optic disc suppression.

| Lesion | Dice | IoU | AUPR |
|---|---|---|---|
| Microaneurysm (MA) | 0.2837 | 0.1653 | 0.1538 |
| Haemorrhage (HE) | 0.5997 | 0.4282 | 0.5492 |
| Hard exudate (EX) | 0.8074 | 0.6769 | 0.8692 |
| Soft exudate (SE) | 0.6543 | 0.4862 | 0.5883 |

## Table VI. Ablation

| Variant | MA Dice | HE Dice | EX Dice | SE Dice | Accuracy (%) |
|---|---|---|---|---|---|
| Single multi-class U-Net | 0.4780 | 0.6335 | 0.7982 | 0.6304 | 81.92 |
| Per-lesion models | 0.4657 | 0.6429 | 0.8074 | 0.6543 | 81.92 |
| + vessel and optic disc suppression | 0.2837 | 0.5997 | 0.8074 | 0.6543 | 81.92 |
| + lesion-feature fusion in the grader | 0.2837 | 0.5997 | 0.8074 | 0.6543 | 83.29 |

Note for the caption: the first three rows share one image-only grader, because segmentation does not feed into it. The fourth row changes only the grader.

## Setup paragraph

All models were implemented in PyTorch 2.11 and trained on an NVIDIA Tesla T4 GPU (16 GB). We used the AdamW optimiser (learning rate 1e-4, weight decay 1e-4) with a cosine schedule and a single random seed (42). Lesion segmentation used U-Nets with ImageNet-pretrained ResNet-34 encoders, trained for 60 epochs on 512 x 512 patches (batch size 8) from images resized to a long side of 1440 pixels, with a combined binary cross-entropy and Dice loss. The IDRiD training set was split into 44 training and 10 validation images, and the 27 official test images were used only for testing. The grader was an ImageNet-pretrained ResNet-50 with 384 x 384 inputs, trained for 20 epochs (batch size 32) with class-weighted cross-entropy. APTOS 2019 was split into 2,932 training, 365 validation and 365 held-out test images.

## Grading detail (365 held-out APTOS images)

| Grader | Accuracy (%) | QWK | Referable sensitivity (%) | Referable specificity (%) | AUC |
|---|---|---|---|---|---|
| Image only | 81.92 | 0.9099 | 96.62 | 93.09 | 0.9881 |
| With lesion features | 83.29 | 0.9032 | 92.57 | 96.31 | 0.9918 |

## Suggested discussion text

Separate per-lesion models gave higher Dice than the single multi-class network for haemorrhages, hard exudates and soft exudates, but not for microaneurysms. Vessel and optic disc suppression did not help: it left exudate scores unchanged and lowered Dice for microaneurysms (0.4657 to 0.2837) and haemorrhages (0.6429 to 0.5997). Adding lesion features to the grader raised five-grade accuracy from 81.92% to 83.29% (299 to 304 of 365 images), while quadratic weighted kappa fell slightly (0.9099 to 0.9032). Referable-DR sensitivity fell from 96.62% to 92.57% and specificity rose from 93.09% to 96.31%. With one seed and a test set of this size, we do not consider the accuracy difference conclusive.

## Before submitting

- Remove the Messidor-2 external validation claim. It was not run.
- Check the rest of the paper for any claim that suppression or feature fusion improves results. These numbers do not support the first and only weakly support the second.
- APTOS contains some duplicate images and they were not removed, so grading scores may be somewhat optimistic.
