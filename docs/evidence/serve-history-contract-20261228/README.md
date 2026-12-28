# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1676](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1676) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-工具结果中的媒体) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `fbc98effec45d87c39f889cc855d79314f7206df`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/6cf2ee93ce32bbc725ddd9c265d9309085dc43cfb164c2f70c6c532ea54e647b/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-history-contract-20261228/verify.py
```

使用[前版](../serve-result-media-20261228/README.md)时，应用须在恢复前自行核实历史与回包里的工具结果来源。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 162bd7a13ecf07cf627508a324368e0298047c66 --build
python3 -IB tools/ci/client_handoff.py --source-commit 162bd7a13ecf07cf627508a324368e0298047c66 --check build/clients/cb9503a5be9bba3bdb3b1795040706183d52ff03fd2cc558bda25b25211130c2/q4t-chat-responses-handoff.tar.gz
```

## 恢复前检查

在直接提交、按 ID 引用、前序响应、会话和同一封存窗口中，保留实际工具结果。
函数和自定义工具的图片及文件都须恰有一个有效来源。只有隐藏地址的图片不能当作工具结果。
函数输入可省略图片细节，并允许部分未选字段为 `null`。自定义结果、会话追加和返回的结果使用各自较严格的格式。
原生[公开投影](../../../src/server/conversation_state.cpp)允许普通消息隐藏图片地址，
截图在未选择地址时可以只保留类型。显式提交截图仍需来源。
原始字符串不会被解释成工具指令。

本地历史不符合要求时，先找回原件，不发送请求。若流中已见冲突，不补查或推进到冲突位置。
保留旧版原请求、键、断点和私有目录。在旧客户端恢复前，由应用按同一规则检查历史和结果。
此次不接触外部媒体，不验证附件所有权或内容。封存窗口的真实性由服务端核验。

## 验证范围

[用例](cases.py)在已有项目查询和结构化回复的记录上组合历史与回包变体。
[采集](collect.py)运行六版 SDK 的内存传输，分别核对普通和 beta 的按 ID 获取、完整流、
数字断点、提前断流、原键 JSON 和原键流式查回。Python 四版分别覆盖同步与异步，Node 两版各一次。
[对照](observations.json.gz)共 726 个变体、7,260 对观察。3,780 组由误交付改为拒绝，
3,400 组有效数据保持交付，80 组原有拒绝继续拒绝。数据由测试构造，不代表真实业务的错误率。
另由单元测试覆盖取消前的检查与中断终态。

[评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1677#pullrequestreview-6524862134)后单独核对了完全省略 `output` 的事件。
函数、自定义工具和计算机截图分别覆盖已标完成的 `added`、有和没有完成状态的 `done`。
修正前 `d24599232` 的两种客户端共进入 18 次补查，修正后均在补查前拒绝。
6 个进行中的 `added` 通知仍可补查，所有断点保持原值。
这组独立检查见 [Python](../../../tools/serve_responses/test_stream_client.py) 和
[Node](../../../tools/serve_responses/test_stream_client.mjs) 的 `final result event requires output` 用例。
重新采集六版 SDK 与三包恢复记录后，与上版结果逐字节相同。

[首版观察](first.json.gz)和[首版身份](first-readback.json)保留了已拒绝结果却多发一次 GET 的路径。
最终版本只改变这 120 组请求轨迹，正常断流仍可按已知 ID 补查。无效的本地历史不会引发新请求。
调用方已经打开的流计一次访问。无效的原键 JSON 回包不能提供新 ID，流式查回仅使用已确认的进度。
[项目查询恢复](project.json.gz)的 1,440 组对照沿用同一预期，未重启模型。

从完整仓库重新采集时，给采集程序传入工作目录、[SDK 路径表](../serve-prompt-references-20261223/README.md)。
工作目录的 `reader/old`、`reader/new`、`followup/new`、`title/new` 各放匹配的已核验解包内容。
默认核对旧包及样例摘要后复用首轮旧版观察，需重新采集旧版时加 `--rerun-previous`。
