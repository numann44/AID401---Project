# Annual change and scale verification on six development questions

Single-pass Qwen (A), the single-crop agent (B) and the agent with reinspection (C) each scored 1/6 on official Exact Match. The two agents answered the same two questions and left the other four unanswered. Each recovered the correct scale on American Tower and lost the correct Guidewire answer. All three systems scored 1/3 on direct readings and 0/3 on arithmetic. [Per-question scores and traces](comparison.json)

| System | Correct | Unanswered | Model calls | Tool calls | Time over six questions |
|---|---:|---:|---:|---:|---:|
| A | 1/6 | 0 | 6 | 0 | 2 min 36 s |
| B | 1/6 | 4 | 26 | 22 | 17 min 59 s |
| C | 1/6 | 4 | 26 | 22 | 20 min 53 s |

B and C ran again from the source PDFs with the updated verifier. A used the saved predictions for the same six questions. The model, projector, prompts, generation parameters and input pages were the same as in the previous pilot. The first crop image matched across the two agents and both pilots on each question. We checked page and crop hashes when producing the comparison.

On AMCON, the previous agents used 2019 as the starting year and returned −27.66%. Both updated agents read 1,164,000 under 2018 and 1,609,000 under 2019. After the verifier flagged the order, each agent submitted the 2018 source first. The verifier also flagged the unsupported thousands scale. The visible income tax expense row has a dollar sign in each year column. Neither the OCR nor the printed amounts establish a thousands heading. Both agents continued to request a calculation and exhausted the tool budget. Each received zero for the unanswered question. Using the two displayed amounts in chronological order gives +38.23%. This manual check is separate from the measured predictions. [Single-crop trace](../../dev30-B-a60b89d7dafb/items/b90cdd4cf5316c3d6fe8526bcc656332.json) · [Full-agent trace](../../dev30-C-7a97196e6355/items/b90cdd4cf5316c3d6fe8526bcc656332.json)

AMCON was the only question on which either agent's final answer changed. On BCE the new verifier reported both missing unit evidence and reversed operands. C repeated its calculation request and stopped. C selected a second region on this question in the previous pilot. Across the updated six, C used one crop per question. [BCE trace](../../dev30-C-7a97196e6355/items/bdfc0977405c56bdb17094d78bd52243.json) · [Previous pilot](../db8e38c29ad9/pilot.md)
