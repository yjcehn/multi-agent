# Day 1 实验协议（开发与复现规则）

本文保留 Direct、CoT 和 Self-Consistency 的公平性控制及开发阶段门禁。主实验
已经按照 `configs/full/` 完成 200 题运行；下方“停止”表示开发阶段协议在进入
完整运行前的停止点，不表示最终实验未运行完整 200 题。

## 固定资源

- 基础模型：`unsloth/Qwen3.5-9B`
- 模型 revision：`005429cee5cb648998cf2b70eebdd83175989c9a`
- 权重：原始 BF16 safetensors，不量化
- 推理服务：vLLM OpenAI-compatible server
- 数据集：`HuggingFaceH4/MATH-500`
- 数据集 revision：`6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`
- 样本选择：精确使用 `docs/math500_selected_ids.txt` 中互不重复的 ID

## 公平性控制

Direct、CoT 和 Self-Consistency 共用同一个模型服务、后端适配器、答案解析器、评估器和 token 统计实现。只有推理方法本身有需要时，提示词才会不同。Direct 和 CoT 使用确定性解码；Self-Consistency 使用 5 个具有独立随机种子的样本，temperature 为 0.7，top-p 为 0.95。

通过 `chat_template_kwargs.enable_thinking=false`，三个方法统一关闭 Qwen3.5 原生的隐藏思考模式。这样，Direct 是真正不输出推理过程的基线，而 CoT 和 Self-Consistency 通过各自的方法提示词引出可见推理。每份实验轨迹都会记录该设置。

评估器采用保守且确定性的 MATH 风格等价性检查：首先比较标准化后的 TeX 字符串，再尝试安全的数值等价性判断。当前版本不执行一般符号代数等价检查。解析失败记为错误，并保留在实验轨迹中。

## 开发阶段运行顺序

1. 运行完整的 Mock/单元测试套件。
2. 在 1 道选定的真实题目上运行全部三个方法。
3. 在前 5 道选定的真实题目上运行全部三个方法。
4. 在 20 道选定题目上运行全部三个方法：按照老师文件顺序，取每个 level 的前 4 题。
5. 开发阶段停止，不在该阶段启动完整 200 题实验；完整运行由通过门禁后的
   `configs/full/` 配置单独执行。

某个阶段一旦中断，必须重新运行并写入新的输出文件；输出文件是只追加的实验依据，绝不得手工编辑。
