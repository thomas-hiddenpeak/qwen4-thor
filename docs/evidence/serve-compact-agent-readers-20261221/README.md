# 保留代理回合的压缩窗口

使用 [#1211 的服务端](../serve-compaction-agents-20261221/README.md)。压缩时若要保留代理调用间的插话或等待中的子代理消息，使用同提交的 [Python 或 Node 助手](../../SERVE_ACCESS.md#按原选择器计数和压缩)。选择多代理头和 beta 路径是两件事。旧服务 rev794 继续保留完整历史。

[独立八文件包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `4f2bba3fb4e6` 包含 Node 的待处理请求和旧响应读取器。已发送多代理请求时按原头选择 `readCompactWindow(pending, {multiAgent:true})`。离线核对用 `inspectCompactArchive(saved, {multiAgent:true})`。保留原件，勿重新执行历史调用。Python 的发送与解码、Node 的单次发送助手另取完整源码。[文件摘要](readback.json)给出回退包 `78007155ae59`。回退时保留完整历史和原始回包，用新读取器核对在途任务。

## L1 复核

* [用户插话](../serve-compaction-agents-20261221/retained.json)和[等待子代理](../serve-compaction-agents-20261221/wait.json)均来自原生合同测试。六版 SDK 的同步、异步及 Node 入口共 18 种组合。[改前](before-both.json.gz)两份窗口均遭拒绝。[改后](observed.json.gz)每组 48 个样本共 864 次，覆盖原文一致、选择器、配对、错误字段、重复键、引用和并行结果。正例核对完整解码对象，原件不补概率数组。两份回包也单独对照了普通和多代理 Schema。
* 两版 Node 直接读取解包后的新旧模块，共 [32 项](standalone.json)，均核对原生回包及未消费存档。Python 2.8.1、2.33.0、3.42.1、3.55.1 各 22 项压缩测试。Node 压缩测试 12 项，生成图与声明 16 项。首次手写用量漏了必填的 `cache_write_tokens`，补齐夹具后通过。[严格类型示例](types.mts)与同版三个声明文件在 TypeScript 5.9.3 对照 Node SDK 6.34.0、7.47.0 通过。
* [首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1215#pullrequestreview-6443955932)后把子代理消息的引用、可选概率和输入反例加入严格类型检查。对首版声明复现 [7 条编译诊断](review-types-before.txt)。修复后两版 SDK 均通过。仅声明文件变化，新归档的两版 Node 结果与首版一致。
* 传输使用内存响应，未启动服务、模型、真实工具或修改设备包。窗口标记的校验与是否能续答仍由服务端决定。只有原生样本来自原窗口，变体用于客户端检查，未重新签发。

从仓库根目录运行 `python3 -IB docs/evidence/serve-compact-agent-readers-20261221/verify.py` 核对记录。重放时将 SDK 版本标识映射到 Python 解释器或 Node 包目录的 JSON 传给 [replay.py](replay.py)，按顺序传仓库根、映射、工作目录下的新输出文件和 `after`。对照旧提交 `0f3bbbbc3` 可在最后附上旧助手目录并将模式改为 `before`。[独立包对照](package.py)依次接受候选 Git 树、新工作目录、旧包和同一映射。
