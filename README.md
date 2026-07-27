# MATH-500 可复现多智能体推理实验

本仓库使用 `unsloth/Qwen3.5-9B`，在老师指定的 MATH-500 之 200 题子集上进行评估。Day 1 实现了三个单模型基线：直接回答（Direct）、思维链（Chain-of-Thought，CoT）和自洽性（Self-Consistency，SC，`N=5`）。

[AGENTS.md](AGENTS.md) 中的科研规则必须遵守：绝不伪造结果，绝不替换缺失样本，并在 JSONL 轨迹中保留完整提示词和原始生成结果。

代码模块、调用流程、数据结构和扩展方式详见[代码说明](docs/code_guide.md)。

## 存储布局

仓库包含代码、配置、选定的公开数据集和实验轨迹。大型运行时资源存放在 Git 仓库之外：

```text
/root/autodl-tmp/math-collab/
├── hf-cache/
├── models/unsloth--Qwen3.5-9B/
└── venvs/runtime/
```

固定的数据来源与版本如下：

- 模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 数据集：`HuggingFaceH4/MATH-500`
- 数据集 revision：`6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`

## 安装与检查

核心包和 Mock 测试只使用 Python 标准库。以可编辑模式将其安装到运行环境：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/pip install -e .
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m unittest discover -s tests -v
```

准备并严格校验选定的数据集：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli prepare-data \
  --ids docs/math500_selected_ids.txt \
  --output data/math500_selected_200.jsonl
```

只有同时满足以下条件，命令才会写入选定的数据文件，否则直接失败：总计 200 题、level 1–5 各 40 题、无重复 ID、无缺失 ID。

检查本地模型和运行环境：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli probe-model \
  --model-dir /root/autodl-tmp/math-collab/models/unsloth--Qwen3.5-9B \
  --output artifacts/environment/model_compatibility.json
```

## vLLM 服务与实验

通过 vLLM 的 OpenAI-compatible API 启动固定版本的本地模型：

```bash
scripts/start_vllm.sh
```

在另一个终端中依次运行分阶段检查：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --limit 1 --tag real-1
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --limit 5 --tag smoke-5
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day1.json --per-level 4 --tag day1-20
```

每次运行都会在 `results/` 下生成带时间戳的 JSONL 轨迹和汇总 JSON。20 题命令按照老师文件中的顺序，确定性地选择每个 level 的前 4 个样本，不会运行完整 200 题。

## 轨迹结构

每份轨迹都以 `run_start` 事件开始，其中包含完整的模型、环境、方法、生成参数、数据选择和随机种子配置。每条 `example_result` 保存提示词、服务端完整响应、原始输出、解析答案、参考答案、token 用量、延迟和正确性。SC 会记录全部 5 个候选响应，以及投票计数、平票处理顺序和最终选中的候选。最后的 `run_summary` 只根据此前的样本事件计算得出。
