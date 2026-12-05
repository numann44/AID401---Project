# Six-question comparison of single-pass Qwen and two agents

**All three systems scored 1/6 (16.7%) on official TAT-DQA Exact Match.** The single-pass model answered Guidewire correctly. Each agent recovered the correct scale on American Tower and lost one correct answer by abstaining on Guidewire. C, which can re-examine the page, made the same final prediction as the single-crop agent B on every question. [Per-question records](comparison.json)

We took the first three questions of each task group in the frozen dev30 order. B and C used the same model, questions, source pages, OCR, calculator and five-call tool budget. The first crop had an identical PNG hash for B and C on all six questions. We took A’s predictions from its saved single-pass run on the same items. [Selected questions](../../../data/manifests/dev6.jsonl)

| System | Direct reading | Arithmetic | Unanswered | Model / tool calls | Median time per question | Total time for six questions |
|---|---:|---:|---:|---:|---:|---:|
| A · Single pass | 1/3 | 0/3 | 0 | 6 / 0 | 25 s | 2 min 36 s |
| B · Single crop | 1/3 | 0/3 | 3 | 24 / 20 | 131 s | 13 min 18 s |
| C · Reinspection available | 1/3 | 0/3 | 3 | 26 / 21 | 137 s | 15 min 17 s |

| Question | Reference | A prediction | B and C prediction |
|---|---:|---:|---:|
| Guidewire · Increase in valuation allowance | 2.9 million | 2,900 thousand ✓ | Unanswered |
| AMCON · Percentage change in income tax expense | 38.23% | 38.2% | −27.66% |
| CalAmp · Total assets as reported | 64,509 thousand | 64,509 (scale omitted) | Unanswered |
| BCE · Percentage change in real estate fair value | 25.07% | 25.73% | Unanswered |
| American Tower · 2018 basic weighted average common shares outstanding | 439,606 thousand | 439,606 (scale omitted) | 439,606 thousand ✓ |
| Teekay LNG · 2018 income from vessel operations | 148.6 million | 148,599 thousand | 148,599 thousand |

## What happened when C re-examined the BCE page?

In the first crop, Qwen read 948 under 2019 and 758 under 2018 from the “Real estate” row. The verifier rejected the calculation request because the unit and scale lacked supporting evidence. B repeated its request and stopped. C responded by selecting another region. The second image showed pension plan and cash flow text below the table. It provided no unit evidence that could be tied to the real estate row. By C’s last calculation request, it had used all five tool calls and abstained. This was the only actual re-read across the six questions. [B trace](../../dev30-B-cb1c2986df5b/items/bdfc0977405c56bdb17094d78bd52243.json) · [C trace](../../dev30-C-2be7afa2d141/items/bdfc0977405c56bdb17094d78bd52243.json)

## Error analysis

- **AMCON.** Both agents read the two correct amounts. The percentage-change operation expects the old value first. The agents supplied the 2019 value of 1,609,000 first and obtained −27.66%. Replaying the same values in 2018-to-2019 order gave 38.23%. The OCR scale check also accepted the trailing “,000” in each amount as evidence of a “thousand” heading. The wrong percentage in this example came from the reversed periods. [Decision, source values and calculation](../../dev30-C-2be7afa2d141/items/b90cdd4cf5316c3d6fe8526bcc656332.json)
- **Guidewire and CalAmp.** The bottom paragraph of the Guidewire page states the increase directly as 2.9 million. The agents attempted a difference using table values and failed the unit check. For CalAmp, the three required items were 19,373, 22,626 and 22,510. The agents included only the first in their evidence. [Guidewire source page](../../../data/pages/dev/fa6d3bb564fd09c1211f53e9836af30d.pdf) · [CalAmp decisions](../../dev30-C-2be7afa2d141/items/57a4cd6f338a31c541e3a8489caf7bea.json)
- **American Tower and Teekay.** On American Tower, the “shares in thousands” heading supplied the scale for the value the agents read. On Teekay, all three systems correctly read 148,599 thousand dollars from the table. The paragraph on the same page rounds the figure to 148.6 million, the form used by the reference. Official Exact Match scored all three answers as zero. [American Tower decision](../../dev30-C-2be7afa2d141/items/62cc75239e8cda1ae5668c5d3a7adb27.json) · [Teekay source page](../../../data/pages/dev/65284013fe496c70e2976333eeb4abae.pdf)

This pilot covers six development questions. A’s score of 16/30 covers the full development set and is a separate measurement. At the end of the pilot, the full dev30 results for B and C and the final 100-question test results were still pending.
