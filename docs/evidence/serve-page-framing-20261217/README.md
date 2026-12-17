# Chat 和 Files 分页的响应长度核对

## 何时会影响应用

自定义 SDK 传输有可能交给应用一份完整 JSON，同时保留不一致的
`Content-Length`。旧版会推进游标，甚至据此缩页重试。此问题在可注入的
内存传输上复现。原有 Python 标准库内置传输已检查提前断开和分块终止。
此次没有观察到设备服务发出错误长度。

[独立客户端](readback.json) `782f5967924e` 的 Chat 历史恢复、仓库内的
[Python SDK 读取器](../../../tools/serve_chat_storage/python_client.py)和
[Python](../../../tools/serve_responses/files_client.py)、
[Node](../../../tools/serve_responses/files_client.mjs) 的 Files 分页助手，
都会在交付成功页或根据 503 缩页前检查声明长度。

- 定长响应按 UTF-8 字节计数，包括空白。拒绝多值、符号、非十进制、
  实际字节数不符和同时声明分块的响应。接受合法的前导零。
- 无长度或只有分块标志时由传输确认结束。透明解压后，声明长度描述压缩字节，
  无法拿解压后的大小直接比较。压缩数据的完整性由传输检查，应用保留解压后总预算。
- 成功页不合格会报错，Files 已交付的页仍有效，Chat 不返回半段历史。
  长度不符的 503 交还调用方，不据此再次 GET。读取端不自动重发写请求。

Files 和官方 Python SDK 助手按仓库路径使用。Node Files 助手复用
[Node 传输模块](../../../tools/examples/js/node_transport.mjs)的长度判断。
独立包的八个文件只覆盖 Chat 和 Responses。rev794 的随包文件保持原样。

## 验证

在 `de6a261cb` 和候选上使用[同一批输入](cases.py)。复用
[已存 Chat](../serve-chat-incarnation-20261217/README.md) 和
[Files](../serve-file-list-memory-20261217/README.md) 的实机 JSON。
Chat 另加中文和尾随空白，区分字符数和字节数。每项核对 HTTP 方法、选项、
游标、结果和请求数量。六个 SDK 版本覆盖 Python 2.8.1、2.33.0、
3.42.1、3.55.1 的同步与异步入口，以及 Node 6.34.0、7.47.0。
Chat 还覆盖标准库入口。以下为模拟传输结果，无法推算线上故障率。

| [配对回放](results.json.gz) | 正常交付 | 拒绝不一致成功页 | 保留 503 | 旧版 GET | 新版 GET |
|---|---:|---:|---:|---:|---:|
| 已存 Chat，396 组 | 132 | 176 | 88 | 924 | 660 |
| Files，240 组 | 80 | 80 | 80 | 360 | 280 |

既有 209 组历史标识、256 组 Files 等待指示的结果和请求序列一致。
两组并行调度的外层命令退出码为 1，未取得独立的子进程退出码。
13 份结果齐全，错误输出为空。[核验程序](verify.py)逐项比对旧证据和等待下限。
[定向检查](checks.json.gz)共 390 次测试执行，包含套件间重复用例。
保留首轮 Node 桥接失败。测试替身已重新导出生产长度校验，16 项桥接复测通过。
HTTPX 最初自动给模拟分块响应补上长度，形成冲突。固定输入头后只重放这四版
Python SDK 的配对组。两项初始失败均保留，未改服务协议或上线条件。

执行 `python3 -IB docs/evidence/serve-page-framing-20261217/verify.py` 检查证据。
本组按 L1 验证，无模型启动、GPU 推理、完整性能测试或双包发行。
