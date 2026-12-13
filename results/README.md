# Results

Kaggle run, Version 1: finished successfully in 22,775.5 s (6 h 19 min) on a Tesla T4, one seed (42).

| File | What it is |
|---|---|
| `tables.md` | Setup, Table II, Table VI and grading metrics, copied from what the script printed at the end of the run |
| `training_log.txt` | Per-epoch loss and validation scores, and progress messages, from the run log |
| `paper_results.md` | Filled paper tables, setup paragraph and discussion text |
| `SEER_whitepaper.pdf` | Technical whitepaper |

Not in this folder yet: `results.json` (thresholds, per-variant IoU and AUPR, confusion matrices) and the
trained model checkpoints. Both are in the output of the private Kaggle notebook.

Validation scores in the log were used to pick checkpoints. They are not test results.
