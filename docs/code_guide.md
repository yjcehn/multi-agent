# 代码说明

本文说明 Day 1 代码的职责、调用关系、实验数据如何流动，以及后续增加多智能体方法时应该复用哪些组件。

## 一、整体设计

项目将“模型调用”和“推理方法”拆成两个独立接口：

- `ModelBackend` 只负责把一个提示词发送给模型，并完整返回生成结果和元数据。
- `ReasoningMethod` 只负责组织提示词、调用一次或多次模型，以及决定最终答案。

答案解析、正确性评估、token 统计和 JSONL 日志位于公共模块中。Direct、CoT 和 Self-Consistency 均复用这些实现，避免不同方法采用不同评估标准。

```mermaid
flowchart LR
    CLI[命令行 cli.py] --> Runner[实验编排 runner.py]
    Config[day1.json] --> Runner
    Data[选定的 200 题 JSONL] --> Runner
    Runner --> Method[ReasoningMethod]
    Method --> Backend[ModelBackend]
    Backend --> VLLM[vLLM OpenAI-compatible API]
    VLLM --> Method
    Method --> Parser[AnswerParser]
    Parser --> Evaluator[MathEvaluator]
    Runner --> Tokens[TokenAccounting]
    Runner --> Trace[只追加 JSONL 轨迹]
    Runner --> Summary[汇总 JSON]
```

参考答案只在 `runner.py` 的评估阶段使用，不会传给推理方法或模型后端。

## 二、目录与文件职责

```text
multi-agent/
├── AGENTS.md                         # 强制性科研与编码规则
├── README.md                         # 安装、数据准备和实验命令
├── configs/day1.json                 # Day 1 固定实验配置
├── data/math500_selected_200.jsonl   # 老师指定的 200 题
├── docs/
│   ├── code_guide.md                 # 本文
│   ├── day1_protocol.md              # 公平性控制与运行顺序
│   └── math500_selected_ids.txt      # 老师指定的题目 ID
├── scripts/start_vllm.sh             # 启动本地 vLLM 服务
├── src/math_collab/                  # 项目代码
└── tests/                            # Mock 与单元测试
```

大型模型、虚拟环境、原始数据缓存和真实实验结果不提交到 Git。`.gitignore` 会忽略 `data/raw/`、`results/` 中的实验 JSON/JSONL，以及环境兼容性报告；对应目录中的 `.gitkeep` 只用于保留目录结构。

## 三、命令行入口

`src/math_collab/cli.py` 是统一入口，安装项目后对应 `math-collab` 命令，也可以使用 `python -m math_collab.cli`。

它提供三个子命令：

### `prepare-data`

调用 `data.py` 下载固定 revision 的 MATH-500 `test.jsonl`，再按照 `docs/math500_selected_ids.txt` 精确抽取题目。

只有以下条件全部成立时才会生成最终文件：

- 指定 ID 总数为 200；
- 实际抽取题目总数为 200；
- level 1–5 各 40 题；
- 没有重复 ID；
- 没有缺失 ID。

任何条件不满足都会抛出 `DatasetValidationError`，不会静默补题或替换题目。

### `probe-model`

调用 `model_probe.py` 检查已经下载到本地的模型。它不会下载模型，主要负责生成兼容性证据：

- 对比指定 revision 和 Hugging Face 当前 revision；
- 读取 `config.json` 并确认模型架构；
- 检查配置、Tokenizer 和权重索引等必需文件；
- 对 4 个 safetensors 分片计算 SHA-256；
- 检查当前 vLLM 是否包含 Qwen3.5 实现；
- 记录 GPU、驱动、显存和磁盘信息。

探测成功只代表具备启动条件，真正的兼容性仍以 vLLM 服务成功启动并完成一次推理为准。

### `run`

调用 `runner.py` 执行分阶段实验。命令强制要求提供 `--limit` 或 `--per-level`，两者互斥：

- `--limit N`：按照老师文件顺序选择前 N 题；
- `--per-level N`：按照老师文件顺序选择每个 level 的前 N 题。

如果两者都不提供，程序直接报错。因此 Day 1 的 CLI 不存在默认运行完整 200 题的路径。

## 四、公共数据结构

`src/math_collab/types.py` 定义四类实验数据：

### `GenerationConfig`

保存单次生成参数，包括：

- `max_tokens`
- `temperature`
- `top_p`
- `seed`
- `enable_thinking`
- `stop`

该数据类不可变。需要调整参数时通过 `with_overrides()` 创建新实例，避免某个方法意外修改其他方法使用的配置。

