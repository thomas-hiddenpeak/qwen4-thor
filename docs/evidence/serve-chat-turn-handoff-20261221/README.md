# Chat 整轮恢复与项目查询接手

[主单 #1189](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1189) 的 L1 检查使用主线 `e3266fda52ea` 的完整源码。
[独立包](../serve-chat-diagnostic-prefix-20261221/README.md)仅包含读取器。SDK 入口和项目示例还需对应源码。

## 什么时候能交给下一步

* 按 ID 查回整轮时，保留原始输入或事先固定的历史标识。已经看到的选择与查回结果也要一致。
  正文、工具参数、工具结果、顺序或拒答发生冲突就停止。查回完成本身不能授权执行工具。
* 项目查询首轮遇到流内错误后由应用显式接手。只用原键查回调用，核对通过才读一次原记录。
  末轮断线后仍按末轮原键查询。错答、拒答、已记 ID 冲突或操作目录损坏时不交付结果。
  回退保留原始流、历史标识、两轮键和完整操作目录，按[原版恢复说明](../serve-chat-lookup-errors-20261221/README.md)接手。

## 样本和结果

[已存整轮夹具](../serve-chat-stored-turn-wire-20261221/cases.py)包含已录制的工具和回答以及受控历史。
按九种输入各构造一份匹配前缀、一份拒答冲突和一份重复诊断。
[记录](results.json.gz)逐例保存 GET 次数与处理结果。Python 标准库、四版 Python SDK 的同步与异步入口、
两版 Node SDK 各 27 例，合计 297 例。每个入口均有一次正常结束、两次返回工具、24 次阻止交出结果。
没有输入和历史标识时先在本地拒绝。

[项目回包](../serve-chat-creation-receipt-20261217/observation.json.gz)配合 rev792 的[发行记录](../serve-storage-guard-release-20261216/issued.json)。
Python 同步示例用文本和受控 JSON Schema 各八例。[记录](answer.json)依次给出首次接手结果、再次打开结果和传输次数。
两组均只在正常与末轮断线恢复两例中成功重开。不同 ID 这例先记录一个成功答案，删除本地终态后查回另一 ID，必须停止。
每例实际读取发行号一次。诊断、断线和破坏文件均为注入。传输在内存完成，未重启进程、联网或加载模型。

## 复核

在完整仓库根目录运行。默认复核所有已保存的记录，实际重放标准库 27 例和项目查询 16 例。

```sh
python3 -IB docs/evidence/serve-chat-turn-handoff-20261221/verify.py
```

从同一入口追加 `--sdk-map` 和 `--schema-python` 可重放全部入口。前者是本机 JSON 文件路径，键为
`python-2.8.1`、`python-2.33.0`、`python-3.42.1`、`python-3.55.1`、`node-6.34.0` 和 `node-7.47.0`，
值分别为解释器与 Node 包目录的绝对路径。后者是安装了合同校验依赖的 Python 解释器路径。
只使用可信的本机工具。脚本在临时目录为原驱动补入前缀参数，不修改原夹具。
