# AID 401 — Agentic Financial Document QA with Numerical Verification

Our dataset is TAT-DQA. We ask how re-examining a financial report page and checking a calculation against its source values affects numerical accuracy relative to a single-pass answer from the same vision-language model (VLM).

**Project language.** Write all project materials in English, including identifiers, comments, docstrings, prompts, tool messages, tests, experiment notes, documentation, report, slides and demo text. Use Turkish when explaining the work to the user in chat. Preserve source quotations, original dataset records and raw experimental observations as evidence.

## Course requirements

The source for this section is the course PDF, *AID 401 Agentic Systems for Computer Vision*. Page numbers refer to the document’s own numbering. The team chose the model, sample sizes and tools specified in the implementation plan.

| Requirement | Evidence in our project |
|---|---|
| A team of 2–3 selects and justifies its problem and dataset (pp. 1, 4). | Explain in the README and report which questions we study and why their answers depend on seeing the document. |
| The input must be a real image or video (pp. 2–3). | Both systems receive actual financial report page images. Preserve the PDF’s table, row and column layout. On the first example, verify that the request includes a legible page image. |
| The system must perceive, plan, act, and use feedback to check or revise. It needs at least two reasoning or action steps and a clear stopping rule (pp. 2–3). | Log the observation, tool choice, tool result and next decision. For the demo, select real examples in which the agent calculates with legible headings and looks again when a heading is missing. |
| Use at least one tool, verifier or environment beyond the base model (p. 3). | Render the region the agent selects from the PDF. On arithmetic questions, execute the calculator with the observed operands. Count a tool action when the tool actually runs. |
| Compare against a single-pass VLM on the same data and report a quantitative metric on a labelled or verifiable test set (p. 3). | Evaluate each variant on the same question IDs and source pages. Record one prediction or abstention per question. |
| Include evaluation, ablations and error analysis (p. 5). | Pair the full agent with a variant that disables one capability. Inspect the source documents for answers the agent corrected or made worse. |
| Deliverables covered by this plan include the code repository and README, a 6–8-page report, a live demo and a presentation (pp. 5–6). | The README must support running a single example and the evaluation. A reader must be able to reconstruct reported results from the predictions. |

**Permitted resources (p. 7).** Pretrained open VLMs and LLMs, API models, agent frameworks, existing tools and public datasets are allowed. The course does not expect foundation-model training from scratch. Running a pretrained model and implementing its tools is sufficient for this project. Demonstrate agent behavior through actual actions and feedback. Make runs reproducible and respect data licensing, attribution and privacy. If using an API, plan for cost and rate limits.

**Examples (pp. 2, 4).** Suggested actions include PDF cropping, zooming, detection, segmentation, OCR, search and code execution. Project directions include visual QA, documents and charts, defect inspection, video, remote sensing, and GUI or simulation tasks. We combine the document-and-chart direction with visual QA on small table cells. A rendered document page meets the visual input requirement.

**Tentative grading (p. 6).** Problem and system design accounts for 20%, implementation 30%, evaluation and analysis 30%, and demo and presentation 20%. The brief includes a six-week course schedule. The work below is ordered by technical dependencies.

## Implementation sequence

### 1. Set up the environment and two example questions

Set up the repository and a Python virtual environment on the M4 Mac. Use PDFium for page rendering, Pillow for image handling and Metal-enabled llama.cpp for inference. Record Python package versions, the llama.cpp version and the TAT-DQA revision. Keep raw archives, model weights and generated images local. Include code, frozen question lists, experiment settings and reproduction commands in the repository.

Select two training examples from single-page reports. One should require reading a single value from the correct period, the other a calculation using two values. Inspect the source PDFs and manually mark the row, column and unit supporting each answer on a reference copy. Use the examples as development checks.

**Completion check.** Starting from a clean environment produces two readable page images, each paired with the correct question.

### 2. Separate inputs, selection and evaluation

Preserve the official train, development and test splits. Develop the reader on training examples and tune the model and tools on development data. Freeze the final question IDs from the official test split in advance. The proposed budget is 30 development questions and a separate 100-question test set. Balance direct-reading and arithmetic questions where enough eligible examples exist. Count eligible examples and check the direct-reading rule on training data. Record the sample and group counts before inspecting model outcomes, and describe the balanced sample’s scope in the report.

Render legible page images. Map each question ID to its document ID, page number and image path. The model receives the question text and image. Keep reference answers, scales, derivations, source values, task types and annotated answer locations on the evaluation side. Optional OCR reads only the actual region the agent has selected. Labels used for sample selection stay outside inference inputs.

**Checks.** Visually verify one direct-reading pair and one arithmetic pair. Confirm that scoring the reference answers gives full credit and scoring all abstentions gives zero.

Use `data/manifests/dev30.jsonl` and `data/manifests/test100.jsonl` for model inputs. Each row contains `question_id`, `document_id`, `page`, `image_path` and `question`. Store group labels, answers and reference derivations separately for scoring. Select with a fixed seed, record the manifest hashes, and check for duplicate IDs, missing images and development/test overlap. All three final systems read the same test manifest.

