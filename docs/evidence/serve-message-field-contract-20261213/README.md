# Assistants 创建消息时的显式 null 与字段错误

将相同的六种消息分别交给创建线程的 `messages[0]` 和已有线程的 `POST /messages`。在 Thor 上通过原生对象库直接调用两个处理入口，共 12 例。公开 OpenAPI 快照对对应输入的判定与原生结果逐项一致。 [原件](messages.jsonl) · [测试、源码与快照摘要](source.json)

| 请求 | 两个入口的结果 |
|---|---|
| 单独将 `metadata` 或 `attachments` 设为 null，以及同时设为 null | 创建的消息保留显式 null，省略的另一字段使用空对象或空数组。重新打开对象库，再按 ID 读取，得到相同消息。 |
| 中文元数据及空附件数组 | 原值完整保存。 |
| 数值元数据或对象形态的附件 | 返回 400。单独创建消息的错误定位为字段名；嵌套创建定位为 `messages[0].metadata` 或 `messages[0].attachments`。追加失败后线程内的消息数仍为零。 |

三项定向原生合同通过，覆盖新增用例以及已有持久化、所有权和夹具输出路径。此项只增加回归用例，模型启动及设备登记均为零。它在双包发行等待期间独立完成。 [原生测试输出](focused.txt)

在仓库根目录执行 `python3 -IB docs/evidence/serve-message-field-contract-20261213/verify.py` 可复核原件。提供 `--schema /path/to/openapi.json` 可用固定摘要的官方快照重复输入合同对照。
