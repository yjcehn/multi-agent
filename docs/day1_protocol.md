# Day 1 protocol

## Fixed assets

- Base model: `unsloth/Qwen3.5-9B`
- Model revision: `005429cee5cb648998cf2b70eebdd83175989c9a`
- Weights: original BF16 safetensors; no quantization
- Inference: vLLM OpenAI-compatible server
- Dataset: `HuggingFaceH4/MATH-500`
- Dataset revision: `6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`
- Selection: the exact unique IDs in `docs/math500_selected_ids.txt`

## Fairness controls

Direct, CoT, and Self-Consistency share one model server, backend adapter,
answer parser, evaluator, and token-accounting implementation. Prompts differ
only where the reasoning method requires it. Direct and CoT use deterministic
decoding. Self-Consistency uses five independently seeded samples at temperature
0.7 and top-p 0.95.

Qwen3.5's native hidden thinking mode is disabled consistently for all three
methods through `chat_template_kwargs.enable_thinking=false`. This makes Direct
a true no-rationale baseline while CoT and Self-Consistency elicit visible
reasoning through their method prompts. The setting is recorded in every trace.

The evaluator is a conservative, deterministic MATH-style equivalence checker:
it first compares normalized TeX strings and then tries safe numeric or symbolic
equivalence. Parse failures count as incorrect and remain visible in the trace.

## Required order

1. Run the complete mock/unit suite.
2. Run all three methods on one selected real problem.
3. Run all three methods on the first five selected real problems.
4. Run all three methods on 20 selected problems: first four of every level in
   teacher-file order.
5. Stop. Do not launch a 200-problem run on Day 1.

An interrupted phase must be rerun into a new output file; output files are
append-only evidence and are never hand-edited.
