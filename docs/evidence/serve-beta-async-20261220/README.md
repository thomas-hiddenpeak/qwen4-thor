# 两种异步 SDK 断线后找回 beta 回答

[业务问题 #936](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/936) · [客户端接入](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读) · [早期同步 Python 对照](../serve-beta-live-20261219/README.md)

2026-12-20，Thor。rev794 主包的私有引擎及原生 TLS 入口。
使用[八文件独立包](../serve-structured-phase-20261219/readback.json) `259d2e7fea06` 的两个读取器，
单次写入助手从完整源码加载。预备阶段取自 `ffa9ecdbb`，在 `676e7a39c` 复核全部八个文件、两个助手及设备身份。
该组合独立于服务端开发候选。设备发布事务保持 STOPPED。

## 核验结果

一份 GPU 租约持续 60.3 秒，一个模型实例运行至结束。两个客户端先后各更换一次临时原生入口，
共三个入口进程。每种 SDK 各读一次 capabilities，另发 12 次业务调用，重试计数均为零。
两端共完成六次后台生成。每次查回、查询、续读与取消只发一次，跨客户使用 ID 返回 404，
用原键查回返回 409 `stored_write_outcome_unknown`，明确禁止重试。

| 操作 | OpenAI Python 3.55.1 异步 | OpenAI Node 7.47.0 |
|---|---|---|
| 创建收到 HTTP 200 后丢弃正文，任务完成后按原键找回 | 42，88 token | 42，88 token |
| 按 ID 再读及事后取消 | 原 completed 结果，未增加用量 | 相同 |
| 收到事件 0 后断开，后台完成再替换入口，续读与完整查询比较 | 一次 GET，终态序号 10，42，88 token | 相同，查询参数顺序不同 |
| 收到首个文本增量即断流，确认任务仍在运行，取消后重读 | cancelled，90 输入、5 输出 | cancelled，90 输入、13 输出 |
| 本客户端合计 | 271 token | 279 token |

取消时的输出量取决于实际进度，表内数字只用于复核本次样本。两端都保留已收到的文本前缀，
各释放 602 token 的预留。客户账合计 550，独立计量为 520 输入、30 输出。另一客户全程为零。
端口可重新绑定，临时策略和密钥已移除，模型退出码为 0，CUDA 账清空，13 份受保护记录不变。
GPU 轮询无法排除采样间隔内的短暂活动。

## 核对方式和范围

在提交根目录运行 `python3 -IB docs/evidence/serve-beta-async-20261220/verify.py`。
[原始观察](observation.json.gz)含请求方法、查询、状态、回包、监控与计量。
[验证脚本](verify.py)将查回、读取、取消及序号零续读逐项对齐
[SDK 索引](../serve-sdk-beta-recovery-20261219/sdk.csv)和[写入恢复矩阵](../serve-sdk-beta-recovery-20261219/matrix.csv)，
并用 25 个反例核对。原矩阵的离线记录保持原属性。运行环境使用 httpx2 2.16.2 和 Node 24.18.0。
[驱动](driver.py)、[Python 业务](exercise.py)和 [Node 业务](node.mjs)供复核。
如需按原流程重跑，三个文件放在仓库 `.q4t-work` 下同一独立子目录，核验并展开客户端包至
该目录的 `client`，在仓库根目录用项目独占租约执行驱动。显式使用 NVML 会话并传递租约文件描述符。
下列命令中的 `SDK_PYTHON`、`REGISTERED_CHECKOUT` 和 `NODE_SDK` 分别指向含指定 SDK 的解释器、
已登记工作区和 Node 的 openai 模块根目录。`stage` 是上文准备好的目录，租约和输出目录需尚不存在。

```sh
stage=.q4t-work/serve-beta-async-replay
python3 -IB tools/evalscope/gpu_exclusive.py --output "$stage/lease" \
  --compute-backend nvml --nvml-session --inherit-lease -- \
  "$SDK_PYTHON" -IB "$stage/driver.py" "$REGISTERED_CHECKOUT" "$stage/live" "$NODE_SDK"
```

复核脚本分别对应另一客户的 `not-found` 和 `unconfirmed` 记录，保留运行中取消的实测结果。
25 项反例按内容去重检查。
本次没有更改服务、SDK 或独立包，回退只涉及本记录和手册。

首次按键查回在原任务结束后。未覆盖正进行中的查回、完整双轮工具业务、模型重启、宿主重启、
多代理头部或其他 SDK 版本。[下一项 #938](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/938)跟进项目记录查询。
