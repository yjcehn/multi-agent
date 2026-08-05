# Day 2 实验协议

## 固定资源与公共组件

- 基础模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 权重：原始 BF16 safetensors，不量化
- 推理服务：与 Day 1 相同的 vLLM OpenAI-compatible server
- 数据集：与 Day 1 相同的 `HuggingFaceH4/MATH-500`
- 数据集 revision：`6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`
- 样本：精确使用 `docs/math500_selected_ids.txt`
- 公共实现：同一个 `ModelBackend`、`AnswerParser`、`MathEvaluator` 和 `TokenAccounting`

Day 1 的 Direct、CoT 和 Self-Consistency 定义不得改变。

## Vanilla Multi-Agent Debate

配置文件：`configs/day2_vanilla_debate.json`

- Agent 数：3
- `debate_rounds`：默认 1
- Round 0：三个 Agent 使用独立 seed 和相同基础模型，互相不可见
- Round 1：每个 Agent 只读取另外两个 Agent 的 Round 0 输出
- 后续轮：如果配置增加，只读取紧邻的上一轮
- 上下文：每个同伴输出最多 6000 字符，完整输出仍保存在 trace
- 最终答案：对最后一轮的规范化答案多数聚合
- 平票：Agent 编号更小者优先，再按答案字符串排序
- Verifier：禁止使用

必须保存每个 Agent 的每轮 prompt、raw output、parsed answer、token、seed 和 finish reason，并保存初始/最终聚合以及 Agent 层和聚合层的答案转移。

## Selective Verification-Guided Collaboration

配置文件：`configs/day2_selective_verification.json`

### 角色

- Solver-A：标准分步骤求解。
- Solver-B：独立求解，默认明确要求不同思路或检查路径；初始阶段不能看到 A。
- Verifier：使用结构化 JSON 检查一致性、首个关键分歧、推理步骤、A/B 具体问题、preferred solution 和 confidence。
- Final Judge：根据当前候选和 Verifier 决定给出最终答案。

### 编排顺序

1. A/B 独立生成初解。
2. A/B 规范化答案一致时调用轻量 Verifier。
3. 轻量 Verifier schema 有效、`passed=true` 且 A/B 均无问题时提前结束。
4. A/B 答案不同或轻量验证未通过时调用完整 Verifier。
5. 只有 schema 有效的完整 Verifier critique 才能触发修正。
6. 每个被指出问题的 Solver 最多修正一次。
7. 非提前结束路径调用 Final Judge。
8. 调用前预计超过 token budget 时终止，并使用当前候选聚合。

### 固定限制

- `max_context_chars=6000`
- `max_total_tokens=16000`
- `max_revision_rounds=1`
- 基础、完整 Verifier 和 Final Judge 的输出上限均不超过 1024
- 轻量 Verifier 输出上限为 384
- Prompt 不递归包含完整历史

### 消融开关

- `no_verifier`：不调用轻量或完整 Verifier。
- `always_debate`：A/B 一致时也强制完整验证和 Final Judge。
- `same_solver_prompt`：B 使用与 A 相同的标准求解模板。

三个开关默认均为 `false`。

## 指标定义

- `triggered_collaboration`：进入完整协作路径。
- `early_stop`：通过轻量验证或消融规则提前结束。
- `revision_count`：实际调用的修正次数。
- `structured_output_failures`：Verifier 输出无法通过 JSON schema 的次数。
- `wrong_to_correct`：初始规范化聚合错误、最终答案正确。
- `correct_to_wrong`：初始规范化聚合正确、最终答案错误。
- `role_tokens`：按 solver_a、solver_b、verifier 和 final_judge 分角色统计。

A/B 初始分歧形成 1:1 平票时，初始聚合固定选择更早的 Solver-A，用于一致地计算转移。参考答案只在方法结束后的 `outcomes.py` 中使用。

## 实验运行顺序

1. 运行完整 Mock/单元测试。
2. Vanilla Debate 和选择性协作分别运行 5 题 smoke。
3. 通过 smoke 门禁后运行分层 20 题，并在必要时运行分层 50 题进行校准。
4. 使用 `configs/full/` 中的固定配置完成五种主实验的 200 题运行。
5. 使用 `configs/ablations/` 中的六份独立配置完成三组核心消融，每组精确覆盖同一批 200 题。
6. 从不可变 JSONL trace 生成主实验汇总、消融汇总和 Failure Analysis。

本仓库已经完成上述最终 200 题主实验和三组消融。20/50 题运行保留为开发期
smoke/校准证据，不与最终 200 题结果混用。

任何校准或中断运行都必须保留原始 JSONL，并使用新的 run ID 重跑。不得覆盖或手工修改实验依据。
