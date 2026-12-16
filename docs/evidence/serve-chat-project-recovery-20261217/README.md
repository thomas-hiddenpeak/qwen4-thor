# Chat 查发行记录时的进程恢复

2026-12-17，在 Thor 主机通过 L2。使用[完整源码示例](../../../tools/examples/response_project_receipt.py)、[已验客户端](../serve-chat-receipt-client-20261217/README.md)和[原生 Chat 创建回执](../serve-chat-creation-receipt-20261217/README.md)。设备 rev792 尚无服务端回执。独立包的八个文件未变，示例从完整仓库运行。

## 使用

应用为每个业务操作选择一个新私有目录，重启后须使用同一目录、原租户、相同入口与凭据。受信配置提供已批准的发布记录及其 SHA-256。以下示例的 `api` 是已配置的 Python `ChatClient`，`operation_dir` 位于项目的 `build/` 或 `.q4t-work/` 下。先确认代理透传创建键。

```python
from tools.examples.response_project_receipt import ChatReleaseLookup

job = ChatReleaseLookup(
    operation_dir, api, tenant="alpha", model="qwen3.8-flash-next",
    record="docs/evidence/serve-storage-guard-release-20261216/issued.json",
    sha256="be7e45cd3dbf0e3a4283d247138621eb343b0a192fb09efd8738a904c7b11fc0",
)
proof = job.start(capabilities=api.capabilities())
```

首次发送使用 `start`。若进程退出或回包丢失，重新构造同一操作后只调用 `job.resume(capabilities=api.capabilities())`。返回的证明包含完成 ID、工具调用 ID、发布号、原文引用和来源摘要。保留整个目录，不要手动删掉认领记录或换目录重试。

| 已保存的进度 | 调用 `resume` 后的行为 |
|---|---|
| 仅保存两把键和第一轮请求 | 按第一轮原键只查询。取得完整且合规的工具调用后才认领读取。 |
| 已认领读取，未保存结果 | 抛出 `UnresolvedRead`，由应用核对中断位置。 |
| 已保存读取结果和第二轮请求 | 按第二轮原键只查询。即使无法证明首发已经送达，也不会重发创建。 |
| 已保存最终证明 | 从本地返回，不读发布记录，不调用模型。 |

只有刚刚保存工具结果的进程可以发起第二轮创建。两轮均使用独立的键，最长回执期为 24 小时。查询遇到 409 时保留未知。遇到 `BlockingIOError` 时先等原持有者退出。私有文件中的摘要用于检测意外损坏，目录和客户端由应用信任。示例仅覆盖白名单中的只读发行记录，不能证明任意外部写操作只执行一次。

## 验收

[实机阶段](../serve-chat-creation-receipt-20261217/observation.json.gz)已经验证 TLS 和模型的两轮 Chat。本阶段逐项比对该记录的请求 JSON 值，使用独立操作键，在归档传输上模拟创建与查询。真实读取[发布记录第 4 至 6 行](../serve-storage-guard-release-20261216/issued.json#L4-L6)，核对回答为 792。未重新调用 GPU、实网或改动现有任务。

[进程记录](thor.json)包括 9 种中断或竞争路径，29 个 Python 进程，其中 10 次强制退出。两次回包均丢失时，进程依次查询工具调用、保存读取结果、提交第二轮、查回并保存证明。每个场景至多读取一次记录。认领后中断、尚未首发和写入争用均有独立断言。[15 项合同](contracts.log)覆盖新路径和已有 Responses 示例。运行 `python3 -IB docs/evidence/serve-chat-project-recovery-20261217/verify.py` 复核保存的结果及九项变异检查。[中断驱动](probe.py)只使用临时应用目录和记录回放。
