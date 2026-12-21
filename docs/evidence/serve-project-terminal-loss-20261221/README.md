# 项目发行号查询在终态后断流的接续

2026-12-21 · [#1181](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1181) · A07、A08、A12、Q01 · L2 · 完整主线源码

## 行为和使用范围

[两轮查询示例](../../../tools/examples/response_project_receipt.py)在回答流中收到独立校验通过的终态后，先把状态及有序输出摘要写入原私有目录。随后出现传输错误、取消或服务错误都不能交付该回答。只有正文完整结束并通过业务检查，或者在相同身份下按原 ID 查回一致证据，才可交付。已有历史仍允许相同的中间消息后追加独立最终消息。[接手与错误处理](../../APPLICATION_SERVICE.md#发行记录查询的错误处理)

未通过校验的终态不约束下一次有效查询。先发现终态本身无效时报 `lookup_invalid`，不会让后到的错误覆盖它。有效终态后的服务错误仍报 `lookup_remote`。相同 ID 的状态、阶段或既有内容改变时不写入 `final`。

发布渠道为完整源码中的示例。Python、异步 Python 和 Node 共用同一记录逻辑。没有调整目录格式、公开游标、服务端、独立读取器和设备包。回退到 `3fe91461743c4fb3c9be34205b542c1d72a09e6d` 时保留完整目录，旧版不保证为新收到的终态提前落盘。旧操作可能没有这份证据，接续前应先核对原始回答。

## 真实主机和故障组合

在 [Thor](device.json) 本机上，四版 Python SDK 与两版 Node SDK 用不同进程接手同一临时目录。两种方向、同步和异步、普通与 beta、文本与结构化各组合一次，分别注入五种尾部故障。[基线](before.json.gz)和[修复](after.json.gz)各 80 次查询，均由真实代码读取一次发行号文件，接手时只按 ID 查询一次。inotify 每次首轮收到一次打开和一次只读关闭，接手没有读文件事件。成功时再读本地凭据也无新增请求。没有对外联网、启动模型、改变实际发行状态或接触运行中服务。

* 使用 [rev792 记录](../serve-project-receipt-recovery-20261217/observation.json.gz)里的完整回包作为信封。结构化组使用 [rev794 记录](../serve-project-async-20261220/observation.json.gz)里保存的普通和 beta 投影、调用 ID、输出、元数据结构及真实发行记录。任务号在新操作内生成。SDK 使用内存传输，SSE 帧和结尾故障由驱动合成。这轮只复核客户端和持久化行为。
* [干净结束对照](control.json)去掉最后的错误，独立核对各终态。最初按故障标签统计为 48 次冲突，其中 8 次结构化回答只有过程消息，单独校验已不成立。保留原结果，按实际校验拆分如下。

| 情形 | 次数 | 基线接手 | 修复后接手 |
|---|---:|---|---|
| 有效失败或未完成改为成功，或文本过程消息的阶段被改写 | 40 | 产生错误的成功凭据 | 全部拒绝，原历史保留 |
| 有效终态与查回一致 | 16 | 成功 | 成功 |
| 消息 ID 损坏，或结构化终态只有过程消息 | 24 | 成功 | 首次校验失败，不写无效历史，原 ID 的有效查回成功 |

首次追加取消和损坏帧用例时，在任务元数据生成前复制了夹具。两例提前触发身份检查，原日志保留在本机工作目录。修订后在分配任务号后生成帧，针对取消、发布历史中断及重开的四个 Python 和四个 Node 检查通过。

## 独立评审修订

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1183#pullrequestreview-6439360150)发现，通用读取器可以接受仅用于展示的失败投影。应用在保存失败和未完成回答前还需核对输出数组、条目和诊断。没有 `output`、值为 `null` 或夹带无效项时不写历史。有完整诊断和空数组的失败，以及带有相符消息事件的未完成回答，仍能约束后续查回。

[补充组合](projection.py)以 Python 3.55.1 和 Node 7.47.0 双向接手，普通文本和 beta 结构化各十种情形。[首审版](projection-before.json.gz)的 4 个缺失输出案例中，同步和异步 Python 各有一次未分类异常，Python 先行的这两例没有继续接手。Node 先行的两例给出通用失败。另有 12 个错误历史会阻止有效恢复。[修订](projection-after.json.gz)后这 16 例都能正确分类并接手，32 个无效投影均未污染历史，8 个已核对的合法失败或未完成结果都阻止了改写。[六版复测](recheck.json.gz)仅重跑原表中受影响的 32 个失败和未完成场景，结果与首审修复一致。其余使用同一套未变的已完成回答路径。

首次补验同时运行两组文件监听，重叠期间出现两对打开和关闭，两组均中止。保留该次观察，不用它证明读取次数。随后串行执行涉及同一记录的两组对照，全部满足单次读取检查。

## 复查

标准库核对保存的原始结果。重跑业务矩阵需在 Thor 上使用项目已核准的六版 SDK 路径表，指定新的输出目录。使用同一份 [Python 驱动](matrix.py)和 [Node 接手程序](peer.mjs)在基线或修复版根目录下运行，临时操作目录仅供这一轮使用。

```bash
d=docs/evidence/serve-project-terminal-loss-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/control.py" | cmp - "$d/control.json"
python3 -IB "$d/matrix.py" "$SDK_PATHS" "$NEW_OUTPUT/result.json"
python3 -IB "$d/recheck.py" "$SDK_PATHS" > "$NEW_OUTPUT/recheck.json"
"$PYTHON_3551" -IB "$d/projection.py" "$NODE_7470" > "$NEW_OUTPUT/short.json"
"$PYTHON_3551" -IB "$d/projection.py" "$NODE_7470" --more > "$NEW_OUTPUT/more.json"
"$PYTHON_3551" -IB "$d/projection.py" "$NODE_7470" --partial > "$NEW_OUTPUT/partial.json"
```
