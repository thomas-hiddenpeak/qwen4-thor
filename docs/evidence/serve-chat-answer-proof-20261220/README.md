# Chat 发行记录查询在收到回答后中断

2026-12-20 · [#993](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/993) · A07、A08、A12、Q01 · L2 · [接入说明](../../APPLICATION_SERVICE.md#客户端与恢复边界) · [查验回执](change-validation.json)

[完整源码示例](../../../tools/examples/response_project_receipt.py)的 `ChatReleaseLookup` 新建 `chat-release-v3` 操作目录。
用[主线独立客户端](../serve-implicit-targets-20261220/README.md)或本提交内相同的 Python 客户端，可配合 rev794 的创建回执。发行包、独立包和设备登记都未更换。

## 问题和处理

在原实机报文上只改第一份完整回答，先给出 793，再按原键返回相同回答 ID 的 792。
旧版拒绝第一次结果，却可以用第二次结案。另有按本地格式重算校验和后调换凭据字段的问题。
[旧版与新版对照](migration.json)和[合同测试](tests.log)保留这些反例。原实机报文本身两次均为 792。

工具提交的回答为单个 JSON。收全并通过协议检查后，先在私有目录记录回答 ID、生成内容摘要及其是否匹配任务，
再决定能否写出 `final`。摘要覆盖模型、时间、消息和停止原因，允许已存元数据单独变化。
恢复只核对原操作，拒绝已变更的完整回答。签发凭据还须与调用、来源、回答和历史摘要同时一致。
校验和用于发现损坏。应用应保护目录与身份。能改写全套记录的主体也能重新计算校验和。

## 实机短验

[原生 TLS 实测](observation.json.gz)使用 rev794 主包的私有实例，同一[设备租约](lease.json)内启动一次。
四个进程接续同一操作目录，使用[真实发行登记第 4 至 6 行](../serve-combined-delivery-20261217/issued.json#L4-L6)。仅观察到一次工具读取。

| 客户端进程 | 业务动作 | 已确认结果 |
|---|---|---|
| 1 | 取得工具流，读记录，提交答案请求，在收到成功响应头后退出 | 两次生成，回答正文未由应用读取 |
| 2 | 用原键与原正文加 `q4t_replay_only` 查回，在同步首份完整回答后退出 | 完整回答有摘要，尚无最终凭据 |
| 3 | 再次显式查回同一操作 | 同键、同正文、同回答，写出 794 和来源 |
| 4 | 仅重新打开本地操作 | 返回同一证明，未发请求 |

一次能力读取和四条 Chat。工具轮与回答轮共 496 个输入、36 个输出 token，客户结算 532。
两次查回未再次生成回答或读取项目资料，计量保持不变，另一客户用量和预留为零。
13 份登记保护记录不变，模型退出码为 0，端口可重新绑定，CUDA 账归零。50 次 NVML 采样没有观察到其他计算进程。
轮询无法排除采样间隔内的干扰。未测试宿主重启、模型重启、长稳或其他应用的写入副作用。

## 接续与回退

保留私有目录及同版程序，遇到 `UnresolvedRead` 先核对原回答。旧版完成的任务没有首份回答摘要，
可复核已有字段，无法从旧凭据补证此前是否改过回答。旧版未完成任务从升级后第一份完整回答开始核对。
回退至 [#992 的源码](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/028266584d6954882aef9a9d5334c67d8d573a8b)时，
只在旧版创建新任务，并自行核实完整回答。已有新历史的目录交给当前版本接续。

## 复核

从仓库根目录运行 `python3 -IB docs/evidence/serve-chat-answer-proof-20261220/verify.py`，不访问服务。
脚本核实租约、样本、客户端、进程动作、复用的请求、实机清理与七个反例。
迁移对照在 Thor 本机用两代历史示例实际创建目录，传输使用[历史两轮请求](../serve-chat-creation-receipt-20261217/README.md)，15 组均只读一次项目资料。

```bash
d=docs/evidence/serve-chat-answer-proof-20261220
w=.q4t-work/serve-chat-answer-proof-20261220
mkdir -p "$w"
git show d6b37e6f25a526dfda42b8df0b5d9a37666b2832:tools/examples/response_project_receipt.py > "$w/v1.py"
git show 028266584d6954882aef9a9d5334c67d8d573a8b:tools/examples/response_project_receipt.py > "$w/before.py"
python3 -IB "$d/migration.py" "$w"
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
```

实机复现仅在对应设备及新的工作目录执行。设置 `REGISTERED_CHECKOUT` 为有 rev794 登记和独立包的仓库，
`SDK_ENVIRONMENTS` 和 `SDK_PYTHON` 沿用[私有实例驱动](../serve-project-beta-20261220/README.md#合同与复核)的环境。
[准备脚本](prepare.sh)沿用该驱动，换成当前客户端摘要及本次 Chat 场景。业务直接使用项目的 Python 客户端。

```bash
bash "$d/prepare.sh"
python3 -IB tools/evalscope/gpu_exclusive.py --output "$w/lease" \
  --compute-backend nvml --nvml-session --inherit-lease -- \
  "$SDK_PYTHON" -IB "$w/driver.py" "$REGISTERED_CHECKOUT" "$w/live" "$SDK_ENVIRONMENTS"
```
