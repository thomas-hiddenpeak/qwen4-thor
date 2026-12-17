# 已存 Chat 的回答、输入与写入目标一致性

删除后同名重建时，两次生成的消息游标可以逐个相同。
[相同秒数的对照](probe.cpp)在主线 `a077396b5` 和候选上都复现了无条件调用的风险。
客户端先读 A 的回答，再从第一页开始读到 B 的输入，随后按原 ID 修改或删除了 B。
此前的[删除重试保护](../serve-chat-delete-retry-20261217/README.md)
能识别 SDK 的自动重试。首次送达的延迟请求没有这个标记。

## 使用条件

- 查询实际入口的 `/v1/capabilities`，确认 `stored_chat.history` 列出了目标操作。
  对有历史标识的已存记录，详情 GET 与消息页 GET 返回同一个
  `X-Q4T-Chat-History`。元数据更新保留标识，同名新记录使用新的随机值。
- 获取标识后，在详情 GET、消息页 GET、元数据 POST、回执查回和 DELETE
  的查询串中带上 `q4t_history_id`，值为 32 位小写十六进制。
  标识绑定记录，不能用来鉴权，也不检测同一条记录内的并发元数据编辑。
  第一次读取详情前若没有可信标识，只能确定从该次读取起的一致性。
- 格式错误返回 400。其他租户或已删除的记录返回 404。标识不匹配或旧记录
  没有标识时，条件操作返回 `409 stored_chat_history_changed` 和
  `X-Should-Retry: false`。丢弃已读部分，重新确认目标，不要去掉条件重发。
  已标记为 SDK 自动重试的删除仍返回 `409 stored_write_outcome_unknown`。
  普通请求继续按当前 ID 执行。外部代理必须完整转发查询串和上述响应头。
- [独立包](readback.json)的 Python `stored_turn` 和 Node `storedTurn`
  共用一次读取时限，按详情标识核对第一页、后续页和缩页重试。
  已知标识时传入 `expected_history_id` 或 `expectedHistoryId`。
  [Python SDK 助手](../../../tools/serve_chat_storage/python_client.py)
  单独随源码提供。单独设置 `require_history_id` 只约束本轮分页。
  [示例和边界](../../AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)

## 针对性验证

| 范围 | 本次结果 |
|---|---|
| [原生对照和单测](unit.json.gz) | 23 项通过。旧版拒绝未知查询。候选阻止跨记录读取、更新、回执查回和删除，覆盖单笔与事务内删除及回滚 |
| [协议与客户端](clients.json.gz) | 436 项定向测试通过，另有 41 项清单变异检查和生成文件校验 |
| [Thor 原生 TLS](business.py) | 1 次启动，21 条请求，14 次成功、5 次 409 和 2 次 404。两次生成分别得到 42 和 43，旧标识不能改写新记录。另一租户删除失败后，新记录读回不变，按新标识正常删除 |
| [SDK 离线回放](cases.py) | Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步接口，Node 6.34.0、7.47.0 及 Python 标准库共 11 条路径。每条 12 例，合计 209 次模拟 GET。33 例成功，66 例拒绝无效标识或响应，33 例保留 409，未续读 |
| [设备清理](observation.json.gz) | 严格租约约 41 秒，38 次 NVML 查询正常。进程、密钥、策略、端口和租约已清理，13 个受保护文件不变。轮询无法排除采样间隔内的短时干扰 |

核对了 [1,157 项引擎输入](sources.json.gz)，其中 5 项变化，重建 19 个关联对象。
[入口](ingress.json.gz)的 91 项输入未变，复用上次已核验二进制。
[真实请求](requests.json.gz)和[响应及请求体](wire.json.gz)未收录凭据。
SDK 回放使用这些响应及此前的[分页压力拒绝](../serve-dense-chat-page-20261217/README.md)。
在此提交的仓库根目录运行
`python3 -IB docs/evidence/serve-chat-history-guard-20261217/verify.py`
即可离线复核，不会启动模型。

## 交付

[源码 L2 记录](change-validation.json)与[独立包摘要](readback.json)分别保留。
独立包可从本次提交运行 `python3 -IB tools/ci/client_handoff.py --build` 生成。
已登记 rev794 主备包保持停止和原有内容。继续使用唯一完成 ID。
下次综合发行统一核对两包、代理透传、旧记录及回退。回退前先停用 ID 复用，
排空在途写入并核实未决结果。本次未执行完整性能矩阵或长稳。
