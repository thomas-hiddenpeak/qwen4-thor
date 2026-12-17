# 会话追加回执的身份和内容核对

2026-12-17，L1。更新 [Python](../../../tools/serve_responses/stream_client.py) 的同步和异步入口及 [Node](../../../tools/serve_responses/stream_client.mjs) 的 `recoverStoredWrite`。设备 rev792 与回退包未变。

## 接入

按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)选择独立包 `4a8a30dfd0f3`。[文件清单](readback.json)记录了 8 个文件和前后两版归档的完整 SHA-256。可回到[上一版](../serve-inline-output-values-20261217/README.md)。回退会失去本页的新增检查。

需要原生服务声明 [stored_write_receipts](../serve-stored-write-client-20261217/README.md)。写入前持久保存租户、操作键、原始目标含查询串和 JSON 正文。丢失确认后传给 `recover_stored_write`、`recover_stored_write_async` 或 `recoverStoredWrite`。SDK 只发一次带 `q4t_replay_only` 的查询。收到 `ResponseStreamProtocolError` 时，保留原操作和返回记录供核查，不能据此再次写入、批准或执行工具。回执对应原操作。最新状态另做 GET。

- 核对顺序、标识、状态、调用方、异步标记、名称、参数、结果和同批可确定的隐式调用号。存档中的程序调用仍需服务端在执行时核对权限。
- 核对消息附件、引用、工具发现与审批、命令、补丁、程序、搜索及解释器内容。按原查询的 `include` 处理图片、日志、分数、来源和推理密文。检查 MCP 凭据和容器域密钥没有被回显。保留同名的函数参数属性。
- 只给引用的请求只能绑定条目 ID 并检查公开视图。已存调用号、恢复出的日志与网页图片只有服务端持有原始记录，客户端不能独立证明这些新增值。压缩触发器只核对返回条目的类型和密文前缀中的 ID，密文真实性由原生服务验证。不能从这些检查推断一次工具已成功执行。

## 验证

[原生样本](native.py)使用[已核对的磁盘驱动](../serve-invocation-type-20261217/README.md)。该驱动之后服务端仅有[对象内存准入变更](../serve-dense-object-reply-20261217/README.md)，条目规范化、查回和可见字段规则未变。独立临时目录中 46 组真实写入及按键查询一致。样本中的命令、MCP、媒体和压缩内容只做存档，未执行命令或访问外部服务。保留 3 个原生 400 样本和修正夹具前的 6 个 400、1 个 409。它们未作为成功回执。

[矩阵](matrix.py)复用原 40 例，加入 46 组原生回执和 106 组单字段变造。旧版误收 103 组。最终包拒绝全部变造并保持正例与原错误传播。Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口及 Node 6.34.0、7.47.0 共 10 种调用方式，最终包 1,920 次模拟 POST 均核对目标、键、正文、标记及调用次数。原版两批共 1,920 次，函数和消息中间版 1,160 次另存，均不计入最终包。211 项 Python、202 项 Node 及 32 项直接合同检查通过。扩展内建工具检查后，合同校验器导入的两个函数原文哈希相同，复用 32 项结果。

[离线核验](verify.py)读取[结果](results.json.gz)和已提交输入重建矩阵。运行 `python3 -IB docs/evidence/serve-recovered-item-identity-20261217/verify.py`。本轮没有模型启动、在线请求、服务更新或整机维护。完整随包核验留至下一次综合发行。
