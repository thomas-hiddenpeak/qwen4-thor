# 请求级取消合同与实现

本阶段从上游调研提出的请求生命周期机制出发，不复制分布式框架。
2026-09-27完成本轮有界验收并部署432fc489。模型目录/reference只读。

## 2026-12-14 客户端

Python 的 `client.cancel(request)` 和 Node 的 `await client.cancel(request)` 使用原凭据。两端只接受 HTTP 202、application/json 和 `{"cancel_requested":true}`。请求追踪头用于本次控制请求的关联，不能当作待取消目标的 ID。不要将回执当作清理完成，也不要在响应不确定时自动重发。[回执测试](evidence/serve-client-cancel-20261214/README.md)

[Thor 实机复核](evidence/serve-mps-client-lifetime-20261214/README.md)使用 rev782 主程序与源码客户端。Python 与 Node 各自对已出字的原流发出控制，错误令牌返回 404，原令牌返回 202。原流各收到一次 `explicit_cancel` 与一个末尾 `[DONE]`，后续请求正常完成。

## 合同

- 请求在等待GPU槽位之前注册，取消状态跟随请求，不依赖它所在队列。
- 活动状态只能变成取消或完成；Cancel与Finish竞争只有一方获胜。
  重复取消不会重置状态、原因或重复释放资源。
- 自动ID在单进程内唯一，保留前缀 `chatcmpl-auto-` 和 `cmpl-auto-`，显式可取消请求
  提供request_id（1–128个字母/数字/下划线/连字符）及cancel_token
  （64个小写十六进制字符）。调用方应每次用安全随机数产生新token，
  即使重用request_id也不能重用token。ID重复且仍活动时409。
- POST /v1/requests/cancel，JSON为request_id和cancel_token。
  202只确认取消已接受，不保证GPU/资源已回收。未知请求、错误凭据、
  已经完成均404。输入格式错误400；接口不能取消没有凭据的自动ID。
  token是取消能力凭据，不能记录/泄露真实业务token；本地测试token
  仅绑定合成请求。该机制不替代服务入口认证、TLS或租户授权。
- 可选request_timeout_ms为1–86400000整数，从HandleChat接收请求起
  使用单调时钟计算；包括槽位排队，未包含此前接收HTTP请求体时间。
  省略则不设置该期限。截止在安全观察点生效，不强制抢占GPU/CPU算子。
- 完整请求体读取后，EOF/RDHUP代表HTTP请求生命周期结束。
  明确不再支持TCP写半关闭后等待生成结果；FIN和RST都触发取消。
  这是对此前RST补丁兼容合同的有意修改，不称为识别了TCP半关闭意图。
- 取消发生在SSE头之前返回409；流式响应开始后发送error事件并结束，
  不将部分结果包装为正常stop/length。期限取消沿用409/error合同，
  具体原因记录在服务日志。正常完成抢先成功时，后来的取消返回404。

最小调用示例（凭据通过安全随机源生成，不把真实凭据写进日志）：

```python
import secrets
request_id = "application-attempt-001"
cancel_token = secrets.token_hex(32)
# 与原有 model/messages/stream 等字段一起提交生成请求。
request_fields = {"request_id": request_id, "cancel_token": cancel_token,
                  "request_timeout_ms": 60000}
# 需要取消时 POST /v1/requests/cancel；必须路由至原请求所在进程。
cancel_body = {"request_id": request_id, "cancel_token": cancel_token}
```

## 所有权与执行边界

RequestRegistry只持有活动请求；请求线程的RAII登记对象负责移除。
取消接口检查ID+token，旧对象的延迟清理不能删除同ID的新对象。
不保留无限增长的完成历史；202不是release完成回执，404也不提供
历史状态查询。客户端可从原请求的结束获知此次处理已结束。

等待槽位每100ms检查EOF/截止时间，显式取消可唤醒等待。排队取消
不获取GPU槽位。预填充队列在收集请求时过滤取消；分块前和块完成后
检查同一状态。decode在循环边界检查，已经提交的step完成后才退出。
网络写失败也设置同一取消状态。计数只记一次aborted，不能再记成功。
GPU错误仍优先沿原不健康处理路径，不因取消伪装为设备恢复。

