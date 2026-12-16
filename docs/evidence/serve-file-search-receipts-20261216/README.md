# Responses 的文件检索、引用和断线续读

Python 和 Node 读取器现在会核对检索的查询、结果可见性及每条命中的内容。八文件客户端只更新两个 Responses 读取器。Chat 和声明文件沿用[前版](../serve-http-framing-20261216/README.md)。设备仍登记 rev792。需要回退时可用前版独立包，旧版存在下述漏检。

## 使用

在已审提交上执行以下命令。核对[逐文件清单](readback.json)和包的 SHA-256 `3120c7abba4dcea03490f0f230be049a29fa07fb60b5e8b7d64c8e4d5bf2449f`。

~~~bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB docs/evidence/serve-file-search-receipts-20261216/verify.py
~~~

给[读取器](../../../tools/serve_responses/README.md)传入可信原请求。创建时通过 `include` 选择 `file_search_call.results`。读取已存响应时以该次 GET 的选择为准。下例的 `request` 是创建时保存的请求体，`rid` 是该次响应的 ID。

~~~python
selection = ["file_search_call.results"]
resource = sdk.responses.retrieve(rid, include=selection)
checked = read_response_resource(resource, request=request, response_id=rid,
                                 retrieval_include=selection)
~~~

Node 使用 `retrievalInclude`。若 GET 未选结果，显式传 `[]`。回放 SSE 和断线后同 ID 的补查要用同一选择。仅凭本次查询可见的字段进行检查。无可信原请求时无法证明请求授权和结果选择。

- 核对原生查询数量与字节上限、文件标识、文件名、正文、分数和属性。可见结果须同时满足同一条已知工具声明的条数与最低分要求。同一文件可有多个片段。比较完成事件与终态时保留顺序，按摘要比较片段正文。
- 引用要出现在成功检索之后。按 Unicode 码点检查 `index` 是否落在正文 `[file:…]` 末端。可见时还核对返回的文件 ID、文件名。隐藏时无法独立确认文件与命中一致。该检查不能证明检索相关性或外部文件真实性。
- 协议错误时停止派发，保留最后可用的游标。补查得到资源不会虚构流的终态序号。恢复时使用可信原请求、检查点与原调用账本。

## L1 验收

[输入生成器](cases.py)复用[原生 CPU 记录](../serve-responses-file-search-cpu-20261112/native-file-search-sdk/included.json)和[Thor 项目资料检索](../serve-file-search-business-20261112/included.wire)。[Python](worker.py) 2.8.1、2.33.0、3.42.1、3.55.1 与 [Node](worker.mjs) 6.34.0、7.47.0 六版 OpenAI SDK 分别从两个已核对的归档导入读取器，使用本地模拟传输。每包共 180 次 POST 和 162 次 GET，包含补查。没有新模型启动、网络请求或用户数据写入。

| 新旧包对照 | 每版 SDK | 六版合计 |
|---|---:|---:|
| 都保留的正确读取 | 12 | 72 |
| 前版通过、本版拒绝 | 37 | 222 |
| 都拒绝的工具选择冲突 | 1 | 6 |

18 种完成事件与最终结果不一致的情况分别覆盖完整流、从位置 1 续读和断流补查。六版均保留位置 1，未提交终态。[原始观察](observations.json.gz)含两个包的全部判定、游标、请求顺序及定向测试日志，保留修复前 Python 20 处、Node 3 处失败。最终 Python 176 项、Node 167 项通过。[核验程序](verify.py)复算 50 组输入并用当前 Python 代码重放，将结果与记录逐项比对。此处没有重跑历史模型业务或做设备发行。
