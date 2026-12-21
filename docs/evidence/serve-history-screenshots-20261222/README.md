# 提交历史游标前检查计算机截图来源

[主单 #1233](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1233) · A01、A07、A08、A12 · L1 · [读取手册](../../SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择)

普通和 beta Responses 输入、会话列表与单项都用本提交的 [Python](../../../tools/serve_responses/write_client.py) 或 [Node](../../../tools/serve_responses/write_client.mjs) 源码。
地址未被选中时，原生投影会移除该字段。文件 ID 始终可见。请求显示地址后，应当只得到一项合法来源。核对不访问网址、不读文件或解码图像，也不授予执行权限。
[助手摘要](helpers.json)与[验证清单](change-validation.json)按版本记录。

## 为什么要保留两个原生对照

[本机驱动](native.py)复用[同一段 C++ 探针](../serve-history-media-pages-20261221/probe.cpp)，每次在空的临时目录内执行原生处理器。未启动服务、模型或网络传输。

- [旧库](../serve-history-media-pages-20261221/native-link.json)早于计算机工具的媒体检查。双来源可被写入，显式选择时两个字段都能读回。默认投影只剩文件 ID。六次操作完整保留。
- 当前库取自此前校验过的本机归档。提取后核对摘要，按[既有链接步骤](../serve-compaction-agents-20261221/review-link.py)对照 1,159 项源码。[链接记录](native-link.json)与[当前服务证据](../serve-compaction-agents-20261221/review-units-link.json)的源清单、引擎及库摘要一致。
- [两次记录](native.json.gz)中，当前库的 5 项合法来源各经输入解析、会话创建、默认和全选列表与单项，合计 30 次。18 项反例各经两种入口，36 次均返回 400。覆盖文件 ID、网址字节上限、无来源、双来源、空值、内联填充、数据 URI 和额外字段。内联小样用于来源格式检查。实际图像与文件引用另复用[设备回包](../serve-native-computer-20261221/thor.json.gz)。

## 客户端回放

新增单测在基线 `716e38b6c` 上先出现 Python 五次漏拒，Node 在应拒绝非法文件 ID 时继续返回。修订后 Python 30 项及 Node 22 项聚焦合同通过。

[回放程序](verify.py)保留[原结构用例](../serve-history-structured-20261221/verify.py)。其中 `screenshot` 和 `redacted` 只满足旧版成员类型检查。在已选择地址时，前者含双来源及损坏的数据 URI，后者没有来源。本轮按原生写入和读取语义拒绝这两项。原始证据未改。
在已确认游标后放入含错误尾项的页面，再从同一位置读取合法页。单项独立按 ID 读取。
四版 Python 同步及异步、两版 Node，使用密钥和适用的模拟工作负载身份。另覆盖 beta 多代理头、未选地址、旧库双来源及内容形似截图的普通工具字符串。

| 单次业务 GET 的结果 | [基线](before.json.gz) | [修订](after.json.gz) |
|---|---:|---:|
| 合法，结果不变 | 4,302 | 4,302 |
| 原本已拒绝 | 5,004 | 5,004 |
| 来源冲突或损坏 | 1,980 次误收 | 1,980 次拒绝 |

每版 11,286 次内存传输，逐条核对路径、查询、重试计数、代理头及完整结果。用 `python3 -IB docs/evidence/serve-history-screenshots-20261222/verify.py` 离线复核。
回退至 `716e38b6c` 后须由应用核对可见来源再提交进度。遇到旧记录冲突时保留游标、原件和回执，按原请求核实。默认隐藏的地址只能靠原件或获准的显式读取核对。独立读取包和设备 rev794 均未变。
