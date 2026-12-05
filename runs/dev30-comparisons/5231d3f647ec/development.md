# Development comparison and selection for the held-out experiment

On the 30 development questions, single-pass Qwen (A) scored 16/30 and both agents (B and C) scored 13/30. Each agent gained one correct arithmetic answer relative to A (7/15 versus 6/15) and lost four direct readings on net (6/15 versus 10/15). A answered all 30 questions. Each agent left 13 unanswered, and 6 of the 7 correct baseline answers it lost were abstentions. [Results by group and tool usage](results.md) · [Paired predictions](paired.csv)

## What changed during development

On the same IDs, the previous agents scored 9/30. The revised agents gained four arithmetic answers and retained every previously correct answer. On AMCON they corrected the year order and used the common currency of the two printed cells to calculate 38.23%. On the deferred tax assets question they ordered the annual values 553 and 577 and obtained 4.34%. Recognition of the printed $M and €m headings recovered the UK revenue change of 9.7 million and the average investment income of 559 million. The B and C pilots and the 30-question comparison used development data, including the examples used to diagnose these issues. [Previous comparison](../6d848a984ebf/development.md) · [Six-question pilot](../../dev6-comparisons/5231d3f647ec/comparison.json)

## System effect and reinspection

Relative to A, C corrected four answers and lost seven, for a net change of −3/30 (−10 percentage points). On the goodwill question, A returned the acquisition figure of 1,758 million. B and C read the 7,155 million closing balance. Their source checks accepted the year and magnitude while missing the requested acquisition column. Other failures involved missing unit or year evidence, incomplete operands, and a reference that used a rounded prose figure.

B and C had identical first-crop hashes on all 30 questions. C rendered a second distinct region on two. A wider view of the rights-outstanding table added a useful unit heading, but C still claimed a millions scale. On the forfeited-shares question the next region supplied insufficient year and scale evidence. Both ended unanswered. B and C submitted identical final predictions for all 30 questions. The measured incremental effect of enabling reinspection was zero on this set. [Source review and decision traces](source-review.md)

## Separate heading-removal control

On American Tower, the regular C run read the 2018 heading, the shares-in-thousands caption and 439,606, and answered correctly. In a separate run we clipped the top of its first chosen view from page y = 0.073 to 0.190, keeping the same bottom at 0.327. OCR still found 439,606 but could confirm neither 2018 nor the thousands caption. C requested another inspection after receiving both messages. It requested the footprint of its original view. The loop tracks requested regions, so the no-progress rule stopped the run before another crop was rendered. C abstained. This intervention is excluded from all development scores and timing totals. [Regular observation](../../dev30-C-985d1706171d/items/62cc75239e8cda1ae5668c5d3a7adb27.json) · [Intervention and model response](../../heading-controls/d581c25e60e2/item.json)

## Arithmetic conditional on the selected operands

Fourteen of A's fifteen arithmetic workings explicitly specified the operands and operation. On that subset, using the saved answer scale, A scored 6/14 and Python scored 8/14 using the same inputs. The two differences were the BCE arithmetic error and AMCON's output precision. Source selection, units and unsupported answers also affect the end-to-end results. [Workings, replays and the excluded question](../../calculator-checks/dev30-same-operands.json)

## Training examples with the selected configuration

C reproduced the two training answers. On Black Knight it read 37.8 million. On KEMET it used the calculator to subtract 2,870 thousand from 977 thousand and returned −1,893 thousand. These records are outside dev30. [Training metrics](../../train2-C-dcdaab72827d/metrics.json) · [KEMET trace](../../train2-C-dcdaab72827d/items/7928b32690d0fee58874309708bd6d09.json)

## Frozen design

The selected agents use the same weights, projector, full-page image, crop renderer, OCR, structured decision prompts, calculator and verification code. B can attempt one crop and C up to three under the five-attempt budget. The development analysis supports keeping the corrected operand and scale handling. It also documents the cost in answer coverage. The preselected test contains 50 direct readings and 50 arithmetic questions. Its primary comparison uses official Exact Match, counts unanswered items in the denominator, and pairs all three systems by question ID. [Development configurations and final fingerprints](../../../experiments/final-freeze.json)

The C run resumed from seven completed items. All seven files retained their original SHA-256 digests after the remaining 23 finished. Timing totals sum recorded per-question durations and exclude the break between sessions.
