# 只向原目标执行一次查回或取消

2026-12-18 在 Thor 上用六版 OpenAI SDK 对照[原版](base.txt)与修订版。关闭 SDK 重试后，HTTP 客户端仍能跟随重定向。比如原目标是某个后台回答的取消入口，收到 307 后，旧版会对另一个 ID 再发一次 POST。事后检查返回 ID 已经来不及阻止第二次提交。

## 使用与回退

* [八文件独立包](readback.json)的 SHA-256 为 `5cd82af47d1f22766dd1014d99500af126eb58430fdb1ad46db52346aeb50841`。它包含 Python 同步、异步及 Node 的 Responses 查回、按 ID 读取、后台取消和会话、已存 Chat 元数据写入查回。按[交接步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对摘要。上版 `b428eaac668c` 可回退，回退后应在传输层禁止重定向。
* Evals 的定义创建、更新和运行创建查回请从同一提交选用 [Python](../../../tools/serve_responses/eval_client.py) 或 [Node](../../../tools/serve_responses/eval_client.mjs) 的仓库助手。它们独立于上述包。
* 直接配置最终服务地址，可含网关路径前缀。省略基础地址中的查询和片段、SDK 默认查询与 Python 传输层的默认参数。Node 可以保留连接用的 dispatcher。请移除 `fetchOptions` 中的 `method`、`body`、`headers`、`signal`，即便值为 undefined 也可能覆盖 SDK 设置。需要中断时用助手的 signal 参数。
* 跳转会让本次查回或取消报错。先核实最终地址、租户和资源状态。首次取消的结果可能未知，按原 ID 读取，勿自动重发取消。SDK 可能把跳转表示为响应状态异常或连接异常。

## 可核对的结果

Python 在 SDK 的独立副本上关闭自动重试。Responses 的生成接口不暴露重定向开关，因此在副本的 request 入口设置单次操作的 follow_redirects。Evals 使用低层 post 的请求选项。Node 使用 Fetch 的 redirect error 策略。共享客户端和连接池设置保留。

[原始结果和测试日志](results.json.gz)包含四版 Python 的同步与异步入口、两版 Node，共 10 个入口。HTTPX 和 HTTPX2 由内存传输接收请求，Node 原生 Fetch 使用内存 dispatcher。两端都由真实库处理跳转。除首次命中外，模拟目标故意返回原资源的成功内容，防止仅凭最终回包判断未重发。没有连接网络或执行真实取消。

| 新旧对照 | Chat、会话和 Responses | Evals | 结果 |
|---|---:|---:|---|
| 正常 | 90 | 30 | 各发送一次，方法、目标和回包核对通过 |
| 301、302、303、307、308 | 450 | 150 | 旧版全部跟随，其中 200 例再次 POST。新版全部仅访问原目标并报告异常 |
| Node 默认覆盖 | 48 | 24 | 旧版会发出请求。新版均在发送前拒绝 |

合计 792 组。另有 481 项受影响回归通过。TypeScript 5.9.3 对最终声明的严格检查通过。两版 SDK 驱动使用[相同的请求与回包来源](cases.py)，Evals 用模拟查回请求和已记录的三个原生成功响应。独立包在回放后补入对应的 TypeScript 声明，两个执行文件与回放版本逐字节相同。L1 只覆盖这些助手及已验 SDK 版本。自定义传输必须遵守相应选项，代理内部重发、其他直接 SDK 请求和服务端执行没有在这里验证。设备 rev794 的登记及主备包未改动。

从本提交根目录复核。前两条仅需 Python 标准库。重新回放需要相应 SDK 路径配置、解包后的独立客户端根目录或包含 Evals 助手的仓库根目录、一个空结果目录。配置中 node 是执行文件，sdks 按版本映射到 Python 解释器或 Node 包根目录。

```bash
python3 -IB docs/evidence/serve-sdk-replay-redirects-20261218/verify.py
python3 -IB tools/ci/client_handoff.py --build
python3 -IB docs/evidence/serve-sdk-replay-redirects-20261218/replay.py "$SDK_PLAN" "$CLIENT_ROOT" "$OUT/chat"
python3 -IB docs/evidence/serve-sdk-replay-redirects-20261218/replay.py "$SDK_PLAN" . "$OUT/evals" evals
```
