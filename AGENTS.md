# Project

Multi-agent mathematical reasoning research project.

## Goal

Evaluate multi-agent collaboration using Qwen3.5-9B on the teacher-specified
200-problem subset of MATH-500.

## Model

Use:

https://huggingface.co/unsloth/Qwen3.5-9B

Do not silently replace the base model.

## Dataset

Use:

https://huggingface.co/datasets/HuggingFaceH4/MATH-500/tree/main

Evaluation must use exactly the 200 teacher-specified problems.

## Required methods

1. Direct
2. Chain-of-Thought
3. Self-Consistency
4. Vanilla Multi-Agent Debate
5. Selective Verification-Guided Collaboration

## Experimental rules

- All methods must use the same base model.
- Use a common inference backend.
- Use a common answer parser and evaluator.
- Record input tokens and output tokens.
- Record prompts, raw outputs, answers, seeds and configs.
- Never fabricate experimental results.
- Never silently replace missing dataset items.
- Run smoke tests before full experiments.
- Preserve complete multi-agent traces.
- Treat a missing output, interrupted run, parse failure, or unavailable model as
  missing evidence, never as a successful result.
- Every reported metric must be reproducible from a committed config and an
  immutable JSONL trace. Do not hand-edit experimental outputs.
- Clearly label mock, smoke, partial, and full runs. Mock outputs must never be
  reported as model results.

## Coding rules

- Inspect existing code before making changes.
- Plan before implementing large changes.
- Keep modules independently testable.
- Run relevant tests after changes.
- Do not add unnecessary frameworks or dependencies.
- Do not start model training unless explicitly requested.

## Research priority

Reproducibility > fair comparison > complete traces > method complexity.
