# Assistants 项目资料检索的工具事件和文件引用

同一次检索在 Responses 中有来源，但原 Assistants 消息把替换正文记为空、起止位置都记为 227。客户端流中还缺少文件检索的工具增量和引用增量。用修复前的 Thor 原生库复现了两项失败，并核对了 rev770 主、回退包对应的五份源码。 [原生合同前后对照](contracts.txt) · [设备及源码身份](host.json)

本次复用了先前 Thor 检索项目 EVALUATION.md 的原始工具调用、模型答案和全部 81 个 Responses 事件。在独立的 Thor 对象库中保存原件，关闭并重开对象库，走 Assistants 的消息读取入口和原生 HTTP 流写入器。模型新增启动 0 次。两版的原始消息和 HTTP 流可离线复核。 [原检索](../serve-file-search-business-20261112/hidden.sdk.json) · [本次原始输出](wire.json.gz)

| 检查 | 核对结果 |
|---|---|
| 获取消息、流式引用 | 文件 ID、正文及替换范围一致。按 Unicode 字符切片 `[183, 227)` 得到完整的 44 字符引用。原生流发出一个引用增量，随后发出同一消息的终态。 |
| 观察工具 | SDK 从工具增量取得实际搜索 ID。该工具步骤只有一个完成事件。搜索尚在进行时，增量只含 ID、类型、序号及空的 `file_search` 对象。 |
| 已保存的旧消息 | 已物化的中文／emoji 历史中，两处相同文件标记分别恢复到正确位置。错误文件 ID 和未落在标记结尾的历史点位保持原值。按 ID 和列表读取相同，其他租户返回 404。 |
| 六版客户端 | 四版 Python、两版 Node 分别消费 82 个 Assistants 业务事件，并用 SDK 普通 GET 对照流式终态。Node 6.34 的累积对象还带有增量的 `index=0`；原生终态与普通 GET 字段一致。 [逐版本结果](clients.json) |

四版 Python 的原生 `on_tool_call_done` 对同一搜索 ID 回调三次，分别发生在工具步骤、消息步骤和 Run 终态。对业务只需结算一次的调用，已验证 `on_run_step_done` 中筛选 `step.status == "completed"` 且 `step.step_details.type == "tool_calls"` 能取到唯一完成的工具调用。两个 Node 版本的 `toolCallCreated` 与 `toolCallDone` 各发生一次。 [Python 客户端](read_sdk.py) · [Node 客户端](read_sdk.mjs)

在仓库根目录运行 `python3 -IB docs/evidence/serve-assistant-search-citations-20261213/verify.py` 可比对原始工具、正文、流、六版结果。Thor 原生回归的两个入口为 `assistant_thread_recovers_only_exact_file_search_citation_ranges` 和 `assistant_run_projects_recorded_search_citation_in_message_and_stream`，同组另有五项相邻合同。带有 `Q4T_TEST_OUTPUT_DIR` 的定向运行会写出供两个 SDK 读取脚本消费的原生消息和 SSE。

此项以源码交付，纳入下次适用的综合发行。当前设备登记仍为 rev770。