### 3. Build the single-pass baseline

For the 24 GB M4 Mac, the initial choice is Qwen3-VL-8B-Instruct with Q4_K_M weights, its matching vision projector and local llama.cpp inference. Pin the versions. Verify that both model components load and that an example request includes the page image. Inspect two different questions, then run the 30 development questions.

For each question, use the same full page, the original English question and one model call. Allow the model to do its own arithmetic. The output is a numerical answer and a scale, with scale drawn from the empty string, `thousand`, `million`, `billion` and `percent`. Save the question ID, raw response, parsed answer and time for every question, including abstentions. Reproduce the baseline score and example errors. Record image resolution, model version, prompt and generation settings. Use the same weights in all final variants.

**First run.** Start with a long edge of 1,600 pixels. On the two training examples, inspect table legibility and confirm that the same page images reach Qwen. Set baseline temperature to 0 and fix the output format. Allow a short calculation from the page and question. An example answer is `{"answer":39.1,"scale":"million"}`. Explain percentage representation and the empty scale for unscaled values in the English prompt. Run the baseline without cropping, OCR, a calculator or a corrective second model call.

**Run records.** Give each experiment a directory under `runs/<run_id>/`.

| File | Contents |
|---|---|
| `config.json` | Variant (A/B/C), code version, dataset and manifest hashes, model and projector revisions, llama.cpp version, image size, full prompts, generation settings and applicable tool budget. |
| `items/<question_id>.json` | Question and document IDs, raw response, parsed answer and scale, status, time and call count. Agent runs also include tool traces and crop paths. |
| `predictions.json` | Mapping from question ID to answer and scale, exported from completed records in the official evaluator’s format. |
| `metrics.json` and `errors.csv` | Overall and per-group correct counts, denominators, Exact Match, abstentions, timings and error IDs. Recreate these files from saved predictions. |

**Resuming.** Write each result to a temporary file and move it atomically to its final path. When settings and the manifest match, retry only missing questions or items interrupted by a technical failure. Valid answers, model abstentions and malformed model outputs are completed measurements. Keep the first completed response. Log technical failures such as connection loss separately. Start a new run when settings change. Publish the final score after accounting for every question.

**Baseline completion check.** Run all 30 development questions after the two examples. Interrupt once at a question boundary and resume. Existing answers must remain intact. Regenerate the same score table from saved predictions and use the completed run to measure accuracy and time.

### 4. Build and test the tools

The measured baseline is 16/30, with 10/15 direct and 6/15 arithmetic questions correct. Changing only the scale label recovers six of the fourteen errors in a diagnostic check. These are development findings. Measure the agent’s effect separately.

**Calculator.** Use `scripts/financial_tools.py`. The model selects the operation and ordered operands. Each source operand includes the number as printed, its period and its scale. Implement sum, difference, average, ratio and percentage change as named Python operations. Parse decimal text with `Decimal`, convert compatible magnitudes to a common unit, and round only the final output. Use the old value as the denominator for percentage change. Preserve accounting negatives in parentheses. Return clear errors for missing inputs, incompatible units and a zero denominator.

Immediately run `tests/test_financial_tools.py` without loading Qwen. Check the tool’s output or error code against the expected result for each input.

| Case | Expected result |
|---|---|
| KEMET investment from 2,870 thousand to 977 thousand | New minus old is −1,893 thousand |
| BCE real estate value from 758 to 948 | Percentage increase of 25.07% to two decimal places |
| 1 million plus 250 thousand | 1.25 million when the requested output scale is million |
| A rate rising from 10% to 12% | Relative increase of 20% and a difference of 2 percentage points |
| Zero denominator, or adding a monetary amount to a share count | Record the reason and return no numerical answer |

**Cropping.** Use `scripts/document_tools.py`. The inputs are the source page and a model-selected box in normalized 0–1 coordinates `[left, top, right, bottom]` with the origin at the top left. Map the box using the actual image and PDF dimensions and render the region directly from the source PDF at higher resolution. Return the crop, coordinates used and source page ID. Return a tool error for a reversed or empty box. Reuse the PDFium renderer and atomic file writer.

Test orientation and boundaries first on a synthetic page with distinguishable corners. Then display the marked full Black Knight training page beside the crop. The manually selected tool-test box must show “Contract assets,” 2019 and 37.8 together. In a live agent run the model selects the box.

**Evidence reading and verification.** For each operand, Qwen’s visual reading must include the source region ID, row label or relevant phrase, period, printed number and unit. Scale evidence may appear in a cell, table heading or paragraph. Distinguish an unknown unit from a genuinely dimensionless ratio. Check that values, periods and unit evidence are present and that the requested operation can use them. The model chooses its next action from the feedback. Reserve reference answers, task labels and annotated boxes for scoring and human inspection.