### `ModelMetadata`

保存模型来源和运行环境，包括模型名、revision、dtype、量化方式、推理后端、GPU、服务参数、生成参数和 API 地址。

### `GenerationResult`

表示一次实际模型调用，保存：

- 完整提示词；
- 可见输出和 reasoning content；
- 原始输出；
- 模型名和随机种子；
- finish reason；
- token 用量和延迟；
- 服务端返回的完整 JSON。

### `ReasoningResult`

表示一种推理方法在一道题上的结果，保存最终答案、所有候选、投票详情和实际生成参数。

## 五、模型后端

后端代码位于 `src/math_collab/backends/`。

### `ModelBackend`

`base.py` 中的抽象接口规定所有后端必须提供：

- `metadata`：返回模型和环境信息；
- `generate(prompt, config)`：完成一次生成并返回 `GenerationResult`。

推理方法只依赖该接口，不直接依赖 vLLM、HTTP 或 Mock 实现。

### `MockModelBackend`

`mock.py` 按初始化时给定的顺序返回固定响应，用于验证方法逻辑、日志结构和 token 汇总。

Mock token 数只是按空格切分得到的近似数，不能作为真实模型 token 用量，也不能作为模型实验结果。

### `OpenAICompatibleBackend`

`openai_compatible.py` 向本地 vLLM 的 `/chat/completions` 发送请求：

1. 将 prompt、采样参数、seed 和 `enable_thinking` 组装为请求体；
2. 禁用环境代理，确保 localhost 请求不会被代理服务器截获；
3. 解析第一条 choice；
4. 保存 content、reasoning content、finish reason、token 用量和完整服务端响应；
5. 将 HTTP 错误或连接错误转换为带上下文的 `RuntimeError`。

当前实现面向本地 vLLM，默认单次请求超时为 1800 秒。

## 六、推理方法

方法代码位于 `src/math_collab/methods/`。

### `ReasoningMethod`

`base.py` 定义统一的 `run(problem, backend, config)` 接口。方法可以调用后端一次或多次，但不能访问参考答案。

### Direct

Direct 要求模型只返回 `\boxed{answer}`，不输出解释。每道题调用模型一次。

### Chain-of-Thought

CoT 要求模型逐步推理，并以一个 `\boxed{answer}` 结束。每道题调用模型一次。

### Self-Consistency

Self-Consistency 默认执行 5 次 CoT 采样：

1. 将 temperature 调整为 0.7、top-p 调整为 0.95；
2. 第 `i` 个候选使用 `base_seed + i`；
3. 保存每个候选的完整生成结果和解析答案；
4. 对标准化答案进行多数投票；
5. 平票时优先选择最早出现的候选，再按答案字符串排序；
6. 保存票数、候选顺序、解析失败数和最终候选索引。

没有成功解析的候选不会参与投票，但仍完整保存在轨迹中。如果所有候选都解析失败，最终答案为 `None`。

## 七、答案解析与评估

`src/math_collab/answers.py` 由所有方法共同使用。

### `AnswerParser`

解析顺序如下：

1. 搜索所有 `\boxed{...}` 和 `\fbox{...}`；
2. 使用括号深度处理嵌套 TeX，并选择最后一个 boxed answer；
3. 如果不存在 boxed answer，从末尾开始查找 “final answer is”“answer:” 或 “therefore”；
4. 清除外围空格、美元符号和句末标点；
5. 无法解析时返回 `None`。

### `normalize_answer`

对答案执行轻量标准化，例如：

- 删除 `\left` 和 `\right`；
- 将 `\dfrac`、`\tfrac` 统一为 `\frac`；
- 删除部分 TeX 间距和普通空白；
- 统一减号；
- 去除外围标点和美元符号。

### `MathEvaluator`

评估顺序如下：

1. 比较标准化后的答案字符串；
2. 如果字符串不同，尝试安全数值计算；
3. 数值比较使用 `math.isclose`；
4. 其他情况判为不匹配。

安全数值计算只允许数字、括号和基本算术运算，并支持简单整数 `\frac{a}{b}` 与 `\pi`。它不会执行任意 Python 代码，也不支持一般变量表达式的符号代数等价判断。

## 八、数据处理

`src/math_collab/data.py` 将数据集名称和 revision 固定在代码中。

处理流程为：

