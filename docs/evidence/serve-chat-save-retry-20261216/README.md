# Chat 初次保存失败时的自动重试

2026-12-16。基于[主线 #738](base.txt)。按本仓库原生服务代码的检查要求
提交 L2 Thor 主机证据。行为变更限于 HTTP 错误回复。模型、状态事务和
调度逻辑沿用原验证，本次模型启动为零。设备登记仍为 rev792。

## 收到了错误回复时

创建 Chat 时的存储检查、重复 ID、低余量和最终写入失败，可能在推理前或
推理后发生。对 408、409、429 及 5xx，服务在能写响应头时给出
`X-Should-Retry: false`。这样，即使存储失败发生在推理结束后，理解此头的
客户端也会把错误交回应用。已开始的 SSE 仍以流内错误和单个结束标记终止。
这项改动不覆盖其他类型的推理错误。保留普通临时错误原有的重试提示。
原生入口透传的前提是该头没有被中间代理剥离。

504 的状态行修正为 `504 Gateway Timeout`。错误类型仍为 server_error。
调用方未提供业务码时使用 gateway_timeout。已提供的 object_commit_unknown
等业务码优先，仍须查询原结果判断是否提交。

## 在收到响应头前断线时

1. 发送前为本次创建持久保存租户和全新请求 ID。准备独立的随机 32 字节
   取消凭据，使用小写 64 位十六进制，避免把凭据写入日志。ID 不能复用。
2. 关闭创建请求的自动重试。下面的 Python 与 Node JavaScript 片段使用同一
   业务接口，调用时选择对应的客户端。stream 可为真或假。

```python
result = client.with_options(max_retries=0).chat.completions.create(
    model=model, messages=messages, stream=stream, store=True,
    extra_body={"request_id": request_id, "cancel_token": cancel_token},
)
```

```js
const result = await client.chat.completions.create({
  model, messages, stream, store: true, request_id, cancel_token,
}, {maxRetries: 0})
```

3. 创建或读流途中断线，使用原租户的 `chat.completions.retrieve(request_id)`
   单独读取。核对模型、ID 和实际返回内容。查询只提供已存结果，不能续传
   已断开的增量流。ID 用于关联，服务没有承诺创建请求恰好执行一次。
4. 返回 404 时保留结果未知。可能尚未提交、已过期或作用域不同。不要根据
   404 再次创建。若首次就提示 ID 冲突，还须排查旧请求归属。

## 可复核的证据

从该提交的根目录运行
`python3 -IB docs/evidence/serve-chat-save-retry-20261216/verify.py`。

- [主机检查](host.json.gz)与[超时补验](timeout.json.gz)覆盖 10 项原生用例及
  其中 4 项补验。编译了实际生成入口，测试程序直接链接更新后的存储发送函数
  和 HTTP 模块。旧状态行及修正结果都保留。没有构建发行包。
- [离线回放](clients.json.gz)使用 Unix 套接字抓取原生报文，以官方 Python
  2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 的本地传输回放。
  允许一次自动重试。60 组配对中，503、409、429 的 36 组从两次 POST 降为
  一次，400 与提交状态未知的 504 共 24 组保持一次。504 补验另外 12 次。
- [Python](lost.py)与[Node](lost.mjs)断线模拟复用
  [原实机数据](../serve-chat-save-memory-20261216/observation.json.gz)。
  开启一次重试的 12 个对照各发两次 POST。关闭重试的 24 个用例各发一次
  POST 和一次 GET，12 个找回原答案，12 个保持未知。示例的固定取消凭据
  仅供离线模拟。未额外发送在线请求。
- 结果核验另注入 12 个多发或伪造成功反例。SDK 统计为发送次数，
  无法据此推断断线前服务器实际执行了几次。
