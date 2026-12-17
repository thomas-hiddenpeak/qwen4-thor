# 会话追加查回时核对引用的条目

2026-12-18，Thor 主机 L1。独立包 SHA-256 为 `ade4bd532cc449c2c88d829e4ed7c2dc96978848b95b344f489beec41a26c5f8`。与[前版](../serve-sdk-replay-redirects-20261218/README.md)比较，8 个文件中只改动 [Python](../../../tools/serve_responses/stream_client.py) 和 [Node](../../../tools/serve_responses/stream_client.mjs) 两个读取器。[摘要表](readback.json)同时保留前版包标识。

## 使用

从本提交运行 `python3 -IB tools/ci/client_handoff.py --build` 即可在 build/clients 下按摘要复建。用同一脚本的 `--check` 加归档路径核对。可配合 rev794 独立使用。回退客户端时可在[基线](base.txt)指定的提交上复建旧包，旧包对残缺引用的识别有限。未改动设备安装、服务回退包、TS 签名、鉴权或查回请求格式。

`recover_stored_write`、`recover_stored_write_async` 和 `recoverStoredWrite` 用原目标、原正文、原键及同一租户查回。若消息 ID 相符但缺少内容、工具缺少所需字段或来源不合法，抛出 `ResponseStreamProtocolError`。此时首次写入可能已生效。保留键与原请求，检查会话和条目状态，不自动补写。请求完全相同也不能从一个引用 ID 推知预期正文。

- 29 种会话条目的必填字段与公开类型表逐一对应。引用可省略 type 或置为 null。消息需要合法角色、状态与分段。按原查询选择是否返回图片地址。数组工具结果保留具体来源，字符串结果原样比对。
- 媒体检查不解析文件内容、不打开网址、不分配完整的媒体解码缓冲。只凭必填字段不能断言每一种内建工具的嵌套语义或后端执行都正确。
- 延续前版对 SDK 重试、目标和 HTTP 重定向的限制。设备上普通写操作仍需单独禁用自动重发和跳转。

## 如何复核

[六版 SDK 的对照](results.json.gz)使用四版 Python 同步和异步入口、两版 Node 异步入口。每个入口 53 个样例。回放旧包与新包共 530 对，保留 200 个正确结果和 20 个原有拒绝，修复 310 次误收。每次仅发一条带键和查回标志的 POST 请求，核对路径、正文、重试计数和调用前后的原参数。回包来自[原生 TLS 记录](../serve-response-media-sources-20261218/wire.json.gz)和[对照样例](cases.py)。模拟的是查回时的 HTTP 传输，未向设备发出新请求。

[Python 驱动](targets.py)与 [Node 驱动](targets.mjs)读取各自解包的文件。224 项 Python、212 项 Node 和 38 项生成协议回归通过。原先只有 ID 和类型的测试消息现在作为拒绝反例，正例加上实际可读取的内容。从根目录运行 `python3 -IB docs/evidence/serve-sdk-reference-receipts-20261218/verify.py` 可复核摘要、字段表、回包对应关系与测试结果。