1. 下载固定 revision 的原始 `test.jsonl`；
2. 读取老师指定的 ID，忽略空行和以 `#` 开头的注释；
3. 按 `unique_id` 建立原始数据索引；
4. 严格检查总数、重复、缺失和 level 分布；
5. 保留老师文件顺序，并附加 `teacher_order`、`source_index`、数据集名和 revision；
6. 先写入同目录临时文件，再原子替换最终 JSONL。

只有完整校验通过后才会执行第 6 步。

## 九、实验编排

`src/math_collab/runner.py` 负责把全部组件连接起来。

一次运行的主要步骤是：

1. 加载固定的 200 题 JSONL；
2. 根据 `--limit` 或 `--per-level` 选择本次样本；
3. 从配置构建 `GenerationConfig` 和 `ModelMetadata`；
4. 创建一个共享 backend、parser 和 evaluator；
5. 根据配置创建 Direct、CoT 和 Self-Consistency；
6. 生成包含 UTC 时间、标签和随机后缀的唯一 `run_id`；
7. 写入 `run_start`；
8. 对每道题依次运行所有方法并写入 `example_result`；
9. 汇总正确数、解析失败和 token 用量；
10. 写入 `run_summary` 和独立汇总 JSON。

每个“题目 × 方法”的基础 seed 按下面的规则生成：

```text
基础 seed + 题目序号 × 100 + 方法序号 × 10
```

Self-Consistency 再在此基础上为 5 个候选依次增加 0–4。这样能够避免不同题目和方法意外复用同一个 seed，同时仍可根据配置复现。

`run_start` 还会记录当前 Git commit 和工作区是否存在未提交改动。

## 十、实验日志与 token 统计

### JSONL 日志

`src/math_collab/jsonl_log.py` 实现只追加日志：

- 如果目标文件已经存在，拒绝覆盖；
- 每写入一个事件就执行 `flush` 和 `fsync`；
- 每条记录包含 schema version、run ID、事件类型和 UTC 时间。

这保证运行中断时已经写入的证据仍然保留。中断后应使用新 tag 或新 run ID 重新运行，不能编辑旧文件。

### Token 统计

`src/math_collab/token_accounting.py` 统一累加 prompt token、completion token、total token 和生成次数。

如果服务端没有返回 total token，则使用 prompt token 与 completion token 之和。Self-Consistency 的 5 次生成会全部计入，而不是只统计最终获胜候选。

## 十一、配置与服务脚本

`configs/day1.json` 是 Day 1 的唯一实验配置来源，固定记录：

- 模型名称和 revision；
- dtype 与量化方式；
- vLLM 版本、API 地址和 GPU；
- 最大上下文、显存利用率和 reasoning parser；
- 数据集路径与 revision；
- 方法列表；
- 基础生成参数和 Self-Consistency 参数。

`scripts/start_vllm.sh` 从 `/root/autodl-tmp/math-collab` 读取虚拟环境、模型和缓存目录，然后启动 OpenAI-compatible 服务。默认只监听 `127.0.0.1:8000`，不会暴露到外网。

## 十二、测试

测试全部使用 Python 标准库中的 `unittest`：

- `test_answers.py`：boxed answer、fallback、标准化和数值比较；
- `test_data.py`：正确选择、缺失 ID 和重复 ID；
- `test_logging.py`：只追加日志和 token 累加；
- `test_methods.py`：统一后端接口、SC 候选保存、投票、平票规则和 seed。

运行命令：

```bash
/root/autodl-tmp/math-collab/venvs/runtime/bin/python \
  -m unittest discover -s tests -v
```

## 十三、增加新方法

Day 2 增加多智能体方法时，应遵循以下步骤：

1. 在 `methods/` 下新增 `ReasoningMethod` 子类；
2. 继续通过传入的同一个 `ModelBackend` 调用模型；
3. 使用公共 `AnswerParser` 解析所有候选；
4. 将每个智能体、每一轮的生成结果放入 `candidates` 或新增的结构化 trace 字段；
5. 在 `runner.build_methods()` 中注册配置名称；
6. 使用公共 evaluator 和 token accounting；
7. 先添加 Mock 测试，再运行真实 smoke test。

新方法不得读取参考答案、绕过统一后端、丢弃失败候选或只保存最终答案。

## 十四、当前边界

- CLI 只实现 Day 1 的三种基线，尚未实现两种多智能体方法。
- 模型下载过程不在项目代码中；项目只校验已下载的本地模型并启动服务。
- evaluator 不支持完整的符号代数等价判断。
- `max_tokens=1024` 可能截断较长的 CoT 和 Self-Consistency 输出。
- 真实实验 trace 默认不提交到 Git，需要在实验环境中单独保存和备份。
