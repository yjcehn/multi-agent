# 最终实验结果

本文报告五种主方法、三组核心消融和自动 Failure Analysis。所有指标均由完整
200 题 JSONL trace 和对应 summary 生成，没有手工修改实验输出。

## 主实验

| 方法 | Overall | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct | 71/200 (35.5%) | 21/40 | 23/40 | 15/40 | 7/40 | 5/40 | 25,432 |
| Chain-of-Thought | 113/200 (56.5%) | 33/40 | 30/40 | 26/40 | 18/40 | 6/40 | 175,874 |
| Self-Consistency | 120/200 (60.0%) | 36/40 | 30/40 | 24/40 | 19/40 | 11/40 | 888,680 |
| Vanilla Multi-Agent Debate | 147/200 (73.5%) | 36/40 | 35/40 | 32/40 | 25/40 | 19/40 | 1,952,481 |
| Selective Verification-Guided Collaboration | 164/200 (82.0%) | 36/40 | 36/40 | 36/40 | 32/40 | 24/40 | 1,226,343 |

五种方法都使用同一个模型、200 题选择、后端、parser/evaluator 和基础生成设置。
完整主实验 aggregate 为：

```text
results/full/full_experiment_seed_20260801.aggregate.json
```

Proposed 比 Vanilla Debate 高 8.5 个百分点，并从 1,952,481 token 降到
1,226,343 token，成本约减少 37.2%。相较 Self-Consistency，Proposed 提升 22 个
百分点，但总 token 增加约 38.0%。这些比较说明协作质量与调用预算需要同时考虑。

## 消融实验

### Proposed vs no_verifier

| Variant | Overall | L1 | L2 | L3 | L4 | L5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Proposed | 162/200 (81.0%) | 36 | 38 | 37 | 31 | 20 | 1,247,588 |
| no_verifier | 157/200 (78.5%) | 36 | 36 | 36 | 29 | 20 | 652,143 |

移除 Verifier 后准确率下降 2.5 个百分点，但 token 减少 47.7%。Verifier 在本次运行
中提供了可见收益，同时也是主要成本来源之一。

### Selective Collaboration vs always_debate

| Variant | Overall | L1 | L2 | L3 | L4 | L5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Selective | 160/200 (80.0%) | 36 | 35 | 37 | 31 | 21 | 1,243,400 |
| always_debate | 159/200 (79.5%) | 35 | 36 | 36 | 32 | 20 | 1,447,991 |

两种策略准确率接近，Selective 少使用 204,591 token，约节省 14.1%。这支持仅在必要
时进入完整协作路径，而不是每题无条件辩论。

### different_solver_prompt vs same_solver_prompt

| Variant | Overall | L1 | L2 | L3 | L4 | L5 | Total tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| different_solver_prompt | 159/200 (79.5%) | 36 | 36 | 36 | 29 | 22 | 1,251,835 |
| same_solver_prompt | 162/200 (81.0%) | 36 | 36 | 36 | 32 | 22 | 1,126,767 |

本次独立运行中，相同 prompt 的结果略高且成本更低。由于每个条件只有一次完整运行，
该差异不能证明 prompt 多样性有害；更稳妥的结论是本实验没有观察到其稳定收益。

完整机器可读结果：

- `results/ablations/summary/ablation_summary.json`
- `results/ablations/summary/ablation_summary.csv`
- `results/ablations/summary/ablation_summary.md`

## Failure Analysis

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

详细案例见 `analysis/failure_cases.md`，机器可读索引见 `analysis/summary.csv`。自动标签
只用于案例筛选，仍需人工阅读完整 trace。F 类没有满足证据条件的样本，不能解释为
Verifier 不会错误否定正确答案。

## 完整性检查

- 主实验五种方法均完成 200/200 题；
- 六种消融均完成 200/200 题；
- Level 1–5 均为 40 题；
- 完整运行没有 `example_failure` 或 `example_exhausted`；
- 主实验 aggregate 和消融汇总均验证 trace、summary、配置和 provenance；
- 所有 token 包含候选、Agent、Verifier、修正和 Judge 的完整调用成本。

## 限制

1. evaluator 不支持一般符号代数等价判断，单位或格式差异可能造成假阴性。
2. `max_tokens=1024` 仍可能使长推理被截断。
3. Verifier JSON 依赖 prompt 约束和本地 schema 校验，不是服务端强制结构化生成。
4. 单题预算的调用前判断是字符数估算，正式成本以服务端 token 为准。
5. 每个消融条件只有一次 200 题运行，小幅差异不应被过度解释。
6. Failure Analysis 是启发式辅助分析，不是独立人工标注数据集。
