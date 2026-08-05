# Qwen3.5-9B 多智能体数学推理实验

本项目在老师指定的 MATH-500 之 200 题子集上，系统比较单模型推理、
Self-Consistency、多智能体辩论和选择性验证引导协作。所有方法使用同一个
`unsloth/Qwen3.5-9B`、同一推理后端、同一 answer parser/evaluator 和同一批题目，
并记录完整提示词、原始输出、答案、随机种子、token 成本及多智能体轨迹。

实验已全部完成，包括五种主方法、三组核心消融和 Failure Analysis。本文只描述
最终实验设计与结果，不使用阶段性命名或中间运行结果。

详细资料：

- [最终实验协议](docs/experiment_protocol.md)
- [最终实验结果](docs/experiment_results.md)
- [代码说明](docs/code_guide.md)
- [Failure Analysis](analysis/failure_cases.md)

## 研究问题

1. 增加推理采样或多智能体协作能否提高 Qwen3.5-9B 的数学推理准确率？
2. 选择性触发验证与协作，能否在准确率和 token 成本之间优于无条件辩论？
3. Verifier、选择性协作和 Solver prompt 多样性分别起到什么作用？

## 固定实验设置

| 项目 | 固定值 |
|---|---|
| 基础模型 | `unsloth/Qwen3.5-9B` |
| 模型 revision | `005429cee5cb648998cf2b70eebdd83175989c9a` |
| 权重 | BF16，不量化 |
| 推理后端 | vLLM 0.26.0，OpenAI-compatible API |
| GPU | 1 × NVIDIA GeForce RTX 4090 |
| 数据集 | `HuggingFaceH4/MATH-500` |
| 数据集 revision | `6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be` |
| 评测子集 | 老师指定的 200 题，Level 1–5 各 40 题 |
| 基础 seed | `20260801` |
| 基础生成参数 | `max_tokens=1024`、`temperature=0`、`top_p=1` |
| 原生 thinking | 关闭，`enable_thinking=false` |
| 公共组件 | 同一个 backend、answer parser、evaluator、token accounting |

题目 ID 固定在 [math500_selected_ids.txt](docs/math500_selected_ids.txt)，抽取后的数据为
`data/math500_selected_200.jsonl`。数据准备程序会严格检查总数、重复、缺失和
Level 分布，不会在样本缺失时静默替换题目。

## 比较方法

### Direct

单次确定性调用，要求只返回 boxed answer，不要求展示推理。

### Chain-of-Thought

单次确定性调用，要求分步骤推理并以 boxed answer 结束。

### Self-Consistency

对同一道题独立生成 5 个 CoT 候选，使用 `temperature=0.7`、`top_p=0.95` 和不同
seed，对解析成功的规范化答案做多数投票；平票时采用固定的候选顺序规则。

### Vanilla Multi-Agent Debate

3 个 Agent 先独立求解，再进行 1 轮同伴审阅。每个 Agent 只读取其他 Agent 的上一轮
输出，最终对最后一轮答案做多数聚合。该方法不使用 Verifier 或特权 Judge。

### Selective Verification-Guided Collaboration（Proposed）

Proposed 使用两个独立 Solver、Verifier 和 Final Judge：

1. Solver-A 与 Solver-B 独立求解，B 默认被要求采用不同思路或检查路径。
2. 两个答案一致时调用轻量 Verifier；验证通过则提前结束。
3. 答案不一致或轻量验证失败时调用完整 Verifier。
4. 只有 schema 有效且指出具体问题的 critique 才能触发定向修正。
5. 每个 Solver 最多修正一次，随后由 Final Judge 汇总当前候选。

该方法限制 `max_context_chars=6000`、单题预算 `max_total_tokens=16000`，并完整记录
Solver、Verifier、修正和 Judge 的调用成本及终止原因。

## 主实验结果

Level 列为正确题数，每个 Level 共 40 题。Token 包含该方法的所有模型调用，而不只
统计最终答案。

