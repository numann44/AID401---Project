# Matched experimental results

| System | Correct | EM | Unanswered | Model calls | Median seconds | Total minutes |
|---|---:|---:|---:|---:|---:|---:|
| A | 16/30 | 53.3% | 0 | 30 | 37.7 | 17.7 |
| B | 13/30 | 43.3% | 13 | 120 | 110.1 | 53.0 |
| C | 13/30 | 43.3% | 13 | 122 | 125.0 | 64.2 |

| System | Group | Correct | Unanswered | Scale-only recoverable errors |
|---|---|---:|---:|---:|
| A | direct | 10/15 | 0 | 4 |
| A | arithmetic | 6/15 | 0 | 2 |
| B | direct | 6/15 | 6 | 1 |
| B | arithmetic | 7/15 | 7 | 0 |
| C | direct | 6/15 | 6 | 1 |
| C | arithmetic | 7/15 | 7 | 0 |

| System | Crop calls | OCR calls | Calculator requests executed | Charged tool attempts | Questions reread |
|---|---:|---:|---:|---:|---:|
| A | 0 | 0 | 0 | 0 | 0 |
| B | 30 | 30 | 8 | 98 | 0 |
| C | 32 | 32 | 8 | 100 | 2 |

| Comparison | Corrected | Lost | Net correct |
|---|---:|---:|---:|
| B-A | 4 | 7 | -3 |
| C-A | 4 | 7 | -3 |
| C-B | 0 | 0 | +0 |

Unanswered items score zero. The scale diagnostic changes only the submitted scale on an incorrect answer.

Tool attempts include rejected actions. Executed requests count calls at the agent interface. The calculator also checks feasibility internally during validation.

[All paired predictions](paired.csv) · [Scores, recorded actions and crop paths](comparison.json)
