# 直接 Code Interpreter 中断与错误回包

直接执行 Python 时，工作区调用原先会把取消或读取失败写成解释器的 `logs`，再尝试保存已结束的工具项。旧版在取消后丢失原状态码；删除工作区后可以查到一项显示为 `failed` 的工具，即使 Python 从未运行。两项回归均先在主线基线复现。 [原始失败](initial-regression.txt) · [12 项定向回归](cpu.txt)

修复后只有成功提交的工作区结果可以结束工具调用。真实 Python 异常会随该结果返回。交互、持久状态和工作区消费同一个子项 ID。 [源码差异与设备用时](source.json)

| Thor 原生 TLS 上的操作 | 可重查的结果 |
|---|---|
| 在后台响应的 `interpreting` 事件到达后读取并取消 | 读到 `in_progress`；取消回包和随后 GET 均为 `cancelled`。子项为 `incomplete`、`outputs: null`，工作区文件列表为空。从原游标续读得到同一帧。 |
| 删除这个容器，再在同一容器 ID 直接请求 `print(42)` | GET 容器为 404。公开 SSE 的 `response.failed` 与随后 GET 一致，错误类型为 `object_not_found`。工具项保持 `incomplete`，没有日志。 |
| 在新容器执行 `print(1 / 0)` | 工具项为 `failed`，日志含真实的 `ZeroDivisionError`，模型完成后续回答，响应为 `completed`。 |

一次模型启动和 11 个公开请求共用 44.947 秒 GPU 租约。模型和监控子进程已回收，端口已释放，设备登记为停止态 rev768。四版 Python 与两版 Node SDK 用本次原始回包读取取消状态及断点续流。 [HTTPS 原文](wire.json.gz) · [设备和请求摘要](execution.json) · [租约](lease.json) · [SDK 回执](sdk.json)

在仓库根目录运行 `python3 -IB docs/evidence/serve-direct-python-terminal-20261212/verify.py` 可离线核对原始字节、每个响应的来源、工具状态和 SDK 回执。 [验证程序](verify.py)
