# Local vision-language model

All three systems use the official Qwen3-VL-8B-Instruct GGUF release at revision `f982a07559d4a2f6c8744d840bf6fccab30eea96`. A makes a single prediction from the page. B and C use the same model to locate evidence and review an answer. The project uses pretrained weights. The agent, OCR integration, evidence checks and calculator are implemented in this repository. [Pinned Qwen release](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/tree/f982a07559d4a2f6c8744d840bf6fccab30eea96)

| Component | Official file | SHA-256 |
|---|---|---|
| Language model, Q4_K_M | [Qwen3VL-8B-Instruct-Q4_K_M.gguf](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/blob/f982a07559d4a2f6c8744d840bf6fccab30eea96/Qwen3VL-8B-Instruct-Q4_K_M.gguf) | `67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2` |
| Vision projector, Q8_0 | [mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/blob/f982a07559d4a2f6c8744d840bf6fccab30eea96/mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf) | `c6ba85508d82f42590e6eb77d5340369ab6fecf107a7561d809523d8aa5f3bfd` |

From the project root, run the asset fetcher after creating the Python environment.

```sh
.venv/bin/python scripts/fetch_assets.py
```

The fetcher verifies both files and stores them in `data/models/<revision>/`. It also installs the pinned training data and evaluation scripts used during project setup. See the [asset downloader](../scripts/fetch_assets.py), [single-pass prompt and inference settings](../scripts/run_examples.py) and [selected review policy, prompts and tool budget](../experiments/review-policies/25cf00fa1094/config.json).
