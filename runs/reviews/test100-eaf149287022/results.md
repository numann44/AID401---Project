# test100 evaluation results

| System | Correct | Exact Match | Direct | Arithmetic | Unanswered | Model calls | Tool actions | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 52/100 | 52.0% | 33/50 | 19/50 | 0 | 100 | 0 | 40.1 |
| B | 65/100 | 65.0% | 35/50 | 30/50 | 0 | 307 | 228 | 141.7 |
| C | 66/100 | 66.0% | 35/50 | 31/50 | 0 | 433 | 341 | 200.4 |

| Comparison | Corrected | Lost | Net correct |
|---|---:|---:|---:|
| B-A | 14 | 1 | +13 |
| C-A | 15 | 1 | +14 |
| C-B | 1 | 0 | +1 |

Questions with a second inspection in C: 55. Predictions changed: 1. Newly source-supported answers: 3.

Counts and timings include the shared steps of each system. Summing the three systems' timings would count the shared full-page response and first inspection more than once.

| System | Errors corrected by changing only the scale | Answers supported by the agent's source check | Correct among supported |
|---|---:|---:|---:|
| A | 24 | n/a | n/a |
| B | 16 | 30 | 27 |
| C | 16 | 33 | 30 |

The scale diagnostic holds the submitted number fixed and tries the other official scale labels. It does not alter the scores above.

[All paired answers](paired.csv) · [Action counts and per-system metrics](comparison.json)
