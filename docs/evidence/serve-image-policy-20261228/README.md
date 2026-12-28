# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1678](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1678) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `f80fa1b6a127c0fbf051e831ab21b9ac5507542d`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/8dcad6892616b4faea8c5f6e8e972a4a0ce59f7c2bee4d075cfe553d71c69456/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-image-policy-20261228/verify.py
```

使用[前版](../serve-history-contract-20261228/README.md)时，应用须在恢复前自行核实图像策略和最后确认的快照。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --build
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --check build/clients/6cf2ee93ce32bbc725ddd9c265d9309085dc43cfb164c2f70c6c532ea54e647b/q4t-chat-responses-handoff.tar.gz
```

## 恢复前检查

完整保存本次请求、模板版本、工具历史和最近可信快照。显式开关须原样生效。
自动选择仅统计提示展开后、本轮直接提交的用户消息中的 `input_image`。
有两张或更多时返回 `enabled`。零或一张时，省略 `image` 就不回显，
提交 `{}` 或自动选项则返回 `disabled`。引用、继承项和工具结果不计入。
模板未固定、代理或会话可能引入额外图片时，客户端只排除可证实的冲突。
只有精简进度时允许稍后补充。冲突时保留最近已确认位置，不派发工具。

新端观察到具体策略时写入 `q4t_rc4`，已有归属和提示限制继续保留。旧格式不记录策略。
使用数字位置或旧包时，应用须另查已确认的策略、首个快照和权限。
既有任务固定原签发包。旧读取器不能打开新格式。

## 验证范围

[用例](cases.py)基于已录制的项目工具和结构化答复，在本机替换请求与回显。
覆盖普通和 beta 的直接流、断流补查、按 ID 获取、续读和按原键恢复 JSON 或流。
[驱动](collect.py)使用内存传输。Python 2.8.1、2.33.0、3.42.1、3.55.1
每版测试同步和异步，Node 6.34.0、7.47.0 各一组。每组 640 例。
[新旧观察](observations.json.gz)逐例复核读取次数、交付状态、终态和断点。

| 构造条件 | 每版读取器累计 | 前版 | 本版 |
|---|---:|---|---|
| 设置和结果一致 | 2,160 | 交付 | 交付 |
| 错误、缺失或多余的回显 | 3,520 | 交付 | 拒绝 |
| 选项为空值或含未知键 | 720 | 交付 | 拒绝 |

这是构造的合同差异，不能推算线上发生率。取消和模板展开由针对性单测另验。
[项目查回对照](project.json.gz)按包各 1,440 组，与[基准](../serve-response-local-target-20261223/README.md)一致。
[断点互读](checkpoints.py)逐字节比较新旧 Python、Node 的 12 个旧格式向量，
并对 24 个带策略的向量双向恢复。最长 413 字符，原有上限为 512。
[结果](checkpoints.json)仅记录测试向量的版本、长度和摘要。
从项目根运行 `python3 -IB docs/evidence/serve-image-policy-20261228/checkpoints.py OLD NEW`，
其中 `OLD` 和 `NEW` 为前后两套独立解包目录。比对输出与上述结果。

复用[实机读回](../serve-image-speech-recovery-20261126/combined.json)中普通关闭和 beta 开启的两个实例，
输入分别为 1,078 和 550 个 token。本轮未重新加载模型、请求外部图像或改变设备登记。

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/22#pullrequestreview-6525066722)
补充了部分请求的对照。只知道前序响应与两张直接图片时，完成回包仍须给出实际开关。
Python 和 Node 均复现了首轮候选错误派发。修复后单图省略、双图两种模式及精简进度通过，
双图缺失回显时拒绝。这个组合在两端的单测中单列，未并入上表。更正后的四包摘要以最终清单为准。
