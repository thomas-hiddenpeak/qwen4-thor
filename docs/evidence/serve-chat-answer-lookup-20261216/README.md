# 断线后只读取已存的 Chat 回答

2026-12-16。新独立包支持 Python 标准库客户端和 Node 客户端。输入历史仍用
stored_messages 或 storedMessages。读取回答使用下面的新方法，原请求是
本地校验依据，网络只发送一次 GET。不会调用工具、重试创建或续传 SSE。

~~~python
answer = api.stored_completion(completion_id, original_request)
~~~

~~~js
const answer = await api.storedCompletion(completionId, originalRequest)
~~~

- 使用开启 store 的原请求和同一租户。保存请求 ID 及完整输出约束，不必为
  读取保留取消凭据。原请求中若仍带该凭据，GET 不发送它。ID 必须属于
  本次请求。对 ID 冲突应先排查归属，不能把旧结果当作新回答。
- 对最初使用 SSE 的请求，GET 也只接受完整 JSON。客户端在交回应用前
  检查 ID、模型、选项数量、工具选择、结构化输出、用量和其他原输出约束。
  已存元数据可能发生过修改。保留未确认的工具执行记录，应用自行核对
  是否已派发。出现 404、断线或合同错误时停止本次恢复，不创建第二次请求。
  [首次创建与错误处理](../serve-chat-save-retry-20261216/README.md)仍然适用。
- [归档](readback.json)只改动两个 Chat 读取器，摘要为
  `17d570fc8f1aad44b3f2867629e641b1a15299329fa3ab9925e06a68668eeed8`。
  上一版 `ad4b6a90f0cc` 保留。设备仍安装 rev792。新旧客户端均可继续使用
  各自已验功能。旧版不具备本次的回答读取方法。
- Python 代码也参加持久任务来源校验。#733 至 #739 的相同 18 文件运行时
  已登记为一个来源。继续原任务时保留旧版与备份，按[显式迁移流程](../../../tools/project_tasks/README.md)
  规划并核验后应用。客户端归档本身不迁移账本。回退时保留升级前副本。

## 验证

[主机记录](thor.json)与[测试日志](tests.json.gz)保留 283 项客户端测试和
44 项任务及迁移测试。输入语义检查首次提示两个客户端摘要过期，仅更新
对应摘要后通过。独立包解出 8 文件，用[实机历史回包](../serve-chat-save-memory-20261216/observation.json.gz)
完成 84 次离线读取。Python 及 Node 6.34.0、7.47.0 各保留两次 42，
四次 404 维持结果未知，拒绝另 22 个反例。首次 Node 回放因截断 JSON
触发 SDK 的 SyntaxError，补充校验该异常只作用于截断输入和对应原始报文。

[迁移复核](upgrade.py)只写临时 SQLite 目录。四种旧任务状态均保留，
没有重复读取项目资料。一次对已知工具结果的显式续答使用模拟模型。
未启动真实模型，未改动实际账本。可在本次提交的项目根目录核对。

~~~sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB docs/evidence/serve-chat-answer-lookup-20261216/verify.py
~~~
