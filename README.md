# Agentic Financial Document QA with Numerical Verification

On the frozen 100-question TAT-DQA test sample, the full agent scored **66/100** and the same single-pass Qwen model scored **52/100**. [Final comparison and source checks](#final-comparison) · [Policy selection and development results](#selected-policy-and-results)

Can a visual agent answer numerical questions more accurately if it can re-examine a financial report and verify its arithmetic? We compare three versions of the same Qwen model on TAT-DQA. A answers from the full page in one pass. B selects one region and can use a calculator. C can select another region after receiving feedback.

The initial setup uses two single-page reports from the training split. The Black Knight question asks for 2019 contract assets from one table cell. The KEMET question asks for the change in an investment between two years. For the baseline, Qwen receives the full page image and the original English question in one call. The answer key and annotated images are reserved for scoring and human review.

## Project guide

| Stage | Implementation and evidence |
|---|---|
| 1. Prepare inputs | [Model files and checksums](models/README.md), [asset downloader](scripts/fetch_assets.py), [split selection](scripts/prepare_splits.py), [frozen question lists](data/manifests/) |
| 2. Establish the baseline | [Single-pass Qwen runner](scripts/run_examples.py), [development predictions](runs/dev30-A-500dd8f158ff/predictions.json) |
| 3. Build tools | [PDF cropping](scripts/document_tools.py), [Vision OCR](scripts/ocr_crop.swift), [financial calculator](scripts/financial_tools.py), [source verification](scripts/review_evidence.py) |
| 4. Develop the agent | [Review loop](scripts/run_review.py), [crop and review decisions](scripts/review_agent.py), [development comparison](experiments/review-selection.json) |
| 5. Freeze and evaluate | [Selected policy and source archive](experiments/review-policies/25cf00fa1094/), [paired final results](runs/reviews/test100-eaf149287022/paired.csv), [error analysis](runs/reviews/test100-eaf149287022/error-analysis.md) |
| 6. Run the demo | [Browser demo instructions](#run-the-live-browser-demo), [interface](demo/), [local server](scripts/serve_demo.py), [inference worker](scripts/live_demo_worker.py) |
| 7. Read the report | [Final report (PDF)](report/aid401-final-report.pdf), [editable report (DOCX)](report/aid401-final-report.docx) |

## Run on an Apple Silicon Mac

The setup uses Python 3.12 and llama.cpp with Metal support. If needed, install them with `brew install python@3.12 llama.cpp`. The local model server uses port 8140.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/fetch_assets.py
.venv/bin/python scripts/prepare_examples.py
.venv/bin/python scripts/mark_training_evidence.py
caffeinate -i .venv/bin/python scripts/run_examples.py
```

The download script fetches the two model files, the training JSON and ZIP files, and the official evaluator’s two Python modules from pinned revisions. It verifies their checksums. The total download is approximately 6.96 GB. Subsequent runs reuse the local files.

The preparation script extracts the two PDFs and renders pages with a long edge of approximately 1,600 pixels. `data/manifests/train2.jsonl` contains only the question, identifiers, page number and image path. `data/reference/` holds the answer key and separate copies of the images with the source values marked in red.

The marking command also creates two human-review copies in `data/reference/*-context.png`. Green outlines identify the requested row, blue the year heading, purple the currency and magnitude evidence, and red the source number.

The runner serves Qwen3-VL-8B-Instruct Q4_K_M and its Q8_0 vision projector on localhost and shuts down its server when finished. It writes each completed answer atomically. Restarting with the same settings reuses completed records. Changes to the settings, inputs or inference code produce a new run directory.

## Run the live browser demo

On the prepared Mac, run this command from the project directory. It opens the local interface in your default browser.

```sh
.venv/bin/python scripts/serve_demo.py --open
```

The interface listens at `http://127.0.0.1:8765`. Keep the terminal open during the presentation. A fresh clone includes the three example PDFs and their saved traces. To use **View recorded demo**, create the Python environment and install the requirements above. The server renders the missing page images from the bundled PDFs. For **Run live**, also install llama.cpp and the macOS Swift command-line tools, then run `.venv/bin/python scripts/fetch_assets.py` to fetch the model. Both modes work offline after their respective setup. The [full split preparation](#fixed-development-and-test-sets) is needed to reproduce the complete evaluation.

1. Select **Nordic American Tankers** and click **Run live**. Qwen receives the original question and page image. The single-pass answer appears as soon as the first call finishes. The tool trace grows as each action completes.
2. Use **Locate on page** to outline a rendered region. Click the crop to inspect it at full resolution or expand **OCR text** to see what the agent could read. Follow the source check, feedback and subsequent decision. If the agent calculates, the interface shows the operands, their periods and the result. If it keeps its draft, the interface shows the reason.
3. Compare **Single pass A** with **Full agent C** and the dataset reference. The reference appears only after inference. **Frozen test results** gives the separately measured 100-question comparison.
4. For an immediate walkthrough, click **View recorded demo**. Nordic American Tankers illustrates a second inspection, United Microelectronics Corporation illustrates a first-region calculation, and Cisco illustrates a scale error the judge accepted. While the model runs, you can open a recorded trace and use **View active live run** to return.

Allow several minutes per live question on the project Mac. Each click on **Run live** starts a fresh model process on port 8140 and a new session under `runs/live-demo/`. Each session has its own model-response cache, trace files, crops and answers. The same policy archive and page hashes used in the final experiment are checked before inference. The recorded mode reads the existing final-test records. The URL of a completed live run can be reopened on the same Mac while the demo server is running. Press Ctrl+C in the terminal to stop the server.

## Read the results

| Path | Contents |
|---|---|
| `data/examples/` | Source PDFs and the unmarked page images sent to the model |
| `runs/train2-A-*/config.json` | Versions, image hashes, prompt and run settings |
| `runs/train2-A-*/items/` | Raw response, parsed answer and scale, elapsed time and status for each question |
| `runs/train2-A-*/predictions.json` | Predictions in the official evaluator’s format |
| `runs/train2-A-*/metrics.json` and `errors.csv` | Per-question results, overall Exact Match and errors |

The baseline scored **1/2** on the two training examples. For Black Knight it read 37.8 from the 2019 “Contract assets” cell and left the scale empty. The reference was 37.8 million. For KEMET, the Novasentis investment fell from 2,870 thousand in 2018 to 977 thousand in 2019. The model correctly returned −1,893 thousand. The two requests took about 2 minutes 13 seconds in total. Running the same command again reproduced the score from the saved answers. [Training-example results](runs/train2-A-c3f9e7e0dac0/metrics.json)

When there is one matching run, rescore its predictions locally with the following command.

```sh
.venv/bin/python scripts/score_examples.py runs/train2-A-*
```

If multiple runs exist, pass the exact directory you want to score. The evaluator checks both the reference answers and empty predictions. These two training questions are setup and data-flow checks.

## Fixed development and test sets

```sh
.venv/bin/python scripts/fetch_assets.py --evaluation
.venv/bin/python scripts/prepare_splits.py
```

These commands download the official development and test files (approximately 332 MB), extract the selected PDF pages and render 1,600-pixel PNGs. The repository can share the question lists, dataset revision and selection summary. A, B and C use the same manifest for each split. Repeating preparation checks the existing list against the frozen selection.

| Split | Eligible direct / arithmetic | Selected direct / arithmetic | Documents | Source reports |
|---|---:|---:|---:|---:|
| [Development](data/manifests/dev30.jsonl) | 289 / 619 | 15 / 15 | 30 | 29 |
| [Test](data/manifests/test100.jsonl) | 285 / 610 | 50 / 50 | 100 | 67 |

Eligibility counts refer to the pool after the single-page and task-type filters. A direct-reading reference must contain one numeric text span (`span`), have the comparison flag off and have an empty derivation. The selector accepts standard numbers, currency symbols, accounting negatives in parentheses and explicit scales. It excludes unscaled integers from 1900 through 2099 as likely years. The arithmetic group uses the official `arithmetic` label. We checked the direct-reading rule on training examples covering contract amounts, share counts, percentages, years and free text. A direct answer can appear in a table or a paragraph.

Within each group, we ordered question IDs by SHA-256 using seed 401 and selected one question per document. We excluded the reports used in the two setup examples from both splits and excluded the selected development reports from the test set. One split can contain several documents from the same source report. [Selection summary and manifest hashes](data/manifests/selection.json)

Model inputs contain only the question, question and document IDs, page number and unmarked image path. Each test question must match the official unlabelled file exactly. Group, answer, reference calculation, scale and evidence locations live separately under `data/reference/`. The evaluator uses the split recorded in the run configuration and detects missing or unexpected prediction IDs.

**Scoring controls.** Feeding the references back to the official evaluator gives 30/30 on development and 100/100 on test. Empty answers score zero on both. A separate format audit splits direct-reading references into their numeric value and scale. This changed scores for 0/15 development items and 2/50 test items. One test item contains a parenthesized negative with a thousands separator. In the other, “million” in the answer text conflicts with the separate “thousand” scale label. We retain the published labels and fixed question list, use official Exact Match as the primary metric, and flag these two items for error analysis. The audit is in `data/reference/format_audit.json`.

## Single-pass baseline on 30 development questions

```sh
caffeinate -i .venv/bin/python -u scripts/run_examples.py --split dev30
```

The same command resumes from unfinished questions. Add `--max-new 1` to stop after one new question. Once every ID is complete, the runner writes predictions, group results, timings and errors under `runs/dev30-A-*/`. The `scale_only_recoverable` count under `by_group` identifies incorrect predictions that receive official Exact Match if only their scale label is changed. The published score uses the original predictions.

Qwen3-VL-8B-Instruct scored **16/30 (53.3%)**, with 10/15 direct readings and 6/15 arithmetic answers correct. It answered every question. The 30 model requests took 17 minutes 43 seconds in total. We stopped after the first question and resumed the same run. On a rapid restart port 8140 was briefly occupied. Once it became available the runner retained the first record and finished the rest. A subsequent run reused all 30 records and reproduced the score. [Run settings](runs/dev30-A-500dd8f158ff/config.json) · [Official results by group](runs/dev30-A-500dd8f158ff/metrics.json)

Changing only the scale label recovered 6 of the 14 errors in a diagnostic check (4 direct, 2 arithmetic). On BCE’s real estate question the model read 758 and 948 and wrote the correct percentage-change formula, then reported 25.73%. The result rounded to two decimal places is 25.07%. [Raw BCE response](runs/dev30-A-500dd8f158ff/items/bdfc0977405c56bdb17094d78bd52243.json)

## Financial calculator

Each operand includes the number as printed (`value`), its `period`, `unit` and `scale`. `sum` and `average` convert compatible operands to a common scale. `difference` subtracts the second operand from the first. `ratio` divides the first by the second. `percent_change` and `percentage_point_change` take the old value first and the new value second. A move from 10% to 12% gives a relative increase of 20% and a difference of 2 percentage points. The calculator retains full precision for intermediate operations. By default it rounds the final answer to two decimal places using ties-to-even rounding. Missing inputs, incompatible units and zero denominators return an error code and explanation.

In the BCE example, Qwen read both values from the same table row. Their common scale cancels in the percentage change. Run the two commands from the project root to replay the saved calculator request and run the tool tests.

```sh
.venv/bin/python -c 'import json; print(json.dumps(json.load(open("runs/calculator-checks/bce-replay.json"))["calculator_request"]))' | .venv/bin/python scripts/financial_tools.py
.venv/bin/python -m unittest discover -s tests -v
```

The calculator returned 25.07%. The official evaluator scored the model’s 25.73% as 0 and the calculator result as 1. The replay record includes the source row, request, both answers and scores. [BCE calculator replay](runs/calculator-checks/bce-replay.json)

We also reviewed the written calculations for all 15 arithmetic questions in the development baseline. Fourteen gave an explicit operation and operands. Keeping those operands, operation and the original answer scale fixed, Python arithmetic rounded to two decimals earned 8/14 Exact Match and the model's saved answers earned 6/14. One change came from reporting AMCON to two decimals, the other from the BCE arithmetic error. The remaining question quoted two amounts without specifying an operation. This measures arithmetic conditional on the model's interpretation. Reproduce it with `.venv/bin/python scripts/audit_dev_arithmetic.py`. [All 15 workings and inclusion decisions](runs/calculator-checks/dev30-same-operands.json)

## Crop a region from the source PDF

`scripts/document_tools.py` accepts `[left, top, right, bottom]` normalized to 0–1, measured from the top-left of the full page. Page numbers start at 1. The tool renders the region directly from the source PDF at twice the pixel density of the 1,600-pixel page image. Its JSON output includes the document ID, page, box, PNG path and crop dimensions in pixels. Empty, reversed and out-of-bounds boxes return `invalid_box`. Use `--preview` for a marked overview beside the enlarged region. The agent receives the unmarked crop saved with `--output`.

To reproduce the manually selected Black Knight training crop, run this command from the project root.

```sh
.venv/bin/python scripts/document_tools.py data/examples/5234f98bb83149f43344086a551cb9b2.pdf \
  --page 1 --box 0.075 0.303 0.927 0.429 \
  --output runs/crop-checks/black-knight/crop.png \
  --preview runs/crop-checks/black-knight/overview.png
```

The 2,108 × 404 crop shows “Contract assets,” 37.8 under 2019, 17.0 under 2018 and the caption “in millions.” We selected this box to test the tool. The model selects the box in agent experiments. Run `.venv/bin/python -m unittest discover -s tests -v` to test the calculator and crop tools.

## Read and validate evidence from a crop

```sh
caffeinate -i .venv/bin/python scripts/run_evidence_examples.py
.venv/bin/python -m unittest discover -s tests -p test_evidence_tools.py -v
```

The first command uses manually selected regions from the two training questions. An additional Black Knight crop omits the year and unit headings. For each request Qwen receives the question and one unmarked PNG. The runner binds each value to the ID of the crop it sent. Under `runs/evidence-checks/<run_id>/`, `config.json` records settings, `crop.json` records coordinates and the image hash, `observation.json` records the raw response and source values, and `validation.json` records acceptance or rejection with reasons. Repeating the command reruns the checks on saved observations.

The verifier checks the row label or paragraph, period heading, printed number, unit and source of the scale. For arithmetic it also checks that the calculator can use the operands. A missing scale is recorded as `unknown`. An empty scale is valid for a ratio supported by the document as dimensionless.

For an annual percentage change, the verifier checks that the first operand is the starting year. It respects an explicit direction such as “from 2019 to 2018”. If the question names a year and both annual headings are identifiable, it uses chronological order by default. A reversed pair produces feedback identifying the required order. The agent can submit corrected source IDs. For a thousands scale, the quoted evidence and crop OCR must contain a scale word or a heading such as “in 000s”. The trailing digits of a printed amount such as 1,609,000 carry no evidence of a thousands heading.

When a percentage-change question omits dates, two independent annual headings for the same row in the same crop can establish chronological order. Questions with wording that specifies another comparison direction retain their original interpretation. Currency-prefixed headings such as `$M` and `€m` also count as printed million-scale evidence.

For a relative percentage change, an unknown common multiplier cancels. The verifier can establish this case from Vision OCR text boxes on the selected crop. It locates a unique row label, two distinct year headings and the two signed amounts beneath those headings. This rule requires matching visible currency symbols on the two cells and rejects conflicting magnitude claims or column-specific unit annotations. The calculator then operates on the displayed numbers and returns a percentage. The trace retains the reader's original scale claims and the matched OCR cells. Absolute changes, totals and direct answers still require their own scale evidence.

Local OCR uses macOS Vision and `swift` on the same crop sent to the model. `ocr.json` holds recognized lines and the source region ID. When OCR cannot corroborate the claimed year or magnitude, the verifier reports missing evidence. OCR can miss text. A year and a number can also appear in the same crop under different columns. We visually checked the associations in both training examples.

On the first attempt the model found the numbers and years but marked the scales as unknown. With the second prompt it read the scales but reported more precise dates than its quoted headings supported. On the headerless crop it also claimed a year and scale absent from the image. [First check](runs/evidence-checks/1e62fe05e47c/validation.json) · [Second check](runs/evidence-checks/d6b317b10157/validation.json)

With the final prompt, Qwen read Black Knight’s 2019 contract assets as 37.8 million. For KEMET it chose subtraction, and the calculator returned 977 − 2,870 = −1,893 thousand from the 2019 and 2018 values. Both answers earned official Exact Match. On the headerless Black Knight crop, Qwen again claimed 2019. The verifier rejected the record because the scale was missing and OCR could not confirm the year. These three readings use manually selected training crops. [Validation results](runs/evidence-checks/f8512fdc9f95/validation.json)

## Agent decision loop

```sh
caffeinate -i .venv/bin/python scripts/run_agent.py --variant C --split train2
.venv/bin/python -m unittest discover -s tests -p test_agent_loop.py -v
```

Qwen sees the original question and the unmarked full page and chooses the evidence it needs and a region to inspect. The runner renders the region from the PDF, asks Qwen to read it, and uses local OCR to check the year and scale. At the next decision Qwen receives the full page, previous boxes, source IDs, values, validation feedback and remaining budget. It can submit a direct reading by source ID, request a calculation with ordered source IDs, inspect another area when permitted, or abstain. After a calculation, Qwen sees the result and decides whether to submit it. A submitted number comes from the checked source or the calculator result.

Use `--variant B` in the same command for the single-crop agent. B and C share the initial image, prompt, coordinate system, model, evidence checks and calculator. B has one crop attempt and C has up to three. The team set a budget of five tool calls per question. Cropping and OCR each cost one call. Calculation requests and rejected actions also consume budget. The loop stops on a supported answer, abstention, exhaustion of the budget, a return to the same region without progress, or a repeated failed action with the same feedback. After the last tool call the model can still submit an answer using available evidence. Abstentions count in the denominator.

The model selects boxes on a 0–1000 full-page coordinate grid. `inspect` renders the specified rectangle. `inspect_table` includes context around a selected row to capture its headings. B and C can use either action on the first step. After feedback, C can use `expand` around a previous view. Before clipping to the page, expansion adds at least 15% of the page height above the box and at least 7.5% below it. The trace records the model’s box, the rendered box and the OCR text.

Each `items/<question_id>.json` record includes the original image path, raw model decisions, tool inputs, crop paths, source numbers, OCR text, validation feedback, timings, call counts and stop reason. Repeating the command uses completed question records. `--max-new 1` stops after one new question. Once the fixed list is complete, predictions go to the official evaluator. Use `scripts/score_examples.py <run_directory>` to rescore saved predictions.

In the first two development runs C abstained on both training questions. In the first Black Knight run, OCR could not find the year or scale. The model selected a second box farther down the page and missed the heading again. On KEMET it repeated an unsupported calculation request and stopped. The second version offered `expand`, which the model did not select on these examples. We then added `inspect_table` to the first-step choices for both B and C. [First Black Knight trace](runs/train2-C-0d6d3fc769df/items/6a975fc1177a270b3c97d52577eafef7.json) · [Second run results](runs/train2-C-beb8dffc4285/metrics.json)

In an earlier C training run, Qwen read the 2019 column and the million scale on Black Knight and submitted 37.8 million (3 model calls, 2 tool calls). On KEMET it read 977 thousand for 2019 and 2,870 thousand for 2018 from the Novasentis row, chose the difference operation, and submitted the calculator result of −1,893 thousand (4 model calls, 3 tool calls). On these two questions C scored 2/2 and A scored 1/2 on the same images. The first crop sufficed for both C answers. The fixed development and test sets are used to measure the effect of reinspection separately. [C training results](runs/train2-C-dfac7c0ccade/metrics.json) · [KEMET action trace](runs/train2-C-dfac7c0ccade/items/7928b32690d0fee58874309708bd6d09.json)

## Six-question development pilot

The pilot takes the first three questions in each group in the frozen dev30 order. Task labels are used for selection and scoring. Model inputs contain the question and source-page information. The selected one-based row numbers are 1, 2, 3, 4, 6 and 7. [Frozen question list](data/manifests/dev6.jsonl)

```sh
.venv/bin/python scripts/prepare_dev6.py
caffeinate -i .venv/bin/python scripts/run_agent.py --variant B --split dev30 --pilot6
caffeinate -i .venv/bin/python scripts/run_agent.py --variant C --split dev30 --pilot6
.venv/bin/python scripts/compare_dev6.py runs/dev30-A-500dd8f158ff runs/dev30-B-2c8e329bf0d3 runs/dev30-C-985d1706171d --verify-images
```

`--pilot6` limits the question IDs processed. Records go into the dev30 run’s `items/` directory. A subsequent dev30 run with the same code and settings reuses completed items. The six-question comparison has a separate output file. The full dev30 score is computed when all 30 questions are complete.

A, B and C each scored **1/6 Exact Match** in the original pilot. B and C recovered the scale that A missed on American Tower and abstained on Guidewire, which A answered correctly. On BCE, C read a different region after receiving feedback. The second view did not supply the missing evidence. [Original pilot results, timings and error analysis](runs/dev6-comparisons/db8e38c29ad9/pilot.md)

After the changes to annual operand order and thousands-scale verification, A, B and C still scored **1/6 each**. On AMCON both agents responded to the year-order feedback and attempted the calculation with 2018 first. The evidence did not support the claimed thousands scale, so both exhausted their budget and abstained. Abstentions rose from three to four for both agents. C took one crop per question in this run. [Updated pilot results and traces](runs/dev6-comparisons/6d848a984ebf/pilot.md)

The subsequent shared-scale pilot let the calculator use the two AMCON amounts after the agent corrected the year order. B and C each scored 2/6, with three abstentions. The candidate that also recognized currency-prefixed million headings and checked implicit annual direction gave the same predictions on all six. [Shared-scale pilot](runs/dev6-comparisons/eacf1f727f9d/comparison.json) · [Pilot for the final development configuration](runs/dev6-comparisons/5231d3f647ec/comparison.json)

## Full development comparison

The selected B and C systems each scored **13/30 (43.3%)**, up from 9/30 in the preceding agent run. A scored **16/30 (53.3%)**. B and C each scored 7/15 on arithmetic and 6/15 on direct readings. A scored 6/15 and 10/15 respectively. Each agent corrected four answers and lost seven relative to A. C selected a second region on two questions and produced the same predictions as B across the set. [Development analysis](runs/dev30-comparisons/5231d3f647ec/development.md) · [Per-group results and tool counts](runs/dev30-comparisons/5231d3f647ec/results.md) · [Page-level error review](runs/dev30-comparisons/5231d3f647ec/source-review.md)

In the earlier 30-question development run, A scored **16/30 (53.3%)**, B **9/30 (30.0%)** and C **9/30 (30.0%)**. Each agent corrected two of A's scale errors and lost nine answers that A had answered correctly. C examined a second region on two questions and produced the same final predictions as B across the set. [Earlier development results and error analysis](runs/dev30-comparisons/6d848a984ebf/development.md)

The first two commands resume the agent runs. The last command reproduces the paired comparison from the saved records and verifies the source images and crops.

```sh
caffeinate -i .venv/bin/python scripts/run_agent.py --variant B --split dev30
caffeinate -i .venv/bin/python scripts/run_agent.py --variant C --split dev30
.venv/bin/python scripts/compare_dev6.py runs/dev30-A-500dd8f158ff runs/dev30-B-2c8e329bf0d3 runs/dev30-C-985d1706171d --full-dev --verify-images
.venv/bin/python scripts/report_comparison.py runs/dev30-comparisons/5231d3f647ec/comparison.json
```

The selected C configuration reproduced both training answers, including the verified subtraction on KEMET. [Training metrics](runs/train2-C-dcdaab72827d/metrics.json) · [Calculator trace](runs/train2-C-dcdaab72827d/items/7928b32690d0fee58874309708bd6d09.json)

To reproduce the separate heading-removal control, use the regular C run as its starting point.

```sh
caffeinate -i .venv/bin/python scripts/run_heading_control.py runs/dev30-C-985d1706171d
```

## Development experiment on unanswered questions

The following command evaluates two additional policies on the same 30 development questions. It uses the saved A and C records from the frozen comparison. The first policy branches immediately after the first model-selected table crop if its OCR cannot corroborate a claimed year. The planner sees a suggested box that retains the original row and extends upward toward the column headers. Qwen chooses its next action. The existing verifier, calculator, stopping rules and five-tool budget still apply. Other questions reuse the identical original C trajectory.

After a successful reread, an arithmetic submission that explicitly names the operation and selects exactly the verified operand IDs in order is routed to the calculator. Its output goes back to Qwen for confirmation. For a direct submission citing both views of the same cell, the runner uses the verified reread when the labels, periods, values, units and scales agree. The trace retains the raw model request and records any dispatch change.

The second policy uses the first policy's answer when available. If it abstains, the second policy uses A's full-page prediction on the same question and image. Each item records the answer source, the strict agent's stop reason and the baseline record used, if any. A fallback answer carries the `unverified_full_page` label. If neither policy produces a number, the item remains unanswered. Report both scores on all 30 IDs. Reference answers enter only during scoring.

```sh
caffeinate -i .venv/bin/python scripts/recover_dev_answers.py
```

The command prints its run directory under `runs/dev-recovery/`. The `agent` and `with-fallback` subdirectories contain predictions and official scores. The `rereads` subdirectory holds the complete decision traces for the affected questions. Timing and model-call totals include reused work as if each policy ran independently. This experiment was designed after the original development error analysis and is separate from the frozen A/B/C comparison.

On dev30, three first crops triggered a new decision and 27 trajectories were reused. The agent recovered two previously unanswered questions, scoring 15/30 with 11 unanswered (7/15 direct, 8/15 arithmetic). It confirmed 19,694 million in total assets and averaged 74,132 and 62,793 to obtain 68,462.5 thousand. On the derivative liability question it kept selecting the superseded source ID and abstained. Full-page fallback answered the remaining 11 questions, four correctly, giving 19/30 (10/15 direct, 9/15 arithmetic). The original agent plus the same fallback also scored 19/30. Both newly verified answers were already correct under fallback, so the change improved evidence coverage while leaving the combined score unchanged. [Agent scores](runs/dev-recovery/9c66d3c4a55c/agent/metrics.json) · [Scores with fallback](runs/dev-recovery/9c66d3c4a55c/with-fallback/metrics.json) · [Average calculation trace](runs/dev-recovery/9c66d3c4a55c/rereads/4b5b7b3def65b832a683719f6cae1e21.json)

### Planner actions after failed evidence checks

Run the following development experiment to give Qwen a menu of actions based on the verification result.

```sh
caffeinate -i .venv/bin/python scripts/recover_dev_answers.py --guided
```

This policy branches when the first inspection reports an evidence error other than operand order alone. It applies the same trigger to every development question before scoring. When a reading fails, Qwen can request the table headings, choose a different region such as a paragraph, or abstain. When the reading passes, Qwen can use it or look elsewhere if the row or operation appears wrong. Selecting a direct reading binds the current source ID. Selecting arithmetic sends the reader's ordered operands to Python, then returns the result to Qwen for review. A pair rejected only for reversed years can be resubmitted in reverse order and must pass verification. Another inspection requires enough budget for both the crop and OCR. If no supported action remains, the controller records a local stop without charging a model call. Each new decision records which actions were available and what Qwen selected.

The first crop and reading are identical to the original C run. Items whose first reading does not trigger the new policy retain their original trajectory. The runner scores the strict agent and the optional full-page fallback separately against all 30 answers. This development policy changes both the planner's options and the reread instructions.

The following optional check handles a specific ambiguity. A paragraph sometimes states a change as a single amount, while the reader describes it as a calculation needing two numbers. After a failed arithmetic reading of that kind, the check requires one currency amount and magnitude in a verbatim OCR quotation from the selected paragraph, agreement with the visual reader's value and scale, and any four-digit years named in the question. With remaining budget, Qwen then sees the recorded crop and decides whether the quoted amount itself answers the question. The answer is taken from the checked source amount. Each confirmation saves the quotation, source region, model decision, time and call count.

```sh
.venv/bin/python scripts/verify_reported_changes.py runs/dev-recovery/00acadfa7d19 --year-run runs/dev-recovery/9c66d3c4a55c
```

The year option selects the existing year-heading specialist whenever the first inspection meets its original trigger. Every other item uses the guided policy. This selection uses only the first crop's feedback and coordinates. A question incurs the cost of one branch. The quotation check then runs only on eligible incomplete arithmetic readings.

## Archived strict-agent configuration

The preflight command checks the selected development configurations, inference and evaluation code, model and projector files, local runtime, test manifest and the PDF and PNG bytes for each of the 100 questions. It reads the unlabelled test inputs and prints the expected run directories. [Frozen configuration and file hashes](experiments/final-freeze.json) · [Archived scripts, tests and requirements](experiments/final-source.zip)

```sh
.venv/bin/python scripts/check_final.py
```

This freeze preserves the original abstaining agent for reproduction. The final review experiment uses the policy selected on development below. Its preflight also checks the original model, page inputs and evaluation environment.

TAT-DQA was published by Fengbin Zhu and colleagues in *Towards Complex Document Understanding by Discrete Reasoning* and is licensed under CC BY 4.0. The PNGs in this project were rendered from the source PDFs. [Dataset and license](https://nextplusplus.github.io/TAT-DQA/) · [Pinned dataset revision](https://huggingface.co/datasets/next-tat/TAT-DQA/tree/bc46208b22f0bfe47152c98fd0938d238ce868c2) · [Qwen model files](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/tree/f982a07559d4a2f6c8744d840bf6fccab30eea96) · [Evaluator](https://github.com/NExTplusplus/TAT-QA/blob/870accc41953dcde885aabeb963d94aabdc0fbc3/tatqa_metric.py)

## Baseline-first review and independent development confirmation

The additional confirmation sample contains 15 direct and 15 arithmetic questions from the official development split. Selection uses the original eligibility and rank, excluding the reports used by the two training examples, the first 30 development questions and the 100 final questions. Inference reads the question and image manifest. References remain in the scoring directory.

A produces the original single-pass answer and working. Both review systems start with that exact prediction. Qwen locates the first region on the original page. The tool renders it from the PDF and runs local OCR with coordinates. A source check can bind a printed value to its row, period, requested column and unit. For relative changes it can replay an explicit model formula when both operands match distinct annual cells on the named row. Supported arithmetic is executed in Python and returned to Qwen for review. If evidence cannot justify a correction, the system keeps A's draft and labels its source. B spends at most one crop. C can select a second region after feedback under a five-tool limit. Their shared steps run once and are charged to both variants for a stand-alone cost comparison. Each checkpoint is written atomically.

The policy snapshots include code, prompts, data and model versions. The original full-page locator and first crop/OCR can be reused when the inputs and versions match. The new sample receives its own visual requests. Model responses can be reused only for the same image bytes, prompt, schema, generation settings and model build. The run records charge the original duration and call count; a resumed run can finish faster in wall-clock time.

The later candidates address two traceable failures. In a paragraph, a model sometimes found both correct amounts but assigned a nearby table's units to them. A paragraph check can bind both model-proposed numbers to printed currency amounts and their years across adjoining lines of the selected region. The visual judge also sometimes produced a long explanation that reached the generation limit. A bounded verdict lets it flag a particular mismatch or request more context. In the last candidate, an inconclusive verdict on a uniquely named annual row can trigger one further tool action. PDFium checks only the OCR-selected row, value, period and unit rectangles within the region already chosen by the agent. Every field must agree before that check can support a replacement. Both variants have the same five-action budget. [Development candidates and selection rule](experiments/review-candidates.json)

Each B and C run also exports `evidence_only_predictions.json` and `evidence_only_metrics.json`. In these files an unsuccessful review abstains, even when A produced a number. The ordinary prediction file retains the labelled full-page draft in those cases. The two outputs distinguish the accuracy of the end-to-end answering system from the coverage and precision of its source checks. Both Exact Match scores use all questions.

We also tested the annual-table tool in isolation on two disjoint sets of 40 training questions, with 20 direct and 20 arithmetic items per set. The tool received full-page OCR from the report image and the question. This check measures how often the tool can propose a number and whether its proposal is correct. It does not measure the VLM's ability to select a region or evaluate the complete agent. On the first set, an early version produced nine proposals, four correct. We found five distinct failures, including a percentage in an unrelated paragraph being used as a table unit and an OCR cell with a missing closing parenthesis becoming positive. After checking caption scope, cell signs and numerator/denominator rows, all nine proposals matched. Both versions made two correct proposals and abstained on 38 questions in the second set. [First training sample](runs/training-table-audit/manifest.jsonl) · [Second training sample](runs/training-table-audit/second-sample/manifest.jsonl)

To prepare the additional sample and run its baseline locally:

```sh
caffeinate -i .venv/bin/python -u scripts/prepare_confirmation.py --baseline
```

To evaluate a development candidate, freeze it with `scripts/run_review.py --freeze`, run with `--split dev30`, then pass the printed run directory to `scripts/score_review.py`. This exports official Exact Match, group scores, paired gains and losses, tool counts, timings and per-question evidence links. The six-question development pilot is a subset of the original 30. The archived snapshot runner can reproduce an earlier candidate even after the working code changes. The selected policy's independent and final commands are documented with its measured results.

Two development examples illustrate why we retain the original score and inspect the documents. On the other non-current assets page, the caption explicitly says “in thousands” and the 2018 cell reads $8,620. A returned 8,620 thousand. The reference span is `$8,620` with an empty scale, so A receives zero official Exact Match. On the Teekay LNG page the 2018 table reports 148,599 thousand dollars and the paragraph below rounds the same income to $148.6 million. A used the table precision and received zero against the rounded paragraph reference. Both examples remain in all denominators. [Other non-current assets page](data/pages/dev/4019726b5c5f1860e8e050030da24a5a.pdf) · [Teekay LNG page](data/pages/dev/65284013fe496c70e2976333eeb4abae.pdf)

## Selected policy and results

The selected snapshot is `25cf00fa1094`. Ten candidates used the same 30 development questions and the same original single-pass predictions. Scores for C progressed from 19 to 21, 22, 23, 24 and 25 correct. Several changes tied the previous score. The independent 30-question confirmation set was fixed in advance and excluded every training-example, development-evaluation and final-test report. The policy was locked before evaluating this confirmation set. [Frozen source and prompts](experiments/review-policies/25cf00fa1094/config.json) · [All candidate scores and tie-breakers](experiments/review-selection.json)

| Development system | Correct | Direct reading | Arithmetic | Median seconds per question |
|---|---:|---:|---:|---:|
| A, single pass | 16/30 | 10/15 | 6/15 | 37.7 |
| B, one region | 23/30 | 12/15 | 11/15 | 133.9 |
| C, feedback-directed reinspection | 25/30 | 13/15 | 12/15 | 175.1 |

On development, C corrected nine A errors and lost zero correct A answers. C inspected a second region on 12 questions. These inspections added three source-supported answers, including two that changed an incorrect answer to a correct one. C supported 17 answers with checked sources and retained the full-page draft on the other 13. All 17 source-supported answers received official Exact Match. The frozen six-question subset scored 1/6, 4/6 and 4/6 for A, B and C respectively. [Paired comparisons, timings and tool counts](runs/reviews/dev30-a2a93e3c55a8/comparison.json) · [Question-level results](runs/reviews/dev30-a2a93e3c55a8/paired.csv)

| Independent confirmation system | Correct | Direct reading | Arithmetic | Unanswered | Median seconds per question |
|---|---:|---:|---:|---:|---:|
| A, single pass | 14/30 | 8/15 | 6/15 | 2 | 39.5 |
| B, one region | 18/30 | 9/15 | 9/15 | 1 | 142.9 |
| C, feedback-directed reinspection | 18/30 | 9/15 | 9/15 | 1 | 191.5 |

On the 30 confirmation questions from 22 different source reports, C corrected five A errors and lost one correct A answer. The net difference was four answers, or 13.3 percentage points. B and C submitted identical predictions. C inspected a second region on 16 questions. Ten of those retries still could not bind an amount to its source, four requested more context, one ran out of calculator budget and one remained visually ambiguous. C verified 11 answers, of which nine were correct, and retained A's draft on 19. The official score includes the one remaining abstention. Among C's 12 errors, five pass the evaluator if only the scale is changed. This diagnostic does not alter the predictions. [Confirmation scores and action counts](runs/reviews/confirm30-e13e47500b8b/comparison.json) · [Paired confirmation answers](runs/reviews/confirm30-e13e47500b8b/paired.csv)

One independent improvement came from binding selling, general and administrative expense to the correct periods. A returned positive 2,315 with an empty scale. The agent read 12,305 thousand in 2019 and 14,620 thousand in 2018, then obtained −2,315 thousand. The single lost answer involved two business segments with identically named Adjusted EBITDA rows. For Cubic Mission Solutions, the average of 34.4 and 26.2 is 30.3 million, the reference and A's answer. The agent selected Cubic Global Defense and averaged 32.8 and 26.3 to produce 29.55 million. The question does not specify a segment. This was a source-selection error against the reference. The calculation itself was correct for the selected rows. The locked policy was used throughout confirmation. [Expense calculation](runs/reviews/confirm30-e13e47500b8b/traces/4939cee1312575d9d0a6ea18acfb6ff4/review1.json) · [EBITDA source page](data/pages/confirm30/29a89d83a0f88569882adf0c969d385c.pdf) · [EBITDA trace](runs/reviews/confirm30-e13e47500b8b/traces/74de221be23e0da948bd6fbe15cb934f/review1.json)

In the senior-notes example, the first crop ends after $2.0 billion. The model suggested another amount that the visible crop could not support. Following the feedback, C expanded the paragraph, matched $2.0 billion to fiscal 2019 and $6.0 billion to fiscal 2018, and used the calculator to obtain $8 billion. In the other-assets example, A subtracted two totals. Matching the named component row and checking both source cells in the PDF yielded 18,111 minus 9,521, or 8,590 thousand. [Paragraph reinspection and calculation](runs/reviews/dev30-a2a93e3c55a8/traces/574ef06eba1d1aadbcf91abebc29badd/review2.json) · [Component-row verification](runs/reviews/dev30-a2a93e3c55a8/traces/ae0d4d4941416b140157a13d393cfe23/review1.json)

Replay the recorded paragraph example, or run a single training question through the selected model and tools.

```sh
.venv/bin/python scripts/review_demo.py runs/reviews/dev30-a2a93e3c55a8 574ef06eba1d1aadbcf91abebc29badd
caffeinate -i .venv/bin/python scripts/run_review_snapshot.py experiments/review-policies/25cf00fa1094/config.json -- --demo 7928b32690d0fee58874309708bd6d09
```

Both training examples were run with the selected archive and replayed from their saved records. The Black Knight review added the missing million scale to 37.8. For KEMET the agent verified the single-pass answer of −1,893 thousand. Both replays reproduced the same decisions and answers. [Black Knight example](runs/review-demos/510510cd56c7/6a975fc1177a270b3c97d52577eafef7/C.json) · [KEMET example](runs/review-demos/5dd1c7469c53/7928b32690d0fee58874309708bd6d09/C.json)

The following commands reconstruct the development scores and check the frozen inputs for final evaluation. The scorer can reconstruct a missing crop from its source PDF and verify its hash.

```sh
.venv/bin/python scripts/score_review.py runs/reviews/dev30-a2a93e3c55a8
.venv/bin/python scripts/score_review.py runs/reviews/confirm30-e13e47500b8b
.venv/bin/python scripts/final_review.py
```

To reproduce the final 100, `caffeinate -i .venv/bin/python -u scripts/final_review.py --run` executes A and the paired B/C agents, then scores them. Repeating the command resumes completed records. To reproduce the development selection and confirmation, prepare the additional baseline as described above and run `caffeinate -i .venv/bin/python -u scripts/compare_review_policies.py --confirm`.

## Final comparison

All three systems completed the same 100 single-page questions across 67 source reports. The sample includes 50 direct readings and 50 arithmetic questions from the official test split. The selected development policy and question IDs were frozen before inference. The M4 run took 5 hours 11 minutes and completed in one attempt. The development and final scores use different question sets. [Final run settings](runs/reviews/test100-eaf149287022/config.json) · [Sample selection](data/manifests/selection.json)

| System | Overall Exact Match | Direct | Arithmetic | Unanswered | Median seconds per question |
|---|---:|---:|---:|---:|---:|
| A, full page in one call | 52/100 | 33/50 | 19/50 | 0 | 40.1 |
| B, one region and verification tools | 65/100 | 35/50 | 30/50 | 0 | 141.7 |
| C, feedback-driven reinspection | 66/100 | 35/50 | 31/50 | 0 | 200.4 |

C corrected 15 baseline errors and lost one correct baseline answer. Eight gains can be reproduced by replacing only the original scale and seven by replacing only the original number. The largest gain was on arithmetic questions, where accuracy rose from 38% to 62%. C accepted a source-reviewed result on 33 questions, 30 correct, and retained the full-page draft on the other 67, 36 correct. Sixteen of its 34 errors would pass if only the scale changed. [Results table with tool and call counts](runs/reviews/test100-eaf149287022/results.md) · [All paired answers](runs/reviews/test100-eaf149287022/paired.csv) · [Gain attribution](runs/reviews/test100-eaf149287022/gain-attribution.json)

C inspected a second region on 55 questions. It added source support for three correct answers, including one that changed B's prediction from wrong to correct. The median time per question increased by about 59 seconds over B. The remaining gains over A were already present after one inspection. The qualitative analysis covers the corrected Nordic American Tankers calculation, the lost Cisco scale and a reference that uses the adjacent year's figure. [Source-checked examples](runs/reviews/test100-eaf149287022/error-analysis.md) · [Official counts and evidence coverage](runs/reviews/test100-eaf149287022/comparison.json)

Rebuild the scores and gain attribution from the saved answers, then replay the actual second inspection that corrected the Nordic American Tankers answer.

```sh
.venv/bin/python scripts/score_review.py runs/reviews/test100-eaf149287022
.venv/bin/python scripts/audit_paired_changes.py runs/reviews/test100-eaf149287022 runs/reviews/test100-eaf149287022/gain-attribution.json
.venv/bin/python scripts/review_demo.py runs/reviews/test100-eaf149287022 16dc9955cb35073dea8cd55be34d3991
```

### Unattended final evaluation on the Mac

Keep the Mac connected to power with the lid open. The first command checks the frozen inputs and prints the number of saved checkpoints. The second starts or resumes inference when AC power is available and prevents idle sleep while the process is running.

```sh
.venv/bin/python scripts/overnight_final.py
caffeinate -i .venv/bin/python -u scripts/overnight_final.py --run --wait-for-power
```

The supervisor records each attempt in `runs/final-overnight/`. A transient server failure or 20 minutes without a new checkpoint triggers a restart. Three successive failures at the same checkpoint require diagnosis. Repeating the command after an interruption preserves completed predictions, including abstentions, and resumes missing work. After all three systems cover the 100 IDs, the supervisor verifies the paired gains and losses, scores the saved outputs again and writes the path to the English results table in `runs/final-overnight/completed.json`. The table links to the question-level comparison and tool counts.

### Calculator replay on the final arithmetic questions

We inspected the written workings from all 50 arithmetic baseline responses. Forty-seven supplied numerical operands and an identifiable operation. One returned a number alone, one listed two values without an operation, and one stated a formula without numerical inputs. For the 47 eligible questions we transcribed the model's operation, signs and operand order before scoring the replay. We kept its submitted answer scale, rounded the Python result to two decimal places, and scored both with official Exact Match. The saved model answers earned **18/47** and the calculator earned **27/47**. Nine switched from incorrect to correct and none switched from correct to incorrect. This measures the effect of arithmetic and final rounding conditional on the model's reading. The agent must still choose the evidence and invoke its tools during the end-to-end comparison. [Transcriptions and exclusions](runs/calculator-checks/test100-transcription.json) · [All paired replay scores](runs/calculator-checks/test100-same-operands.json)

For ASMI, the bottom-right table on printed page 140 gives net earnings from operations of 157,133 in 2018 and 329,013 in 2019. The model read both correctly and wrote the percentage-change formula, then submitted 106.27%. Executing that same calculation gives 109.39%. For IBM, printed page 45 shows cash used in investing activities of (4,913) million in 2018 and (26,936) million in 2019. The model wrote the change divided by the signed 2018 value and submitted −448.3%. The recorded formula yields positive 448.26%, which matches the reference. [ASMI source page](data/pages/test/8b1c7617ae16b63840f3cfc52ea82824.pdf) · [IBM source page](data/pages/test/8c093d8f9c2a2e008f44a686480c2da6.pdf)

```sh
.venv/bin/python scripts/score_arithmetic_replay.py runs/test100-A-b5a7033537c2 runs/calculator-checks/test100-transcription.json runs/calculator-checks/test100-same-operands.json
```
