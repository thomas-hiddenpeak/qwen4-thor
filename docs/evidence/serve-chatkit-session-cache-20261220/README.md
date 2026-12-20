# ChatKit 会话响应禁止缓存

[#1063](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1063) 来自
[#1062 独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1062#pullrequestreview-6431004766)。
直连 `serve` 的通用回包没有给缓存指令，客户端若缓存了 `active` 就可能漏掉后续的撤销。
新版从合法请求行识别会话创建、取消与状态查询，为对应的普通成功及错误响应发出一次
`Cache-Control: no-store`。入口尚未识别目标的连接失败不在此保证内。

## 通过条件和观察

* [原生程序](native.json.gz)相对 [#1062 候选](../serve-chatkit-session-status-20261220/native.json.gz)
  的 [1,157 个来源](sources.json.gz)变化 5 个，重编 200 个对象和[原生入口](ingress.json.gz)的 22 个对象。
  用同一候选服务库[链接测试](units-link.json)。[7 项原生检查](units.txt)通过，
  包括头部校验之前的路径识别、重复 Host、前缀、查询、无关路径、应用与传输层同时要求禁存、
  正常和错误回包、405 方法提示及失败重试提示。两份公开 OpenAPI 的成功响应声明已经核对，
  路由清单通过 41 项变异检查。
* [同一设备租约](lease.json)下，一次启动、两个临时客户、隔离对象目录。[实机记录](thor.json)
  含 12 个直连请求和 4 个原生 TLS 请求。直连复用一次 TCP 连接，创建、两次查得 `active`、
  取消和查得 `cancelled` 都只收到一个禁存头。期间的模型列表不带此头，授权 ID 和到期时间未变。
  TLS 转发同时验证同租户读回、异租户不可见和防止重复响应头。
* 缺选择器、非法查询、其他客户、错误方法和重复创建保护依次返回 400、400、404、405、409。
  405 保留 `Allow: POST`，409 保留 `X-Should-Retry: false`。
  私有客户端头格式错误返回 400。该请求在头部校验时停止，没有触发身份校验。
  [上轮错误凭据](../serve-chatkit-session-status-20261220/thor.json)的 401 属于 TLS 入口证据。
* [41 次 NVML 采样](monitor.json.gz)未见竞争，无法排除短于采样间隔的干扰。
  模型正常退出，CUDA 分配记账归零，端口释放，13 个受保护文件未变。租约中部署路径已替换为占位符。
  回执只保留会话标识、时间、状态和凭据格式检查结果。
  此次不测性能、推理质量或外部代理实际缓存行为。

## 使用和复核

[接入说明](../../APPLICATION_SERVICE.md#chatkit-取消后查状态)列出回退处置。
rev794 双包没有查询入口。退回 `b341dd4e2` 后直连仍要在应用和代理中禁用会话缓存。
本次仅交付源码，随 #1061 合批核对发行与回退。SDK 读端未变，复用[六版回放](../serve-chatkit-session-status-20261220/README.md)。
可选前置没有改变，实机部分只覆盖直连与原生 TLS。

从本提交的完整仓库根目录运行离线核对，无需服务、模型或网络。

```bash
python3 -IB docs/evidence/serve-chatkit-session-cache-20261220/verify.py
```

[实机准备](prepare.py)核对原[隔离驱动](../serve-chatkit-session-status-20261220/device.py)的摘要，
仅更换阶段目录和[业务入口](business.py)所需的私有后端参数。临时密钥在驱动进程内传递。
设备复测需要同阶段构建和独占租约，历史回执复核无需重新启动模型。
