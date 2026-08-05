# MATH-500 可复现多智能体推理实验

本仓库使用 `unsloth/Qwen3.5-9B`，在老师指定的 MATH-500 之 200 题子集上进行评估。Day 1 实现了直接回答（Direct）、思维链（Chain-of-Thought，CoT）和自洽性（Self-Consistency，SC，`N=5`）三个基线；Day 2 实现了基础多智能体辩论（Vanilla Multi-Agent Debate）和选择性验证引导协作（Selective Verification-Guided Collaboration）。

[AGENTS.md](AGENTS.md) 中的科研规则必须遵守：绝不伪造结果，绝不替换缺失样本，并在 JSONL 轨迹中保留完整提示词和原始生成结果。

代码模块、调用流程、数据结构和扩展方式详见[代码说明](docs/code_guide.md)。实验约束分别记录在 [Day 1 协议](docs/day1_protocol.md)和 [Day 2 协议](docs/day2_protocol.md)中，阶段结果与限制见 [Day 2 实验结果](docs/day2_results.md)。

## 最终完成状态

主实验和三组核心消融均已在同一批 200 道题上完成。所有运行使用同一个
`unsloth/Qwen3.5-9B`、同一个 vLLM 后端、同一个 answer parser/evaluator 和统一
token accounting；主实验结果目录没有被消融运行覆盖。

主实验总体结果如下：

| 方法 | 正确率 | 总 token |
|---|---:|---:|
| Direct | 71/200 (35.5%) | 25,432 |
| Chain-of-Thought | 113/200 (56.5%) | 175,874 |
| Self-Consistency | 120/200 (60.0%) | 888,680 |
| Vanilla Multi-Agent Debate | 147/200 (73.5%) | 1,952,481 |
| Selective Verification-Guided Collaboration | 164/200 (82.0%) | 1,226,343 |

消融汇总包含总体、Level 1–5 准确率和完整输入/输出/总 token 成本：

- `results/ablations/summary/ablation_summary.json`
- `results/ablations/summary/ablation_summary.csv`
- `results/ablations/summary/ablation_summary.md`

Failure Analysis 由不可变 JSONL trace 自动筛选，输出在：

- `analysis/failure_cases.md`
- `analysis/summary.csv`

自动标签仅用于辅助分析，不替代人工复核，也不作为新的实验指标。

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

### Day 2：Vanilla Multi-Agent Debate

开发阶段的 5 题 smoke 和分层 20 题命令如下；最终报告使用
`configs/full/vanilla_debate.json` 完成 200 题运行：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day2_vanilla_debate.json --limit 5 --tag day2-vanilla-smoke-5
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day2_vanilla_debate.json --per-level 4 --tag day2-vanilla-20
```

默认配置为 3 个 Agent、1 个 debate round。Round 0 完全独立，Round 1 只读取另外两个 Agent 的 Round 0 输出，不使用 Verifier。

### Day 2：选择性验证引导协作

开发阶段的 smoke、20 题和 50 题校准命令如下；最终报告使用
`configs/full/selective_verification.json` 完成 200 题运行：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day2_selective_verification.json --limit 5 \
  --tag day2-selective-smoke-5
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day2_selective_verification.json --per-level 4 \
  --tag day2-selective-20
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/day2_selective_verification.json --per-level 10 \
  --tag day2-selective-50
```

`--per-level 10` 精确选择每个 level 的前 10 题，共 50 题。该阶段结果是校准证据；
最终完整结果以 `results/full/` 中带 `full-200` 的轨迹和 summary 为准。

## 轨迹结构

每份轨迹都以 `run_start` 事件开始，其中包含完整的模型、环境、方法、生成参数、数据选择、随机种子和 Git 状态。每条 `example_result` 保存 `problem_id`、提示词、服务端完整响应、原始输出、解析答案、参考答案、token 用量、延迟和正确性。

- SC 保存全部 5 个候选及投票详情。
- Vanilla Debate 保存每个 Agent 的每一轮输出、初始/最终聚合和 Agent 级转移。
- 选择性验证方法保存 A/B 初解、Verifier 结构化决定、定向修正、Final Judge、角色 token、预算和终止原因。

最后的 `run_summary` 只根据此前的样本事件计算得出。

## 完整实验与断点续跑

主实验使用 `configs/full/` 下五份相互独立的配置，统一 seed 为
`20260801`。三个核心消融使用 `configs/ablations/` 下六份独立配置，保持
模型、数据、后端、parser/evaluator 和其他生成参数不变，仅切换对应消融开关。
必须先通过 preflight；完整运行只能显式传入 `--full`，不能由
`--per-level 40` 隐式触发：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli preflight \
  --configs configs/full/direct.json configs/full/cot.json \
    configs/full/self_consistency.json configs/full/vanilla_debate.json \
    configs/full/selective_verification.json \
  --model-report artifacts/environment/model_compatibility_full_20260801.json \
  --output artifacts/environment/full_preflight_20260801.json

/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/direct.json --full --tag full-200-direct-seed-20260801
```

消融完成后，使用以下脚本从完整 summary 和不可变 JSONL trace 生成报告：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python scripts/aggregate_ablations.py \
  --run ablation1_proposed=<summary> \
  --run ablation1_no_verifier=<summary> \
  --run ablation2_proposed=<summary> \
  --run ablation2_always_debate=<summary> \
  --run ablation3_different_solver_prompt=<summary> \
  --run ablation3_same_solver_prompt=<summary> \
  --output-json results/ablations/summary/ablation_summary.json \
  --output-csv results/ablations/summary/ablation_summary.csv \
  --output-markdown results/ablations/summary/ablation_summary.md

/root/autodl-tmp/math-collab/venvs/runtime/bin/python scripts/analyze_failure_cases.py \
  --summary direct=<summary> --summary cot=<summary> \
  --summary self_consistency=<summary> --summary vanilla_debate=<summary> \
  --summary proposed=<summary> \
  --output-markdown analysis/failure_cases.md \
  --output-csv analysis/summary.csv
```

每个已完成的模型调用会先作为 `model_generation` 事件同步写入 JSONL，再继续
方法级处理。模型异常写为 `example_failure`，达到重试上限写为
`example_exhausted`；存在缺失结果时只写 `run_incomplete`，不会生成伪完整汇总。
中断后使用相同配置、tag 和选择参数继续：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/direct.json --full \
  --tag full-200-direct-seed-20260801 \
  --resume results/full/direct/<run-id>.jsonl
```

续跑会拒绝配置漂移、已完成轨迹和重复成功键，并跳过已经写入的
`(problem_id, method)`。最终 summary 同时给出总体和 level 1–5 的准确率、输入
token、输出 token、总 token、重试事件与耗尽失败数。
