# Chat 发行号查询的跨客户端接续

2026-12-20 · [#1051](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1051) · A07、A08、A12、Q01 · L2 · [回执](change-validation.json)

## 使用与边界

从[完整源码示例](../../../tools/examples/response_project_receipt.py)或
[Node 入口](../../../tools/examples/js/response_project_receipt.mjs)接手原目录，
按[手册](../../APPLICATION_SERVICE.md#客户端与恢复边界)固定身份、回答格式和资料摘要。
两个 SDK 各自发送请求。短时 Python 进程只通过匿名管道接收指令和响应，复用同步 Chat 的
锁、流校验、一次读取和回答历史。每个操作使用独立私有目录。已认领的读取丢失结果时停下对账。

回退时保留目录，用同提交同步 Python 或 `c7272773b` 配套的同步源码和读取器接续。
[独立包](../serve-reference-message-lookup-20261220/readback.json)不含此应用，设备主备包未更改。
同期 [Responses 交接](../serve-project-async-20261220/README.md)有独立的身份和操作格式。

## 实机核对

[动作和落盘记录](observation.json.gz)包含八次 Chat POST。另取一次能力声明。
[分工表](../../SDK_METHOD_COMPATIBILITY.md)列出六个 SDK 版本各自的动作。
普通数字和严格 JSON 各用一个目录。先让原生服务完成流式生成，在客户端传输层只向读取器
交付首个完整事件，再分别模拟 Python 断流和 Node 取消。此时尚未认领资料。
另一个进程用原请求和原键查回完整工具结果。读取固定[发行记录](../serve-combined-delivery-20261217/issued.json#L4-L6)
后发出回答请求，收到 200 响应头后丢弃正文。更换原生 TLS 入口，保留同一地址、模型和证书，
再由新进程仅查回回答。异步 Python 或 Node 和原同步客户端分别核对本地凭据。

* 实际回答为 `794` 和 `{"publication_revision": 794}`。inotify 在固定文件上每笔只观察到一次打开和关闭。
* 四次生成合计 1,153 个输入和 78 个输出 token。四次查回没有新增扣费，另一租户所有计数为零。
* [独占租约](lease.json)约 55.8 秒，55 次 NVML 采样。未观察到竞争，无法排除短于采样间隔的干扰。
  模型只启动一次，13 份登记状态文件保持原样，端口可回收，临时密钥文件已清理，CUDA 分配账本归零。
* 仅覆盖已完成的服务端响应和客户端接续。更早断开时可能没有完整回执，仍需保留未决目录。
  此次未切换设备包，未做宿主重启、冷启动维护、长稳或全量性能测试。

## 故障与复核

第一次 Python 断流夹具只匹配 LF，原始记录使用 CRLF。改为保留原始行尾后重验。
Node 省略能力参数时曾因序列化缺字段而拒绝本地重开，补齐默认值后两个 SDK 都已重验。
[离线合同](contracts.json.gz)在四版异步 Python 和两版 Node 上各通过四项，
包括身份、拒绝跳转、错误响应、未决读取和中断后接手。Python 覆盖 307 和 308，Node 覆盖 308。
[第一次启动驱动](driver-preflight.json.gz)漏传 `--inherit-lease`，缺少 `Q4T_MANAGED_LEASE_FD`，
在创建业务目录及启动模型前退出。补齐继承参数和单租约 NVML 会话后完成上述实测。

在仓库根目录可离线核验记录与八个反例。

```sh
python3 -IB docs/evidence/serve-chat-project-async-20261220/verify.py
```

需要重新实测时，先按[环境说明](../serve-project-beta-20261220/README.md)配置
`REGISTERED_CHECKOUT`、`SDK_PYTHON` 和 `SDK_ENVIRONMENTS`，后者还需包含两个 Node SDK 目录。
在全新工作目录中运行，保留旧证据。实机限 1 次模型启动、10 次 Chat、10 分钟。
[准备脚本](prepare.sh)复核读取器八个文件与设备停止状态。下列命令使用一把锁覆盖整个业务阶段。

```sh
d=docs/evidence/serve-chat-project-async-20261220
w=.q4t-work/serve-chat-project-async-20261220
bash "$d/contracts.sh"
bash "$d/prepare.sh"
python3 -IB tools/evalscope/gpu_exclusive.py --output "$w/lease" \
  --compute-backend nvml --nvml-session --inherit-lease -- \
  "$SDK_PYTHON" -IB "$w/driver.py" "$REGISTERED_CHECKOUT" "$w/live" "$SDK_ENVIRONMENTS"
python3 -IB "$d/collect.py" "$w"
```
