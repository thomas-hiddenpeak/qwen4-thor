# Responses beta 在原生 TLS 入口更换后的恢复

[业务问题 #863](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/863) · [独立包核对](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) · [调用示例](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)

## 范围

2026-12-19 在 Thor 使用主线 `0121912ca` 的测试工具和已登记 rev794 的主引擎及入口。
按 [#861 对应的独立交付](../serve-sdk-beta-recovery-20261219/README.md)使用八文件独立包
`18cf19d97828` 的 Python 读取器和同源的单次写入助手。实际客户端为 OpenAI Python SDK 3.55.1 同步版。
八文件包在 `6babf5fdb` 核过，随后治理合并没有改变客户端输入。运行时逐字节核对读取器摘要。

单次 GPU 租约约 43 秒。一个私有模型实例、两个先后运行的临时原生 TLS 入口、两个临时租户。
12 次 SDK 调用，另读一次能力。管理侧另查就绪、配置和计量。未操作设备服务，结束后模型退出码为 0，
端口可重新绑定，13 份受保护记录不变，NVML 工作进程已回收。轮询无法排除采样间隔内的短暂干扰。

| 断点或竞争 | 观察 | 结算变化 |
|---|---|---|
| 收到 HTTP 200 后关闭，应用未读正文 | 原键和原请求附加 `q4t_replay_only` 得到回答 42，按 ID 读回、事后取消均为同一 completed 结果 | 88，再查和事后取消均未增加 |
| 另一租户复用 ID 或键 | ID 查询 404，原键查回 409 且禁止自动重试 | 该租户没有计费 |
| 收到事件 0 后断开，原任务结束后替换入口 | 一次 beta GET 保留 `starting_after=0`，核验终态序号 10，回答 42 与完整读取一致 | 88，续流未增加 |
| 后台输出首个文本增量后断开，在运行中取消 | 首个增量仍在保留的输出中，按 ID 确认 cancelled，取消时的预留已释放 | 95，再读未增加 |

[原始观察](observation.json.gz)包含调用、计量、模型结束行、租约时间线和采样。
[租约结果](lease.json)移除本机锁和解释器路径，保留退出与监控结果。复核三条模型结束记录及
271 个已结算 token。只覆盖[索引](../serve-sdk-beta-recovery-20261219/sdk.csv)中该版本的创建、
读取与取消，其他 SDK 沿用原证据。这里更换的是测试入口，模型一直存活。未验证自动拉起、
模型重启或生成中跨进程接管。未更换主备包。若回退旧客户端，应先停用依赖 beta 恢复的调用。

## 复核

从仓库根执行 `python3 -IB docs/evidence/serve-beta-live-20261219/verify.py`。
[复核程序](verify.py)使用 Python 标准库，包含 14 个反例。PR 同时用[验收回执](change-validation.json)
核对本次工具、SDK 助手和实物证据身份。

需要重做 L2 时，准备独立且可信的已登记 rev794 停止态工作区与 OpenAI Python SDK 3.55.1 环境。
在仓库根将 [driver.py](driver.py) 和 [exercise.py](exercise.py) 复制到新的
`.q4t-work/serve-beta-live-20261219/`。从核验过摘要的独立包解出 `client/tools/`，
置于该目录。指定 `HOST` 为带登记的仓库根、`SDK_PYTHON` 为该环境的解释器绝对路径。
先使用下述预检。运行实机命令前确认本次有 GPU 窗口，使用从未使用过的输出名。

```sh
base=.q4t-work/serve-beta-live-20261219
"$SDK_PYTHON" -IB "$base/driver.py" "$HOST" "$base/preflight"
python3 -IB tools/evalscope/gpu_exclusive.py --output "$base/lease-1" \
  --nvml-session --inherit-lease -- "$SDK_PYTHON" -IB "$base/driver.py" "$HOST" "$base/run-1"
```

新结果单独保存。观察输出需要逐项核对，离线命令默认读取本次已提交记录。
