# 用 Responses beta 跨进程查回项目发行号

2026-12-20，[#938](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/938)。
[完整源码示例](../../../tools/examples/response_project_receipt.py) · [用法与回退](../../APPLICATION_SERVICE.md#客户端与恢复边界)

## 现场与结果

Thor 从已登记的 rev794 启动一个私有模型，使用临时原生 TLS 入口。
在一次约 48 秒的 GPU 独占租约内更换一次入口，六个客户端进程接续同一私有操作目录。
按凭据、租户、地址和选择器绑定业务，原生服务端和独立读取器的文件身份未变。
唯一资料是[已核验的真实发行登记](../serve-combined-delivery-20261217/issued.json#L4-L6)，
固定路径和摘要从客户端提供。服务保持 STOPPED，未触碰已交付实例。

| OpenAI Python SDK | 客户端行为 | 观察 |
|---|---|---|
| 2.8.1 | 首发非流式后台工具轮 | 收到 200 后主动退出，未读正文 |
| 3.55.1 | 按原键与原请求查回 | `in_progress`，保存原 ID，尚未认领工具 |
| 2.33.0 | 尝试按普通入口重开 | 本地拒绝，无新请求 |
| 2.33.0 | 取回原 ID，读发行记录，提交流式回答 | 工具名、参数和调用 ID 核对通过。只读一次。保存 `response.created` 事件 0 和回答 ID 后退出 |
| 3.42.1 | 临时入口更换后重开 | 核对本地前缀，按回答 ID 读取完整 JSON，得到 794 |
| 3.55.1 | 再次本地重开 | 从已核验的最终记录返回相同凭据，未再发请求 |

一次能力读取外共有 5 个 SDK 请求，均有且仅有 `beta=true` 查询参数，重试计数为 0。
回答轮通过原 ID 核查已存资源，另见[按事件序号继续读 SSE](../serve-beta-async-20261220/README.md)。
在途准备时预留 473 token。工具轮 345 输入、18 输出，回答轮 134 输入、4 输出。
客户计量与模型总量均为 501，未结预留和另一客户的用量均为 0。
两个进程中断点设在客户端，模型未重启。模型退出码 0，端口可重新绑定，CUDA 账归零。
13 份受保护记录未变。GPU 轮询无法排除采样间隔内的短暂干扰。

## 合同与复核

原示例不接受 `beta`，新增三项调用均报参数错误。修正后原有和新增共 44 项通过。
[四版 SDK 对照](matrix.py)各自使用普通入口和 beta 入口模拟 307、308 与默认查询参数冲突。
2.8.1、2.33.0 使用显式查询参数，3.42.1、3.55.1 使用具名 beta 资源。
24 组都按预期只发送一次或在冲突时拒绝。原始失败保存在[主机记录](contracts.json.gz)。
[实机观察](observation.json.gz)含两轮请求、原记录引用、前缀与用量。凭据、私有目录和推理内容未附入。

在本次提交的仓库根目录直接复核，无需启动模型。

```sh
python3 -IB docs/evidence/serve-project-beta-20261220/verify.py
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
```

`unit.py` 用于把示例和测试副本放到同一临时目录后做修复前后对照。
`matrix.py` 使用已安装对应版本的解释器及 SDK，在内存中运行。
如需复现实机，请在 `.q4t-work/serve-project-beta-replay` 放入本目录的
`driver.py`、`exercise.py` 和 `action.py`，把核验过的[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)
展开到其中的 `client`。示例使用同版仓库的读取器，另核对八个文件与归档一致。
`SDK_ENVIRONMENTS` 是本地 JSON，键为 `python-版本号`，值为该 SDK 环境的解释器路径。
`SDK_PYTHON` 对应 3.55.1。登记工作区应仍在本次验证的 rev794 停止状态。使用新输出目录。

```sh
stage=.q4t-work/serve-project-beta-replay
python3 -IB tools/evalscope/gpu_exclusive.py --output "$stage/lease" \
  --compute-backend nvml --nvml-session --inherit-lease -- \
  "$SDK_PYTHON" -IB "$stage/driver.py" "$REGISTERED_CHECKOUT" "$stage/live" "$SDK_ENVIRONMENTS"
```

限同步 Python 项目查询。多代理、其他 SDK 的两轮业务和模型重启未在本次验收。
回退前先用当前版本完成 beta 任务，或保留原版本和整个目录供恢复。
不要将 beta 目录交给旧版客户端。新任务可用普通入口。
