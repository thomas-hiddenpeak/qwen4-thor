# Chat 项目查询在回答落盘后中断

[#1306](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1306) · A07、A08、A12、Q01 · L2
基线 `e59a8f0fee5ae56f5424142f54a018f27a386a52`。[接续说明](../../APPLICATION_SERVICE.md#responses-任务记录与手动接续) · [客户端交接](../../SDK_METHOD_COMPATIBILITY.md)

## 何时要保留完整源码

Chat 项目查询新建 `chat-release-v5` 目录。工具首轮仍核对事件尾部，末轮新摘要在原有 ID、模型、时间、结束原因和消息之外，绑定服务档位、用量、审核结果、审核计数与对数概率。示例本身不请求对数概率。可变 `metadata` 不进入摘要。历史帧只保留 ID、摘要和接受标志。若仅剩回答历史而没有最终凭据，必须沿用原键查回。冲突保留原件，核实后再接续。

已有 v4 及更早目录按旧合同读取。旧任务无法补证原来没有保存的用量。回退到 `e59a8f0fe` 时，v5 任务继续使用签发版本的完整源码。八文件独立包和 rev794 均未改变。

## 进程中断与文件读取

[本机](device.json)使用[项目查询记录](../serve-chat-creation-receipt-20261217/observation.json.gz)和[结构化查询记录](../serve-chat-project-async-20261220/observation.json.gz)。分别读取真实的[登记 792](../serve-storage-guard-release-20261216/issued.json)和[登记 794](../serve-combined-delivery-20261217/issued.json)。HTTP 传输使用记录与派生副本，不发在线请求。未启动模型，未触碰用户操作目录。

[驱动](matrix.py)在临时目录用同步 Python 启动。回答摘要、历史及末尾凭据写入后，子进程在提交 `final` 前以 73 退出。每个任务监测源文件的打开和关闭，要求只读一次。后续进程核对原键和正文。每次恢复最多一次查回，成功后离线重开。

| 纯文本和结构化合计 | [v4 对照](old.json) | [v5](new.json) |
|---|---|---|
| 原回复、等值小数、可变标签各两次 | 6 次正常签发 | 6 次正常签发 |
| 用量、明细、档位、审核诊断、审核用量各两次 | 10 次误签 | 10 次均报告 `lookup_unresolved`，原目录逐字节不变。按原结果查回后均成功 |

旧版本对照用同步 Python 和原项目模块，其他依赖保持一致。新版本按[已有传输驱动](../serve-chat-lookup-errors-20261221/matrix.py)分配到异步 Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 与 [Node](../serve-chat-lookup-errors-20261221/peer.mjs) 6.34.0、7.47.0。六个入口各有成功及冲突样例，合计 26 次带键查回。每项冲突都由另一版 SDK 取回原回答。每个任务最后由同步 Python 无请求重开。这是共享持久状态的交接抽样。

[新旧目录对照](compat.py)另有 [12 组交接](compat.json)，分别覆盖回答未到、最终凭据丢失、已有最终凭据。新版可读取六个旧任务。旧程序遇到六个新版任务均在发请求前拒绝，操作目录不变，交还签发程序后均能接续。单元检查另含两种旧摘要、摘要混用、历史截短、身份切换、拒答与错误答案。

## 复核

在本提交完整仓库根目录执行 `python3 -IB docs/evidence/serve-chat-answer-ledger-20261222/verify.py`。以下采集使用本机临时目录，`sdk` 指向六版 SDK 路径表，应分别填写 Python 解释器和 Node 包目录。仅运行可信程序。

```bash
d=docs/evidence/serve-chat-answer-ledger-20261222
w=$(mktemp -d .q4t-work/chat-ledger-XXXXXXXX)
git show e59a8f0fee5ae56f5424142f54a018f27a386a52:tools/examples/response_project_receipt.py > "$w/baseline.py"
for side in old new; do
  python3 -IB "$d/matrix.py" "$side" "$sdk" "$w/baseline.py" "$w/$side.json"
done
python3 -IB "$d/compat.py" "$w/baseline.py" "$w/compat.json"
```
