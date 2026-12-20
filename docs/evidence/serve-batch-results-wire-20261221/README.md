# 按原输入核对批量向量和审核结论

2026-12-21 · [#1067](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1067) · A12、Q01 · L1。
基线 `d501bff8a`。按[接入示例](../../SERVE_ACCESS.md#批量向量和审核结果)使用[同版源码助手](helpers.json)。
没有改变服务、设备包、独立客户端或参考接口统计。回退到基线后应用需自行检查完整响应、行数和对应关系。

## 复现和验证

* 数据来自[主模型向量](../serve-embeddings-business-20261111/README.md)和
  [独立向量模型](../serve-native-embedding-business-20261111/README.md)的默认编码、直接输入 ID 和 32 维请求，
  以及[审核](../serve-moderations-business-20261111/README.md)的双文本、图片和图文请求。
  [样本](cases.py)读取 9 份归档请求的正文，逐条核对历史 SDK 实际发送的 JSON 和原始回包。用真实服务输出构造反例。
* 从三个原始结果中各删最后一行。两种向量由 6 行、11 行变为 5 行、10 行。审核由两行变为一行，
  剩下的唯一结论是未标记。54 个资源方法对照全部解码成功，说明 SDK 对象本身不能证明本次业务结果完整。
* [Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步及 [Node](probe.mjs) 6.34.0、7.47.0，
  各用静态身份夹具。除 Python 2.8.1 外另用工作负载身份夹具。令牌交换在进程内模拟。
  每种调用方式 109 例，18 种共 [1,962 个观测](observed.json.gz)。12 个方法与版本组合均对齐[恢复索引](../serve-conversation-pages-20261220/sdk.csv)。
* 除上述 54 个对照外，162 个原始回包和 18 个合成的恰好 0.5 边界均通过。默认编码对解码后的所有元素逐一比较，
  显式编码按原形式返回。1,458 个错误回包全部拒绝，覆盖部分响应、模型不符、下标和用量精度、
  维度、非有限值、类别缺失、分数和标记矛盾。沿用[向量验收](../../../tools/serve_responses/embeddings_acceptance.py)的归一化条件。
* 307、401、429、503、断线各 54 例。每例只发一次业务 POST。确认原客户端、请求和选择器保持不变。
  收紧图文输入结构后另对照 252 个受影响观测，结果相同。37 项 Python、33 项 Node 单元通过。
  两版 SDK 的[类型示例](types.mts)通过严格检查。用两行投影和本地模拟响应走通手册中两个语言示例。
* 不推断同形结果之间的语义归属。审核无逐条 ID。没有向服务器重新提交或新增原结果回执，断线须保留未决状态。
  没有验证真实身份供应商、代理、模型质量或新设备发行。

## 复核

在仓库根目录执行 `python3 -IB docs/evidence/serve-batch-results-wire-20261221/verify.py`。
追加 `--sdk` 和映射 JSON 路径可重跑内存对照。映射按[脚本](verify.py)中的六个版本名给出 Python 解释器或 openai 包目录。
类型示例的相邻 `../client/` 目录需包含本次写入助手的 Node 源码和声明，示例目录可解析对应的 openai 包。
用 `tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts` 检查。
