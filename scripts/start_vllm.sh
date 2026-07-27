#!/usr/bin/env bash
set -euo pipefail

RUNTIME_ROOT=/root/autodl-tmp/math-collab
MODEL_DIR=${MODEL_DIR:-${RUNTIME_ROOT}/models/unsloth--Qwen3.5-9B}
VLLM_BIN=${VLLM_BIN:-${RUNTIME_ROOT}/venvs/runtime/bin/vllm}
HF_HOME=${HF_HOME:-${RUNTIME_ROOT}/hf-cache}

export HF_HOME
export PATH="${RUNTIME_ROOT}/venvs/runtime/bin:${PATH}"

exec "${VLLM_BIN}" serve "${MODEL_DIR}" \
  --served-model-name unsloth/Qwen3.5-9B \
  --dtype bfloat16 \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.85 \
  --reasoning-parser qwen3 \
  --language-model-only \
  --host 127.0.0.1 \
  --port 8000