| 方法 | Overall | L1 | L2 | L3 | L4 | L5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct | 71/200 (35.5%) | 21 | 23 | 15 | 7 | 5 | 25,432 |
| Chain-of-Thought | 113/200 (56.5%) | 33 | 30 | 26 | 18 | 6 | 175,874 |
| Self-Consistency | 120/200 (60.0%) | 36 | 30 | 24 | 19 | 11 | 888,680 |
| Vanilla Multi-Agent Debate | 147/200 (73.5%) | 36 | 35 | 32 | 25 | 19 | 1,952,481 |
| Proposed | 164/200 (82.0%) | 36 | 36 | 36 | 32 | 24 | 1,226,343 |

在统一评测条件下，Proposed 获得最高准确率，比 Vanilla Debate 高 8.5 个百分点，
同时少使用约 37.2% 的 token。相较 Self-Consistency，Proposed 高 22 个百分点，
但成本也更高。随着难度上升，所有方法准确率均下降；Proposed 在 Level 5 达到
24/40，是五种主方法中的最高值。

主实验机器可读汇总位于：
`results/full/full_experiment_seed_20260801.aggregate.json`。

## 核心消融

每个对照使用独立配置和完整 200 题运行。三组 Proposed 对照是各自独立重跑，不能与
主实验行机械视为同一次运行。

| 消融 | Variant | Accuracy | Total tokens |
|---|---|---:|---:|
| Verifier | Proposed | 162/200 (81.0%) | 1,247,588 |
| Verifier | no_verifier | 157/200 (78.5%) | 652,143 |
| 协作触发 | Selective | 160/200 (80.0%) | 1,243,400 |
| 协作触发 | always_debate | 159/200 (79.5%) | 1,447,991 |
| Solver prompt | different_solver_prompt | 159/200 (79.5%) | 1,251,835 |
| Solver prompt | same_solver_prompt | 162/200 (81.0%) | 1,126,767 |

Verifier 在本次运行中带来 2.5 个百分点提升，但显著增加成本；选择性协作与
always-debate 准确率接近，同时节省约 14.1% token。不同 Solver prompt 在本次独立
运行中没有表现出优势，因此不能把 prompt 多样性视为已经被证实的收益来源。

完整的总体、Level 1–5、输入/输出 token 和生成次数见：

- [消融 Markdown 汇总](results/ablations/summary/ablation_summary.md)
- [消融 CSV](results/ablations/summary/ablation_summary.csv)
- `results/ablations/summary/ablation_summary.json`

## Failure Analysis

| 类别 | 条件 | 案例数 |
|---|---|---:|
| A | Direct 错，Self-Consistency 对 | 3 |
| B | Self-Consistency 错，Proposed 对 | 3 |
| C | 初始至少一个 Solver 正确，Vanilla 最终变错 | 1 |
| D | 初始错误，协作后变正确 | 3 |
| E | 两个 Solver 初始都错，最终仍错 | 3 |
| F | Solver 初始正确，但 Verifier 错误否定 | 0 |
| G | Verifier 发现具体错误并纠正 | 3 |
| H | 可能存在 answer parser / 格式边界问题 | 3 |

[failure_cases.md](analysis/failure_cases.md) 保存题目、gold answer、各方法答案、关键
trace、答案转移和 token 成本；[summary.csv](analysis/summary.csv) 提供机器可读索引。
自动 failure label 只是分析辅助，必须结合完整 raw trace 人工复核。F=0 只表示没有
满足当前结构化证据条件的样本，不代表 Verifier 不会发生此类错误。

## 可复现性与证据

每份 JSONL trace 均以 `run_start` 开始，并记录模型、revision、服务参数、数据选择、
方法配置、生成参数、seed 和 Git 状态。每次模型调用先以 `model_generation` 事件同步
写入，随后才写方法级结果。最终 `run_summary` 只从此前的不可变事件计算。

输出缺失、模型失败、运行中断、样本不足或 Mock 输出都不能视为成功。完整运行只有在
200 个唯一结果全部存在时才生成 complete summary。解析失败按错误计入且保留证据。

真实 JSONL 体积较大，默认不提交到 Git，但保留在实验环境的 `results/full/` 和
`results/ablations/` 中。仓库提交最终 aggregate、消融汇总和 Failure Analysis，
所有报告指标仍应能够回溯到原始 trace。

## 仓库结构

