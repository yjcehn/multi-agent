# 最终实验结果

本文报告主实验、三组核心消融和自动 Failure Analysis。所有指标均由完整的
200 题 JSONL trace 和对应 summary 生成；不手工修改实验输出。

## 固定条件

- 模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 数据集：`HuggingFaceH4/MATH-500`
- 数据集 revision：`6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`
- 样本：`docs/math500_selected_ids.txt` 指定的 200 题，Level 1–5 各 40 题
- 推理后端：与所有方法相同的 vLLM OpenAI-compatible API
- answer parser、evaluator、token accounting：所有方法共享
- 生成 seed：主实验和消融均固定在各自配置中，消融只切换指定开关

完整运行均记录完整 prompt、raw output、parsed answer、finish reason、seed、token
用量和方法轨迹。运行中没有 `example_failure` 或 `example_exhausted`。

## 主实验

Level 列为各 level 的正确题数（每个 level 共 40 题）。

| 方法 | Overall | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct | 71/200 (35.5%) | 21 | 23 | 15 | 7 | 5 | 25,432 |
| Chain-of-Thought | 113/200 (56.5%) | 33 | 30 | 26 | 18 | 6 | 175,874 |
| Self-Consistency | 120/200 (60.0%) | 36 | 30 | 24 | 19 | 11 | 888,680 |
| Vanilla Multi-Agent Debate | 147/200 (73.5%) | 36 | 35 | 32 | 25 | 19 | 1,952,481 |
| Selective Verification-Guided Collaboration | 164/200 (82.0%) | 36 | 36 | 36 | 32 | 24 | 1,226,343 |

主实验总汇总：

```text
results/full/full_experiment_seed_20260801.aggregate.json
```

每个方法的 summary 同时包含 Level 1–5 的 input/output/total token，以及解析失败、
重试和中断调用统计。

## 三组核心消融

### Ablation 1：Proposed vs no_verifier

| Variant | Overall | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Proposed | 162/200 (81.0%) | 36 | 38 | 37 | 31 | 20 | 1,247,588 |
| no_verifier | 157/200 (78.5%) | 36 | 36 | 36 | 29 | 20 | 652,143 |

### Ablation 2：Selective Collaboration vs always_debate

| Variant | Overall | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Proposed / selective | 160/200 (80.0%) | 36 | 35 | 37 | 31 | 21 | 1,243,400 |
| always_debate | 159/200 (79.5%) | 35 | 36 | 36 | 32 | 20 | 1,447,991 |

### Ablation 3：different_solver_prompt vs same_solver_prompt

| Variant | Overall | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| different_solver_prompt | 159/200 (79.5%) | 36 | 36 | 36 | 29 | 22 | 1,251,835 |
| same_solver_prompt | 162/200 (81.0%) | 36 | 36 | 36 | 32 | 22 | 1,126,767 |

独立配置文件位于：

```text
configs/ablations/ablation1_proposed.json
configs/ablations/ablation1_no_verifier.json
configs/ablations/ablation2_proposed.json
configs/ablations/ablation2_always_debate.json
configs/ablations/ablation3_different_solver_prompt.json
configs/ablations/ablation3_same_solver_prompt.json
```

机器可读和 Markdown 汇总位于：

```text
results/ablations/summary/ablation_summary.json
results/ablations/summary/ablation_summary.csv
results/ablations/summary/ablation_summary.md
```

汇总脚本会 fail closed 检查：完整 200 题、Level 1–5 各 40 题、trace 与 summary
一致、固定模型和数据集 revision，以及成对消融的非目标参数一致。

## Failure Analysis

Failure Analysis 同时读取主实验五种方法和六种消融的完整 summary/trace，按记录的
evaluator、方法 outcome、Verifier schema 和 raw output 边界自动筛选代表性案例：

| 类别 | 含义 | 案例数 |
|---|---|---:|
| A | Direct 错，Self-Consistency 对 | 3 |
| B | Self-Consistency 错，Proposed 对 | 3 |
| C | 初始至少一个 Solver 正确，Vanilla 最终变错 | 1 |
| D | 初始错误，协作后变正确 | 3 |
| E | 两个 Solver 初始都错，最终仍错 | 3 |
| F | Solver 初始正确，但 Verifier 错误否定 | 0 |
| G | Verifier 发现具体错误并纠正 | 3 |
| H | 可能存在 parser/格式边界问题 | 3 |

输出文件：

```text
analysis/failure_cases.md
analysis/summary.csv
```

每个案例保存题目、level、gold answer、各方法答案、关键 trace、转移方向和完整
token 成本。failure label 只是分析辅助，不是绝对真值；F 类为 0 表示在现有结构化
证据条件下没有筛选到符合条件的样本，不应被解读为 Verifier 绝不会犯此类错误。

## 复现与证据规则

先运行测试和真实 smoke，再运行完整配置：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m unittest discover -s tests -v

/root/autodl-tmp/math-collab/venvs/runtime/bin/python -m math_collab.cli run \
  --config configs/full/selective_verification.json --full \
  --tag full-200-selective-verification-seed-20260801
```

完整运行必须显式传入 `--full`。真实结果 trace 默认被 `.gitignore` 忽略，必须在
实验环境中单独备份；summary、aggregate 和分析文件只能由脚本从 trace 重新生成。
解析失败、模型失败、中断或缺少样本均不能计为成功结果。

## 已知限制

1. evaluator 采用保守的标准化 TeX 和安全数值比较，不提供一般符号代数等价判断。
2. 解析失败按错误计入，并在 trace 和 summary 中保留证据。
3. Verifier 的 JSON schema 在本地校验；无效或截断输出不会驱动 Solver 修正。
4. Failure Analysis 的自动标签需要人工复核，不能替代对完整 raw trace 的阅读。
5. 不同方法调用次数不同，因此准确率必须和完整 token 成本一起解释。
