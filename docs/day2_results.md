# Day 2 实验结果

本文只报告由不可变 JSONL trace 和对应 summary 重算得到的结果。真实 trace 位于本机 `results/`，按 `.gitignore` 规则不提交到 Git；本文保留 run ID、配置和统计，不能替代原始实验依据。

Day 2 没有运行完整 200 题。

## 运行配置

- 模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 推理后端：与 Day 1 相同的 vLLM OpenAI-compatible API
- 数据：老师指定的同一 200 题 JSONL
- evaluator、answer parser、token accounting：与 Day 1 相同
- 稳定版代码 commit：`2aac0591b60f623b8a78f0ed54adc7af296b77eb`

## Vanilla Multi-Agent Debate

最终分层 20 题 trace：

```text
results/20260730T083047Z-day2-vanilla-20-87391baa.jsonl
results/20260730T083047Z-day2-vanilla-20-87391baa.summary.json
```

结果：

- 正确率：15/20，75%
- 初始聚合正确：15/20
- `wrong_to_correct`：2
- `correct_to_wrong`：2
- Agent 层 `wrong_to_correct`：5
- Agent 层 `correct_to_wrong`：5
- 最终解析失败：2
- 生成次数：120
- 总 token：191,289

每 level 正确数为 4、4、4、2、1。

## 选择性验证引导协作

### 分层 20 题

稳定版 trace：

```text
results/20260730T092448Z-day2-selective-20-stable-5ca590f4.jsonl
results/20260730T092448Z-day2-selective-20-stable-5ca590f4.summary.json
```

结果：

- 初始聚合正确：14/20，70%
- 最终正确：18/20，90%
- `wrong_to_correct`：4
- `correct_to_wrong`：0
- 触发完整协作：9
- 轻量验证早停：11
- 修正次数：4
- Verifier 结构化输出失败：2
- 最终解析失败：1
- 生成次数：73
- 总 token：114,780

每 level 最终正确数为 4、4、4、3、3。

### 分层 50 题

trace：

```text
results/20260730T093854Z-day2-selective-50-728c6f11.jsonl
results/20260730T093854Z-day2-selective-50-728c6f11.summary.json
```

结果：

- 初始聚合正确：36/50，72%
- 最终正确：45/50，90%
- `wrong_to_correct`：9
- `correct_to_wrong`：0
- 触发完整协作：22
- 轻量验证早停：28
- 修正次数：13
- Verifier 结构化输出失败：4
- 最终解析失败：2
- 生成次数：185
- 总 token：277,493
- 最大单题 token：12,819，低于 16,000 预算

分 level 转移：

| Level | 初始正确 | 最终正确 | wrong→correct | correct→wrong |
|---|---:|---:|---:|---:|
| 1 | 10/10 | 10/10 | 0 | 0 |
| 2 | 9/10 | 10/10 | 1 | 0 |
| 3 | 9/10 | 9/10 | 0 | 0 |
| 4 | 4/10 | 8/10 | 4 | 0 |
| 5 | 4/10 | 8/10 | 4 | 0 |

各角色 token：

| 角色 | 调用次数 | Prompt token | Completion token | Total token |
|---|---:|---:|---:|---:|
| Solver-A | 55 | 11,638 | 39,241 | 50,879 |
| Solver-B | 58 | 16,490 | 49,288 | 65,778 |
| Verifier | 50 | 90,400 | 7,412 | 97,812 |
| Final Judge | 22 | 50,813 | 12,211 | 63,024 |

## 同一分层 20 题比较

| 方法 | 正确 | 正确率 | 总 token |
|---|---:|---:|---:|
| Direct | 5/20 | 25% | 2,492 |
| CoT | 12/20 | 60% | 17,649 |
| Self-Consistency，N=5 | 14/20 | 70% | 88,009 |
| Vanilla Debate | 15/20 | 75% | 191,289 |
| 选择性验证引导协作 | 18/20 | 90% | 114,780 |

这些数字使用相同题目、模型、后端、parser 和 evaluator，但不同方法需要的调用次数不同，因此正确率与 token 成本必须同时比较。

## 校准说明

核心方法首次 20 题运行中，Full Verifier 和 Final Judge 的方法专属输出上限分别为 768 和 512，导致 3 个最终解析失败。该运行保留为校准证据：

```text
results/20260730T090708Z-day2-selective-20-87959f98.jsonl
```

稳定版没有提高 Day 1 的基础 `max_tokens=1024`，只将 Full Verifier 和 Final Judge 恢复到同一 1024 上限，并允许答案一致时 `first_key_disagreement=null`。随后重新执行 5 题和 20 题，旧 trace 未覆盖。

稳定版 20 题是在同一子集上根据通用截断问题校准后的结果，不能视为完全独立的无偏测试。50 题也包含这 20 题，不是独立 holdout。

## 主要失败模式

1. 长输出截断

   50 题中 43/185 次调用以 `length` 结束。两个最终解析失败案例中，A/B、Verifier 和 Judge 均未在上限内给出可解析终答。

2. Verifier JSON 不稳定

   4 次完整 Verifier 未通过 schema，其中 2 次被长度截断，2 次虽正常停止但没有给出可解析 JSON。代码会记录失败并禁止其 critique 驱动修正。

3. 截断文本触发 fallback parser

   某些未完成推理包含 “therefore” 等词，parser 可能把解释片段误识别为答案。为了保持与 Day 1 的公平比较，本阶段没有修改公共 parser。

4. 单位表达造成 evaluator 假阴性

   `test/geometry/473.json` 的模型答案为 `864`，参考答案为 `864 \mbox{ inches}^2`。当前公共 evaluator 按规范化字符串判错；本报告不手工改判。

5. Judge 无法挽救空候选

   当 A/B 都因截断没有 parsed answer 时，Final Judge 有时仍会截断或给出错误答案。后续应优先改善候选完成率，而不是增加更多讨论轮次。
