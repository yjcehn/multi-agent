# Reproducible multi-agent reasoning on MATH-500

This repository evaluates `unsloth/Qwen3.5-9B` on the teacher-selected
200-problem subset of MATH-500. Day 1 implements three single-model baselines:
Direct, Chain-of-Thought (CoT), and Self-Consistency (SC, `N=5`).

The research rules in [AGENTS.md](AGENTS.md) are mandatory: results are never
fabricated, missing examples are never substituted, and complete prompts and
raw generations are retained in JSONL traces.

## Storage layout

The repository contains code, configs, the selected public dataset, and
experiment traces. Large runtime assets live outside Git:

```text
/root/autodl-tmp/math-collab/
├── hf-cache/
├── models/unsloth--Qwen3.5-9B/
└── venvs/runtime/
```

The pinned sources are:

- model: `unsloth/Qwen3.5-9B`
- model revision: `005429cee5cb648998cf2b70eebdd83175989c9a`
- dataset: `HuggingFaceH4/MATH-500`
- dataset revision: `6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`

## Setup and checks

The core package and mock tests use only Python's standard library. Install it
editable in the runtime environment:

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/pip install -e .
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m unittest discover -s tests -v
```

Prepare and strictly validate the selected dataset:

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli prepare-data \
  --ids docs/math500_selected_ids.txt \
  --output data/math500_selected_200.jsonl
```

The command fails without writing the selected file unless all invariants hold:
200 total, 40 at each level 1-5, no duplicate IDs, and no missing IDs.

Probe the local model and environment:

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli probe-model \
  --model-dir /root/autodl-tmp/math-collab/models/unsloth--Qwen3.5-9B \
  --output artifacts/environment/model_compatibility.json
```

## vLLM server and experiments

Start the pinned local model through vLLM's OpenAI-compatible API:

```bash
scripts/start_vllm.sh
```

In another shell, run the staged checks:

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --limit 1 --tag real-1
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --limit 5 --tag smoke-5
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --per-level 4 --tag day1-20
```

Each run creates a timestamped JSONL trace and summary JSON under `results/`.
The 20-problem command deterministically chooses the first four selected
examples of each level in teacher-file order. It does not run all 200.

## Trace schema

Every trace begins with a `run_start` event containing the full model,
environment, method, generation, data-selection, and seed configuration.
Every `example_result` stores the prompt, complete provider response, raw output,
parsed answer, reference answer, token usage, latency, and correctness. SC
records all five candidate responses plus vote counts, tie-breaking order, and
the selected candidate. A final `run_summary` is derived only from the preceding
example events.
