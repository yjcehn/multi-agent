# 最终实验协议

## 目标与范围

本协议固定五种主方法、三组核心消融及统一评测条件。全部正式指标使用老师指定的
MATH-500 之 200 题子集，Level 1–5 各 40 题。

## 固定资源

- 模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 权重：原始 BF16 safetensors，不量化
- 后端：vLLM 0.26.0 OpenAI-compatible API
- GPU：1 × NVIDIA GeForce RTX 4090
- 数据集：`HuggingFaceH4/MATH-500`
- 数据集 revision：`6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`
- 样本 ID：`docs/math500_selected_ids.txt`
- 公共组件：同一个 `ModelBackend`、`AnswerParser`、`MathEvaluator` 和 `TokenAccounting`
- 基础生成：`max_tokens=1024`、`temperature=0`、`top_p=1`、seed `20260801`
- Qwen 原生 thinking：关闭

参考答案只能在方法执行完成后的 evaluator/outcome 阶段读取，不能进入模型 prompt、
Verifier 或 Final Judge。

## 方法定义

### Direct

单次调用，只请求 boxed answer，不要求解释。

### Chain-of-Thought

单次调用，要求逐步推理并以 boxed answer 结束。

### Self-Consistency

生成 5 个独立 CoT 候选，候选使用 `temperature=0.7`、`top_p=0.95` 和递增 seed。
仅解析成功的答案参与多数投票；平票时优先更早候选，再按答案字符串排序。所有候选
无论成功与否都保存在 trace 中。

### Vanilla Multi-Agent Debate

- 3 个 Agent，1 个 debate round。
- Round 0 完全独立，使用不同 seed。
- Round 1 中每个 Agent 只读取其他 Agent 的 Round 0 输出。
- 同伴上下文上限为 6000 字符，完整原始输出仍写入 trace。
- 最终对 Round 1 的规范化答案做多数聚合。
- 不使用 Verifier 或特权 Judge。

### Selective Verification-Guided Collaboration

1. Solver-A 和 Solver-B 独立求解，B 默认要求采用不同思路或检查路径。
2. 答案一致时调用轻量 Verifier。
3. 轻量 schema 有效、`passed=true` 且未指出 A/B 问题时提前结束。
4. 答案不一致或轻量检查失败时调用完整 Verifier。
5. 只有有效完整 Verifier 给出的具体 critique 可以驱动定向修正。
6. 每个 Solver 最多修正一次。
7. 非早停路径由 Final Judge 汇总当前候选。
8. 调用前预计超过 16,000 token 单题预算时停止新增调用并聚合现有候选。

Verifier 和 Judge 不读取参考答案。无效或截断 JSON 计入
`structured_output_failures`，但不能驱动修正。

## 消融定义

每项消融使用独立配置文件，仅切换目标开关：

- Ablation 1：`Proposed` vs `no_verifier`
- Ablation 2：selective collaboration vs `always_debate`
- Ablation 3：`different_solver_prompt` vs `same_solver_prompt`

六份配置必须保持模型、dataset、backend、parser/evaluator、基础生成参数、上下文限制、
预算和修正轮数一致。汇总脚本会检查成对配置的非目标字段。

## 运行门禁

1. 运行全部单元与 Mock 测试。
2. 校验固定模型、本地权重和 vLLM 环境。
3. 对最终配置运行真实 5 题 smoke。
4. 通过 smoke 后，主实验五种方法分别运行完整 200 题。
5. 六份消融配置分别运行完整 200 题。
6. 从不可变 trace 生成主实验 aggregate、消融汇总和 Failure Analysis。

完整运行必须显式使用 `--full`。`--limit` 和 `--per-level` 只能用于 smoke 或诊断，
其结果不得作为完整实验指标。

## 日志与完整性

每次运行写入唯一的 append-only JSONL：

- `run_start`：完整配置、模型、数据、环境、Git commit 和 dirty 状态；
- `model_generation`：每次真实调用的 prompt、raw response、seed、finish reason、token；
- `example_result`：最终答案、gold answer、正确性、方法轨迹和 outcome；
- `run_summary`：仅从此前事件计算的汇总。

模型异常写为 `example_failure`；重试耗尽写为 `example_exhausted`。结果不足 200 题时
只能写 `run_incomplete`，不能生成完整 summary。中断续跑必须使用同一配置、tag、
选择参数和已有 trace，且不得重复成功键。

## 指标

- Overall 和 Level 1–5 accuracy；
- 输入 token、输出 token、总 token 和生成次数；
- parse failure、模型失败、重试耗尽和中断调用；
- `wrong_to_correct`、`correct_to_wrong`；
- 协作触发、早停、修正次数、Verifier schema 失败和角色 token。

准确率和 token 成本必须一起报告。解析失败按错误计入，不允许人工改判正式结果。

## Failure Analysis

正式分析命令同时传入五种主方法和六种消融的完整 summary：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python scripts/analyze_failure_cases.py \
  --summary direct=<summary.json> \
  --summary cot=<summary.json> \
  --summary self_consistency=<summary.json> \
  --summary vanilla_debate=<summary.json> \
  --summary proposed=<summary.json> \
  --summary ablation1_proposed=<summary.json> \
  --summary ablation1_no_verifier=<summary.json> \
  --summary ablation2_proposed=<summary.json> \
  --summary ablation2_always_debate=<summary.json> \
  --summary ablation3_different_solver_prompt=<summary.json> \
  --summary ablation3_same_solver_prompt=<summary.json> \
  --output-markdown analysis/failure_cases.md \
  --output-csv analysis/summary.csv
```

自动 failure label 是筛选辅助，不是绝对真值。未筛选到某类样本表示当前结构化证据
不足，不能被解释为该失败模式不可能发生。