```text
multi-agent/
├── configs/full/                 # 五种主方法的最终配置
├── configs/ablations/            # 三组消融的六份最终配置
├── data/math500_selected_200.jsonl
├── docs/
│   ├── experiment_protocol.md    # 最终实验协议
│   ├── experiment_results.md     # 最终结果和限制
│   ├── code_guide.md             # 实现、数据流和日志说明
│   └── math500_selected_ids.txt
├── analysis/                     # Failure Analysis
├── results/ablations/summary/    # 消融 CSV/JSON/Markdown 汇总
├── scripts/                      # 服务、聚合和分析脚本
├── src/math_collab/              # 实验实现
└── tests/                        # 单元与 Mock 测试
```

## 复现实验

### 1. 安装与测试

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/pip install -e .
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m unittest discover -s tests -v
```

### 2. 准备固定数据

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli prepare-data \
  --ids docs/math500_selected_ids.txt \
  --output data/math500_selected_200.jsonl
```

### 3. 检查模型并启动 vLLM

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli probe-model \
  --model-dir /root/autodl-tmp/math-collab/models/unsloth--Qwen3.5-9B \
  --output artifacts/environment/model_compatibility_full_20260801.json

scripts/start_vllm.sh
```

### 4. Preflight 与 smoke test

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli preflight \
  --configs configs/full/direct.json configs/full/cot.json \
    configs/full/self_consistency.json configs/full/vanilla_debate.json \
    configs/full/selective_verification.json \
  --model-report artifacts/environment/model_compatibility_full_20260801.json \
  --output artifacts/environment/full_preflight_20260801.json

/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/selective_verification.json --limit 5 --tag smoke-selective
```

### 5. 完整 200 题运行

完整运行必须显式传入 `--full`。五种方法分别执行：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/direct.json --full --tag full-200-direct-seed-20260801
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/cot.json --full --tag full-200-cot-seed-20260801
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/self_consistency.json --full --tag full-200-sc-seed-20260801
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/vanilla_debate.json --full --tag full-200-vanilla-seed-20260801
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/selective_verification.json --full \
  --tag full-200-selective-verification-seed-20260801
```

中断后使用完全相同的配置、tag 和选择参数，并传入 `--resume <trace.jsonl>`。Runner
会拒绝配置漂移、重复成功键和对已完成轨迹的续跑。

### 6. 消融与报告

六份消融配置位于 `configs/ablations/`，先各运行 5 题 smoke，再用 `--full` 完成
200 题。报告脚本均为 fail closed：缺少题目、trace 不完整、模型/数据 provenance
不一致或非目标参数漂移时直接失败。

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python scripts/aggregate_full_results.py \
  --summaries <five-full-summary-json-files> \
  --preflight artifacts/environment/full_preflight_20260801.json \
  --output results/full/full_experiment_seed_20260801.aggregate.json

/root/autodl-tmp/math-collab/venvs/runtime/bin/python scripts/aggregate_ablations.py \
  --run ablation1_proposed=<summary.json> \
  --run ablation1_no_verifier=<summary.json> \
  --run ablation2_proposed=<summary.json> \
  --run ablation2_always_debate=<summary.json> \
  --run ablation3_different_solver_prompt=<summary.json> \
  --run ablation3_same_solver_prompt=<summary.json> \
  --output-json results/ablations/summary/ablation_summary.json \
  --output-csv results/ablations/summary/ablation_summary.csv \
  --output-markdown results/ablations/summary/ablation_summary.md
```

Failure Analysis 使用 `scripts/analyze_failure_cases.py`，完整参数示例见
[最终实验协议](docs/experiment_protocol.md)。

## 已知限制

- 公共 evaluator 不支持一般符号代数等价判断，单位或等价表达可能产生假阴性。
- `max_tokens=1024` 可能截断较长的 Solver、Verifier 或 Judge 输出。
- Verifier JSON 由本地 schema 校验；无效输出会保留但不会驱动修正。
- 单题预算在调用前使用字符数保守估算，实际成本以服务端 token 为准。
- 消融每个对照只有一次完整 200 题运行，不应过度解释小幅准确率差异。
- Failure Analysis 标签是启发式结果，不是人工标注真值。

项目的强制科研规则见 [AGENTS.md](AGENTS.md)：可复现性优先于方法复杂度，任何缺失
证据都不能按成功结果报告。
