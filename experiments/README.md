# Paper experiments

`run_experiments.py` produces Table II, Table VI and the grading metrics.

## Run on Kaggle

1. Sign in at kaggle.com and verify your phone number (needed for GPU and internet).
2. Join the "APTOS 2019 Blindness Detection" competition and accept its rules.
3. Download **IDRiD "A. Segmentation"** from IEEE DataPort and upload it to Kaggle as a private dataset.
4. Optional: add Messidor-2 as another private dataset, with `images/` and `messidor_data.csv`.
5. New notebook. Settings: Accelerator **GPU**, Internet **on**. Add the datasets as inputs.
6. Upload `run_experiments.py` as an input too, then run this cell, replacing each path with
   the one shown in the notebook's Input panel:

```
!python /kaggle/input/YOUR-CODE/run_experiments.py \
  --idrid-seg "/kaggle/input/YOUR-IDRID" \
  --aptos "/kaggle/input/YOUR-APTOS" \
  --messidor "/kaggle/input/YOUR-MESSIDOR" \
  --out /kaggle/working/results
```

Leave out `--messidor` if you do not have it. Use **Save Version > Save & Run All** so the run
continues with the browser closed. Download `results/tables.md` and `results/results.json`.

Add `--seeds 1 2 3` for mean ± standard deviation. It takes about three times as long.

## Choices made here that the paper must match

| Item | Choice |
|---|---|
| Segmentation model | U-Net with ResNet-34 encoder, ImageNet weights |
| Input | CLAHE, long side 1440 px, 512 px patches |
| Vessel suppression | Morphological black-hat mask removes MA and haemorrhage predictions |
| Optic disc suppression | Separate U-Net trained on IDRiD disc masks removes exudate predictions |
| Grader | ResNet-50, 384 px, trained on APTOS |
| Lesion-feature fusion | Area, count and peak probability per lesion, joined before the final layer |
| IDRiD split | 44 train, 10 validation, official 27 test |
| APTOS split | 365 validation, 365 test, rest training |

If Section IV of the paper says something different, change the code or the text before using
the numbers.
