# Responses 的网页检索、解释器和 Shell 输出

八文件独立包更新 Python 与 Node 的 Responses 读取器。可直接替换独立客户端，保留[上一版](../serve-file-search-receipts-20261216/README.md)用于回退。服务端、设备登记 rev792 和任务账本均未改变。前版仍可能接受下表中的不一致结果。

在本次已审提交上核对[包和逐文件摘要](readback.json)。归档的 SHA-256 为 `5b014f4c930e726e876291b87055827db9ad0d0ca2a49eef0b3d8b9adbe67209`。

~~~bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB docs/evidence/serve-hosted-output-readers-20261216/verify.py
~~~

## 使用

给[读取器](../../../tools/serve_responses/README.md)传入可信原请求。存储读取时，Python 的 `retrieval_include` 和 Node 的 `retrievalInclude` 要与本次 GET 的 `include` 一致，没选任何字段时传空列表。断线后使用相同的读取选择与响应 ID。发生 `ResponseStreamProtocolError` 时停止派发，保留最近确认的游标与业务账本，避免自动重发可能已经执行的操作。

| 功能 | 客户端检查 | 仍需业务判断 |
|---|---|---|
| 网页 | `web_search_call.action.sources` 与 `web_search_call.results` 可独立选择。比较查询、打开页面或页内查找动作、可见来源、图片和说明。检查声明中的来源域名、数量、图片及说明设置 | 引用按 Unicode 码点核对正文标记。已知全部来源时还比对 URL。来源被隐藏、早期轮次可提供引用或页面可能跳转时，无法据此证明归属。客户端不访问 URL |
| Python | 按 `code_interpreter_call.outputs` 核对原生日志可见性、字节上限、完成事件和最终内容。成功与执行异常均检查 | 直接调用指定了容器时检查其 ID。自动分配和恢复的程序子项依赖服务端所有权检查。日志一致不保证计算结果正确 |
| Shell | 按工具和命令序号对照标准输出、标准错误、命令结束、工具结束及最终结果。核对超时、退出码、输出字符上限、命令数及指定的直接调用容器 | 已有程序回执可能仅含完成记录。续读能核对实际收到的部分。非零退出和有明确时限的超时属于有效执行结果，应用仍需处理失败 |

## L1 结果

新旧包分别从归档解包，使用 [Python](../serve-file-search-receipts-20261216/worker.py) 2.8.1、2.33.0、3.42.1、3.55.1 和 [Node](../serve-file-search-receipts-20261216/worker.mjs) 6.34.0、7.47.0 六版 OpenAI SDK，通过本地模拟传输读取原生记录与单项变体。未重新执行代码、命令、检索、模型推理或线上请求。

| 来源 | 每版场景 | 六版正常读取 | 前版放行、本版拒绝 |
|---|---:|---:|---:|
| [网页检索](cases.py)，主备图片、独立来源选择、历史引用、SSE 与补查 | 61 | 126 | 240 |
| [执行输出](execution_cases.py)，主备解释器、真实异常、Shell 多段输出和退出状态 | 70 | 174 | 246 |

每包模拟 72 次 POST。前版 834 次 GET，新版 822 次 GET。命令序号或工具 ID 冲突时六版各有两组在补查前停止。所有冲突流保留游标 1，未提交终态。Shell 与解释器异常的 GET 使用历史工具设置和本地占位输入。另从本包复核[文件检索](../serve-file-search-receipts-20261216/README.md)的 300 次读取，六版判定、序号和请求顺序与前版一致，未计入上表。

Python 185 项和 Node 176 项定向测试通过。[记录](observations.json.gz)保留首轮 Python 流式摘要序列化失败、历史响应 ID 缺失的测试夹具错误和修复后的完整输出。核验程序依次检查输入摘要、归档文件、SDK 观察与当前 Python 代码重放。以上结论限于 q4t 原生回包和列出的组合。未变更服务端接口覆盖数，也未执行设备发行。
