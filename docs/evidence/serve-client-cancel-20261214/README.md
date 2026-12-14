# Chat 客户端显式取消

在本机离线回放一次原生[受理](../serve-admission-20261103/execution/business/production-mtp/inflight-holder-cancel.json)及一次[凭据不匹配](../serve-pressure-20261103/execution/business/pressure/unknown-cancel.json)的实际响应。另构造带媒体类型参数的合法回执和 13 组错误响应。没有取消活动业务，也没有执行模型。

| 读取器 | 两组合法受理 | 未知凭据 | 13 组异常中误收 |
|---|---|---|---:|
| 原主线和 rev782 主、备包 Python | 均接受 | HTTP 404 | 各 10 |
| 新 Python | 均接受 | HTTP 404 | 0 |
| 新 Node，OpenAI SDK 6.34.0、7.47.0 | 均接受 | HTTP 404 | 0 |

旧 Python 仅检查 202、大小和可解析性。它会接受错误正文、空对象、布尔假、数字、字符串、错误关联字段、空错误字段、数组、旧夹具及错误媒体类型。两个旧 Node 客户端均未提供这个方法。新客户端投递两项原始凭据，每例只投递一次，使用既有鉴权和网络边界。追踪头可以和待取消的请求 ID 不同。服务端回包中没有目标 ID，不能靠回包本身独立识别另一个格式完全相同的受理结果。

## 使用与复核

Python 使用 `client.cancel(request)`，Node 使用 `await client.cancel(request)`。传入原请求或只含原始 `request_id` 和 `cancel_token` 的对象。向原服务进程提交，使用发起请求时的客户端身份。成功只说明受理，实际终态由原调用或独立观测确认。404 和超时均不能作为重发依据。Node 的本地 AbortSignal 仅控制当前网络调用。

[Python 判定](candidate.json) · [Node 6](node-6.34.0.json) · [Node 7](node-7.47.0.json) · [实机包身份](thor.json) · [任务升级](upgrade.json)

L1 使用两份现有 OpenAPI、实际原件及变异回放。L2 只涉及 Python 源码身份改变对项目任务的影响。四种持久状态升级后保持原状态，已保存的工具结果没有重读，结果未定的调用没有重发。原运行时文件已[封存](source-history.tar.gz)，新版本仍需显式升级。rev782 的服务端和两份预构建客户端保持不变。

在对应提交的仓库根目录运行下列离线复核。Node 示例的环境变量指向已安装的指定版本 SDK 目录及两份已登记包。将版本与目录一起切换可复查 6.34.0。

```bash
r=docs/evidence/serve-client-cancel-20261214
python3 -IB "$r/verify.py"
python3 -IB "$r/replay.py" tools/examples --cases |
  node "$r/replay.mjs" "$Q4T_NODE_SDK_DIR" 7.47.0 \
    "$PRIMARY/engine/clients/tools/examples/js/chat_client.mjs" \
    "$FALLBACK/engine/clients/tools/examples/js/chat_client.mjs"
```
