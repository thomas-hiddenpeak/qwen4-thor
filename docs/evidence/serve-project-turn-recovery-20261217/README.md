# 项目查询在多次中断后续接

2026-12-17，L2。完整仓库提供[查询示例](../../../tools/examples/response_project_receipt.py)和[合同测试](../../../tools/examples/test_response_project_receipt.py)。用已有[候选引擎与入口](../serve-dense-chat-page-20261217/README.md)验收。设备仍登记 rev792，未安装所需的服务端创建回执。独立客户端 `4acbcb41f513` 的八个文件不变。

## 用法

应用需保留每项操作的私有目录，确保同一租户、入口、凭据、模型和项目记录可以跨进程核对。使用信任的原生 TLS 服务、同步 Python SDK 和该服务的 `GET /v1/capabilities` 结果。确认中间网关透传 `Idempotency-Key`。从受信发布清单取得记录位置与哈希，不允许让模型选择路径。

```python
from tools.examples.response_project_receipt import ResponsesReleaseLookup
from tools.serve_responses.stream_client import ResponsePending

job = ResponsesReleaseLookup(
    operation_dir, client, tenant=tenant, model=model,
    record="docs/evidence/serve-storage-guard-release-20261216/issued.json",
    sha256="be7e45cd3dbf0e3a4283d247138621eb343b0a192fb09efd8738a904c7b11fc0",
)
try:
    proof = (job.start if new_operation else job.resume)(capabilities=capabilities)
except ResponsePending as pending:
    print(pending.status, pending.response_id)
```

- `operation_dir` 位于本仓库的 `build/` 或 `.q4t-work/` 下。事先创建受保护的父目录。只对新任务调用一次 `start`。收到排队或运行中状态后，按应用的等待策略再次调用 `resume`。出现断线也用原目录续接。每次调用最多发两次业务请求，全程关闭 SDK 自动重试。旧的手动 `prepare` 操作仍用原有[手动流程](../serve-project-receipt-recovery-20261217/README.md)。
- 先持久化原键和正文。有已核验 ID 时直接 GET，没有 ID 时只按键查询。只接受已完成的唯一指定工具调用。写入认领后读取[发布记录](../serve-storage-guard-release-20261216/issued.json#L4-L6)，持久化来源和回填后才首次发出第二轮。终态需要与前序回答、业务元数据和准确的发行号一致。以后从私有目录读回证明。未向应用交付中间文本片段。
- 409、记录损坏、已认领却没有工具结果时，保留未知并核查。不要重建操作或手工删除文件。目录含业务数据，摘要只能帮助发现意外损坏。创建回执保留 24 小时，不延长原资源寿命。示例限于只读记录，未保证任意外部副作用都只执行一次。

## 真实 Responses 结果

[预检](preflight.log)核对 1,156 个引擎输入与 91 个入口输入。[租约](lease.json)持续 50.21 秒，50 次 NVML 查询正常。采样不能排除轮询间隔内的短暂活动。模型仅启动一次，9 条原生 TLS 业务请求含一次能力查询。8 个客户端进程使用 Python SDK 2.8.1、2.33.0、3.42.1、3.55.1。[实际进程和回包](observation.json.gz)覆盖两项独立查询。

| 故障 | 客户端动作 | 结果 |
|---|---|---|
| 首轮 JSON 返回 queued，第二轮 SSE 确认排队并保存 ID 后强退 | 两轮各用一次 GET 读取原 ID | 一次工具读取，回答 792，再次续接无请求 |
| JSON 和 SSE 首次都在收到响应头后、读取正文前强退 | 各发一次仅查询请求，原键和正文保持一致 | 一次工具读取，回答 792，再次续接无请求 |

两项任务各用 345/18 和 134/4 个输入/输出 token，总计 958/44，恢复没有增加生成量。测试驱动在进程交接间通过隔离运维口等待任务完成。强退模拟应用丢失结果，无法证明链路上未发送正文。[现场核对](thor.json)确认服务退出、端口回收、策略和临时凭据移除、资源组与锁释放，登记主备包及 13 份受保护状态不变。未开展 R07 维护、长稳或综合发行。

## Chat 多次中断

[原反例](before.json)首发只收到角色，重查已收到工具 ID 后又中断。再次查询更换调用 ID 仍会读取发布记录。[修复后](after.json)在认领前拒绝。新读取器在操作锁内按已组装字段比较前缀，仅在新事件完整保留原约束且提供更多信息时原子替换 `received`。较短或冲突的重放不能覆盖先前记录。原有 v2 文件格式保持，v1 无法补回未记录的事件。保存上限为 1 MiB，替换期间需为新旧两份留出空间。

[22 个本机进程](chat.json)复用[已录制的实机回包](../serve-chat-creation-receipt-20261217/observation.json.gz)。10 次强退，6 次更换 ID 或参数全部在读取前拒绝，三次正确续接各读一次。另有 [27 项合同](unit.log)和[四版 SDK 离线预演](dry.log)。离线预演使用合成的进度与事件封装。

在本次提交的仓库根目录运行 `python3 -IB docs/evidence/serve-project-turn-recovery-20261217/verify.py`，核对证据并拒绝 12 个篡改反例。实机驱动需要该次私有构建与 SDK 目录。复核不占用 GPU。
