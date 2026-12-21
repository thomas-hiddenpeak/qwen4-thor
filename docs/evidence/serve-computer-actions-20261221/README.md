# Responses 计算机动作读端和服务端基线

[#1166](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1166) · L1 · 基线 `acd0cc10f41eb1dd198aec867c2b7ad1e3fc078c`。
[调用方步骤](../../SDK_METHOD_COMPATIBILITY.md#核对计算机动作) · [交付摘要](readback.json) · [输入和产物](change-validation.json)

## 本机入口

用 [C++ 探针](probe.cpp) 和 [四组输入](inputs.jsonl) 直接调用原生规范化函数。
[链接记录](before-link.json)的源清单、引擎和库与[上次本机构建](../serve-mcp-mixed-resume-20261221/after-link.json)相同。
复用前逐项核对原生源文件及链接输入。使用 g++-14 和原合同探针编译选项，开启 `-Wall -Wextra -Werror`。
每行输入依次执行生成、注册、计数三次工具规范化及一次历史规范化。[原始结果](prior.txt)显示本地命令控制组通过。
两个计算机声明均停在 `tools[0]`，截图回填停在 `input[0]`。这是待修的服务端缺口。
没有实际推理、图像处理、外部调用或桌面操作。设备登记不变。

## 客户端对照

据[官方结构化动作说明](https://developers.openai.com/api/docs/guides/tools-computer-use)和项目固定的 SDK 类型区分有序动作与预览版单动作。
重新使用[项目资料查询的函数事件](../serve-structured-dispatch-20261220/README.md)，加入合成动作，核实何时能交付旁边的函数。
先检查动作声明、选择、坐标和待确认项，再按已见的开始、完成和终态比对。完整流、断点、截断查回、按 ID 读取及按键查回分别核验。
数字后缀无法校验错过的前缀。没有原请求只能验证形状和已见内容。已核对的动作仍要由应用决定是否执行并处理安全确认。

Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步，加上 Node 6.34.0、7.47.0。普通与 beta 共 372 个向量，每包 3,720 条[进程内轨迹](observed.json.gz)。
下表统计同批函数能否交付，未据此估计线上错误率。

| 样本 | [旧包](../serve-client-action-receipts-20261221/readback.json) | 新包 |
|---|---:|---:|
| 合法且交付 | 580 | 1,000 |
| 合法却被拒绝 | 420 | 0 |
| 冲突被拦截 | 1,520 | 2,720 |
| 冲突仍交付 | 1,200 | 0 |

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1167#pullrequestreview-6436733539)发现初始工具声明回显和条目 ID 约束的遗漏。
`86d7f06ba` 保留最初 2,400 次观察。本版补充初始槽位、类型、尺寸和环境的变更，以及已有 ID、长度及格式。
增加对照后，Python 旧采集器假设按键查回总能确认 ID，首次运行断言失败。修订采集器把未确认与已确认 ID 的拒绝分开记录。
只有 Python 的按键 JSON 原始回显矛盾 80 次在确认 ID 前拒绝。逐项检查所有其他拒绝仍有预期 ID。

旧包拒绝了带完整动作事件的合法流，部分 JSON 和数字续读接受无声明或有问题的动作。
新包逐条核对读取方式、次数、游标终态和已确认位置。历史结果的 8,280 项对照一致。
原 ID 长度测试使用没有动作的完成条目，保留原载荷为拒绝对照，合法的 128 字符 ID 配完整动作另测。
Python 初版的字节摘要导致游标无法序列化，改为十六进制摘要。小数坐标反例在部分 Python SDK 触发字段类型警告，读取器拒绝此值。

从仓库根目录执行 `python3 -IB docs/evidence/serve-computer-actions-20261221/verify.py` 复核。
重采时 [collect.py](collect.py) 接受 SDK 路径表、含解包后的 old 与 new 及对应压缩包的工作目录和全新输出文件名。
回退至 `65c3a4d0e121` 时保留原件和游标，另行核对声明、动作和待确认项。遇到冲突停止交付，按原 ID 核实。