请求线程等待调度器交接结束后才移除调度记录、释放槽位；取消端点
不从其他线程直接释放GPU资源。完成与取消用原子状态仲裁后才发布
最终正常响应；这不保证最后一次网络写必定送达客户端。

关闭服务时先取消登记请求、shutdown全部仍受拥有权保护的连接，
唤醒阻塞读写；停止调度器，再等待活动请求线程数归零。删除此前
15秒后仍可能返回并释放模型的行为。不提供GPU硬挂时的进程内强杀
保证，外部监督进程的最终终止策略属于独立运维边界。

## 验收范围

直接测试覆盖取消/完成2000次竞争、重复取消、错误凭据、ID重用时
旧对象清理、截止和全局关闭；单独验证真实loopback TCP的EOF语义。
HTTP覆盖满槽排队取消（显式/FIN/RST/截止）、重复ID、错误凭据、
双请求之一prefill取消而另一请求完成、活动prefill FIN/RST、流式/非流式decode
显式/截止取消、凭据代际隔离、短请求恢复及部分HTTP头阻塞时关闭。

最终候选432fc489的取消矩阵、copy/sync回读故障注入、fatal accept
注入以及固定11题HTTP质量已通过；五档各3次性能采集通过。
accept故障的服务退出1是预期错误退出，其他服务正常退出0。
批量prefill失败也经过统一同步边界；监听致命错误进入同一关闭
清理流程，已提交GPU工作和请求线程结束后才能释放模型。
MTP、视觉、
真实反向代理/TLS链路、控制接口满连接负载可用性、GPU真实故障、
多进程请求路由、租户配额不在本轮覆盖；不能宣称工业级发布已完成。

最终候选及源码：`.q4t-work/request-control-accepted-candidate-20260927/`。
直接测试：`.q4t-work/request-control-unit-v2-20260927/`、
`.q4t-work/request-eof-unit-20260927/`。
HTTP终态证据：`.q4t-work/e2e/request-cancellation-v5-20260927/`，以及
同目录的request-control-readback、request-control-accept-failure、
request-control-quality、request-control-performance（均后缀-20260927）。
此前四轮取消矩阵保留为中间版本证据，不冒充最终源码的验收。

## 后续生产门禁

本轮交付限定为请求取消与安全回收。下一阶段应先验证真实代理链路
的断连传播、连接上限时取消接口可用性与过载策略，再做长时间混合
负载和部署恢复演练。控制接口目前共享连接上限，没有预留控制通道；
认证/TLS、租户配额和多进程路由仍需独立设计与验收。

## 终态交付与性能

已部署build/q4t SHA256：`432fc48980b52b829d7fb9119b44b3f167ba57f5dd1d51bd47f9fc14bf85ccac`。
零警告构建，直接测试与全部驱动退出0；故障注入期望的服务退出
另行记录。固定11题全文同参考，五档15条均实际输出256且全文一致。
26条evalscope SQLite记录与取消SSE终态已复核，artifact-binding.json
在全部写入进程退出后生成；证据内plan保留当时候选身份，终态结论
以本节和summary为准。旧2319二进制与204文件证据仍完整保留。

| 输入token | TTFT均值秒（范围） | decode tok/s（范围） | decode相对2319 |
|---:|---:|---:|---:|
| 1024 | 0.794（0.761–0.858） | 18.644（18.586–18.676） | +0.145% |
| 4096 | 2.632（2.627–2.640） | 17.926（17.856–17.963） | +0.240% |
| 8192 | 5.169（5.164–5.175） | 18.186（18.132–18.221） | +0.130% |
| 45056 | 30.438（30.398–30.466） | 17.864（17.854–17.881） | +0.009% |
| 204800 | 159.287（158.923–159.490） | 17.138（17.097–17.160） | -0.004% |

MTP关闭、单流、每档三次；decode采用等输出长度的聚合速度
（单次速度的调和平均），TTFT含接入/分词，不是纯prefill。
五档两项指标范围均与2319历史范围重叠，未检测到超出已测波动
的回退；非同时段配对，不能证明严格零回退或微小提速。
正式测量参考更新为本构建，旧参考独立归档，不靠更换参考消除差异。
