# Responses 工具交付前检查拒答与明确终答

2026-12-20 · [#1003](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1003) · A07、A08、A12、Q01 · L1

旧版只在结构化输出时检查主回答和待处理动作的冲突。项目查询使用普通文本。
将主助手拒答放进发行记录的工具轮，旧包仍会把 `read_release_record` 交给应用。

## 使用和回退

新任务用[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `547eb39869f8` 中的 Python 或 Node 读取器。
请在完整终态通过检查后再执行调用。发生冲突时保留记录与上次确认位置，核对原响应，不重发创建。
[原生解析器](../../../src/server/chat_response_parser.cpp)允许普通文字说明伴随工具。
主助手拒答或明确的 `final_answer` 不能和同步待办一起交付。
按[原生异步续答](../../../src/server/responses_file_search_execution.cpp)，全部待办为明确异步调用时，之后可以有独立答复或单独拒答。
过程更新、空白或混合内容均不能作为该拒答。子助手的拒答不代表主助手拒答。

[项目查询](../../APPLICATION_SERVICE.md)还需完整源码里的示例。首轮冲突发生在认领前。
回答轮记录已核对的终态后，再检查所有过程消息和最终消息。含拒答时不保存成功凭据，后续查回也不能删掉已见拒答。
旧凭据只保留原有字段和适用的摘要，需用原响应另查。保留原操作目录与签发版本。
回退到 [`49cd3d552bcc`](../serve-response-resume-input-20261220/README.md) 时应用自行核对冲突。
[独立包](readback.json)只换两个读取器。设备 rev794 与主备包不变。

## 验证

[SDK 记录](observations.json.gz)采用四版 Python 同步和异步、两版 Node，通过本地传输对照标准和 beta 路径。
每组使用函数或自定义调用，覆盖按 ID 读取、完整流、数字位置、断线查回、按键恢复 JSON 和 SSE。
由[原样例](../serve-structured-dispatch-20261220/cases.py)构造受控变化。名称中的 `native` 选择普通工具断言。
新旧包各 4,440 组。旧包交出调用的 2,880 组冲突在新版均停止，未确认冲突终态。1,560 组保留原调用。
另用新包重跑原 6,400 组，动作、查回次数、游标和终态均与此前记录一致。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1004#pullrequestreview-6428913380)在未交付的 `f2c72d0cc` 发现精简进度帧可以夹带拒答。
上述对照含 600 组进度变体，覆盖标准和 beta 的完整流、断线及原键续查。
480 组冲突均在进度帧处停止，不发补查，保留创建帧位置。120 组无正文的消息标记仍可用。
[首次修订记录](progress-first.json.gz)来自未交付的 `9b6a5b42807b`。缺少内容类型时四版 Python 将拒答保留为额外字段，
导致 96 组误收。最终版本按实际字段判断，原条件复核通过。另以两端单元覆盖无类型的独立内容事件。
旧式投影只绑定已见拒答的条目、发言者和位置，不能核对完整正文。工具业务需提供含 `stream: true` 的原始流请求。

[项目记录](query.json)取自[两轮实测](../serve-project-receipt-recovery-20261217/observation.json.gz)，按
[三项新测试](../../../tools/examples/test_response_project_receipt.py)在本地注入冲突和模拟中断。
旧源码与旧包均未按预期拒绝。新版直接创建与原键查回均未认领，随后改为合法说明再查回才读取一次。
已知 ID 查回明确终答时读取零次。回答轮在读取一次后收到拒答与 792，重查也不能改写历史或保存成功。
将首轮候选应用配旧版读取器时，两种冲突都会读取资料。最终应用在创建前停止，未发请求或读取资料。
手动交接工具时也会先查读取器。应用源码和读取器应一同更新。
未新发网络请求，未验证模型生成这些组合的概率。未重跑长稳或整机发行。

```bash
python3 -IB docs/evidence/serve-response-action-refusal-20261220/verify.py
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
```

首条命令离线核对 SDK 观察值。重采集时可追加工作目录和 SDK 路径表两个参数。
工作目录提供 `old.tar.gz`、`new.tar.gz` 及其解包目录 `old/`、`new/`，重采集记录仅写入该工作目录。