Test hand-written records with complete evidence, a missing year, a missing unit and conflicting periods. In the first real Qwen check, inspect the Black Knight value 37.8 and its million scale, and the KEMET values under the 2018 and 2019 columns. Record missing headings explicitly. Introduce OCR on a selected crop if development reveals a concrete reading problem. Give B and C the same access to OCR.

### 5. Integrate the agent and run the development experiments

**Decision loop.** Use `scripts/run_agent.py` with the existing local model server, frozen manifests, per-question records and evaluator. B and C share the runner. Use the recorded A predictions as the baseline.

1. Show the full, unmarked source page and question. The model identifies the evidence it needs and selects a region.
2. Show the crop. The model extracts evidence and chooses an action. It can answer a supported direct reading, call the calculator, or identify a missing heading or second value and request another region when permitted.
3. Return the tool result to the model. An arithmetic answer must match the source operands and the calculator output. Record the observation, selected action, tool input and output, call counts, elapsed time and stop reason.
4. Allow at most two re-reads after the first crop and at most five tool calls overall. Failed actions consume budget. Stop if the same action and observation produce no progress. Submit a supported answer or abstain if the budget expires with insufficient evidence. Count abstentions in the denominator.

Test the loop first with scripted responses for a supported answer, a new crop after a missing heading, feedback after an invalid operation and termination at the budget. Also collect real Qwen action traces to demonstrate agent behavior.

**From two training examples to six development questions.** Run both training questions end to end and use the records to reopen the page, first box, source values and result. In the frozen dev30 order, take the first three questions in each group without consulting A’s outcomes. These six debugging questions are part of the 30. Check B and C traces for actual reinspection. If no natural example produces a re-read, run a separate development control with the heading cropped out and inspect the response to feedback. Exclude the intervention from the main score.

**Run B and C on all 30 development questions.** B can make one crop, read evidence and calculate. C can additionally re-examine the page after feedback. Keep the model, original page, initial cropping method, calculator and evaluator common to both. Use separate run directories for B and C with their final development settings. Reuse completed records only for matching versions and settings. When either changes, create a new experiment. Verify that each variant covers all 30 IDs and that saved predictions reproduce its score.

Report overall and per-group Exact Match, answers corrected and lost, errors recoverable by changing only the scale, abstentions, median time and call counts for A/B/C. C minus A measures the overall system difference. C minus B measures the difference attributable to the option to re-read. When assessing the calculator alone, compare the model and Python results with the same operands and operation. Report the measured difference even if accuracy falls. Complete error analysis and freeze the configurations before the 100-question final comparison.

### 6. Final comparison and error analysis

Freeze all settings after development. Run A, the single-pass baseline, B, the agent that can inspect its first region once and calculate, and C, the full agent, on the same 100 test questions. B and C share the model, first-crop method, verification and calculator. Failed or unanswered B items remain in the denominator. Use C minus B for the net effect of feedback-driven reinspection and C minus A for the overall system effect. To examine the calculator separately on arithmetic questions, hold the source numbers and operation fixed and compare model arithmetic with the Python result.

Use official TAT-DQA Exact Match as the primary metric. Export predictions with the question ID, answer and scale expected by the evaluator. Report total and per-group correct counts and denominators, baseline errors corrected, correct baseline answers lost, abstentions, time and tool usage. Where reference evidence exists, inspect the first step at which the answer went wrong. Use the source image to explain wrong rows, periods, numbers, signs, scales, operations and unproductive re-reads. Report uncertainty when the cause is unclear. Keep the same question list if performance declines.

**Completion check.** Match IDs one to one across the three runs and confirm that each covers the same 100 questions. Generate the results table and paired error table from the records. C’s net gain in correct answers over A must equal the number corrected minus the number lost.

### 7. Deliverables

The README must include setup, dataset and model versions, license and attribution, a single-question demo, and commands for running and scoring the variants. Recognize completed records by question ID when resuming. Use a new run when settings change. TAT-DQA is licensed under CC BY 4.0. Local inference is our first choice. Before switching to an API, specify what data will be sent and set request, rate and cost limits.

Plan for a seven-page report with one page for the problem and objective, one for data and scope, two for the agent and tools, one for experiments and results, one for error analysis, and one for limitations and conclusions. In the live demo, show the original page, selected region, change in action, source number and result. In the presentation, place the demo example alongside the results for the full test set. During the final rehearsal, use a clean terminal to run one question from the README and reconstruct the three result tables from saved predictions.

## Sources

- Course handout provided in class, *AID 401 Agentic Systems for Computer Vision*, pp. 1–7.
- [TAT-DQA example, evaluation and license](https://nextplusplus.github.io/TAT-DQA/)
- [TAT-DQA data files and pinned revision](https://huggingface.co/datasets/next-tat/TAT-DQA/tree/bc46208b22f0bfe47152c98fd0938d238ce868c2)
- [Local Qwen3-VL-8B-Instruct model package](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF)
