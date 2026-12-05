# December 2 development checkpoint

**Completed December 2.** C resumed from the seven saved records and finished all 30. The seven files retained their original hashes. A scored 16/30, B 13/30 and C 13/30. [Selected settings](final-freeze.json) · [Development results](../runs/dev30-comparisons/5231d3f647ec/results.md)

## Earlier checkpoint

The local model server and experiment runner were stopped at the user's request after C saved a complete question. All run locks were free. Each stored record was parsed and matched to its frozen development question ID. The manifest and current inference source hashes match the three configurations.

| Variant | Run directory | Records saved | Official Exact Match |
|---|---|---:|---:|
| A | `runs/dev30-A-500dd8f158ff` | 30/30 | 16/30 |
| B | `runs/dev30-B-2c8e329bf0d3` | 30/30 | 13/30 |
| C | `runs/dev30-C-985d1706171d` | 7/30 | Pending |

The seven C records are the frozen six-question pilot and the completed Other assets question `ae0d4d4941416b140157a13d393cfe23`. The runner resumes the remaining 23 questions with the same configuration.

```sh
caffeinate -i .venv/bin/python -u scripts/run_agent.py --variant C --split dev30
.venv/bin/python scripts/compare_dev6.py runs/dev30-A-500dd8f158ff runs/dev30-B-2c8e329bf0d3 runs/dev30-C-985d1706171d --full-dev --verify-images
.venv/bin/python scripts/report_comparison.py runs/dev30-comparisons/5231d3f647ec/comparison.json
```

Before the held-out run, review the paired errors against the development pages, run the separate heading-removal control with `scripts/run_heading_control.py runs/dev30-C-985d1706171d` and recheck the two training examples. Record the final settings and source snapshot in `experiments/final-freeze.json` and verify with `scripts/check_final.py`. The projection of final run directory names in the README is for the selected candidate. The test experiment has not started.
