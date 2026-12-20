# 单次发送时核对什么

[#1085](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1085) · A08、A12、Q01 · L1 · [操作手册](../../SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)

在首次发送前从[离线指南](../../../tools/serve_audit/single_attempt_guide.py)的 `direct_first_send` 和 `direct_phase`
选入口。62 个组合直接发送一次并检查结果，4 个 Node 压缩组合先保护首次写入，再把未等待的请求交给读取器。
已发送的操作不能重新调用这些助手做事后校验。断线或超时时只按原来的 `next_step` 保存现场或读取当前状态。

| [指南](guide.csv)按完整路径区分的入口 | SDK 组合 | 直接检查的历史记录 |
|---|---:|---:|
| [合成、转录、翻译](../serve-audio-results-20261221/README.md) | 18 | 162 |
| [多提示补全](../serve-completions-result-20261221/README.md) | 6 | 54 |
| [Decisions](../serve-decision-results-20261221/README.md) | 6 | 54 |
| [Embeddings 与 Moderations](../serve-batch-results-wire-20261221/README.md) | 12 | 108 |
| [Responses 计数和压缩](../serve-input-count-wire-20261220/README.md)，各含普通与 beta | 24 | 216 |
| 其他 9 个方法，沿用原来的状态、活动、可见性或待核实指引 | 54 | 0 |

原 [SDK 目录](../serve-conversation-pages-20261220/sdk.csv)和[恢复矩阵](../serve-conversation-pages-20261220/matrix.csv)不变。
以 `4514dd90d` 的命令输出为基线。去掉五个新增列后，120 行及表头逐字节一致。
其中 36 行已有[任务状态](../serve-cancellation-readback-20261220/README.md)或[可见性与活动](../serve-read-after-loss-20261220/README.md)读取记录。
另 18 行的 Upload 与 ChatKit 保留原指南的单独核实条件。读取到当前状态无法证明上次请求成功。

[普通删除](../serve-session-write-retry-20261218/README.md)的标记重试记录属于普通路径，不能推断 beta 实测也返回 409。
六版 beta 删除各有首次断线记录，保留同一选择器查询可见性。404 也可能源于权限或原本不存在。
指南未为其中任一路径增加删除凭据或重试能力。

## 如何复核

* 从仓库根目录运行 `python3 -IB docs/evidence/serve-single-result-guide-20261221/verify.py`。
  [复核脚本](verify.py)检查实际命令输出、三种选择器和[加载记录](imports.json)。另有[针对性测试](../../../tools/serve_audit/test_single_attempt_guide.py)。
* 594 次是历史抽核。每个入口取一条合法、一条受损和一次断线。按方法、完整路径、查询参数、
  SDK 版本、初始尝试次数、原结果和适用的身份模式匹配。Python 2.8.1 只取固定密钥的同步和异步共 6 条，
  其余三版 Python 各 12 条，两版 Node 各 6 条。未计入特意测试旧行为的对照。
* 若要重新核对源码导出，向脚本传入六版 SDK 的路径表。键采用指南的 `sdk` 列，值是解释器或 Node 包路径。
  [Python](load.py)检查实际模块、函数签名及异步性，[Node](load.mjs)加载 SDK 和对应的源码导出。
  历史传输观测和当前导出加载分别记录。没有重新请求服务或模型，也未改变业务执行。
* 指南和直接校验组合随完整源码提供，Node 压缩还要单次写入助手。回退到 `4514dd90d` 时，
  旧命令仍保留单次发送及丢失回执的处理规则，另按上表选择入口。设备 rev794 与八文件包均未改变。
