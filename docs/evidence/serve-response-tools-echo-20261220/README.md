# Responses 函数和自定义工具声明与回包的一致性

2026-12-20 · [#1009](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1009) · A01、A07、A12、Q01 · L1

项目查询凭原始请求授权。旧版即使收到名称或输出约束不同的工具声明，仍能认领取回发行记录的调用。
新任务使用[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `8758cc57df03` 或配套源码，保留请求中的 `tools`。

## 适用范围

[原生执行](../../../src/server/responses_execution.cpp)回显初始的公开声明。
两端按[原生输入](../../../src/server/responses_input.cpp)核对函数顺序、名称和命名空间、描述、调用方、异步与延迟选项、严格模式、参数和输出格式。
两端也核对自定义工具语法和所属命名空间的描述。允许从本地声明推导的默认值。回包无法添加授权。实际执行仍受[后加工具](../../../src/server/responses_tool_catalog_history.cpp)与[搜索发现](../../../src/server/responses_tool_search.cpp)约束。

仅在显式传入工具列表时比对其中的函数和自定义工具。未在本地声明目录的托管提示和内建工具均不能据此推断声明一致。
完整原生响应必须回显上述声明。精简投影可以缺少目录。
[项目查询](../../APPLICATION_SERVICE.md)还需完整源码中的示例，首轮认领和第二轮保存凭据都要求有匹配的声明。
出现冲突时保留目录、原始回包和上次已确认位置，按原键或 ID 查回。已认领操作不得重新读取资料。
旧凭据没有补验。回退时示例与源码一起取 `1cbb65dc0`，独立包取 [`547eb39869f8`](../serve-response-action-refusal-20261220/README.md)，应用另查声明。
[八文件清单](readback.json)仅两端读取器变化。设备 rev794 与主备包不变。

## 复核结果

从[真实异步调用记录](../serve-async-business-20261113/business.tar.gz)中取带命名空间的函数流和自定义工具流，保留原件并构造变体。
[六版 SDK 本地传输](observations.json.gz)对照 Python 同步及异步、Node 的标准与 beta 路径。
覆盖查回、流、数字位置续读、断线后查回及按键恢复 JSON 和 SSE。分别注入创建、进度和终态冲突。
新旧包各 5,520 组，旧版放行的 4,440 组冲突均在确认前停止，1,080 组合法对照保持原行为。
新包另跑[前一组](../serve-response-action-refusal-20261220/observations.json.gz)的 4,440 项，动作、读数、终态和游标均保持一致。

首轮 Python 和 Node 各有一个参数测试提前被声明冲突拦截。对齐初始回显后保留原参数拒绝及替换检查，并单独核对首帧拒绝。
[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1010#pullrequestreview-6429174033)在未交付版本 `15f5072fa` 发现手动认领缺少检查。
两种入口现共用同一判断。缺失或冲突时不认领、不读取，随后正常交接只读一次。
原生函数需有布尔 `strict` 和参数对象，显式空异步与延迟标志均拒绝。
原始请求落盘后键的顺序可能变化，仅允许隐式生成的 `required` 列表调整顺序。按字段名完整比对，保留其他数组顺序。
两端单元覆盖前两帧后从位置 1 接续、嵌套结构、重复和缺失成员、混合声明及字面数据被更改等情况。
Python 读取器 295 项、项目查询 76 项和 Node 两套合计 297 项通过。四版异步 Python 和两版 Node 项目查询输出与[已有合同](../serve-project-async-20261220/contracts.json.gz)一致。
未向运行服务发请求，未改变持久格式或启动模型。

```bash
python3 -IB docs/evidence/serve-response-tools-echo-20261220/verify.py
python3 -IB tools/ci/selected_unit.py tools/serve_responses/test_stream_client.py
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
node --test tools/serve_responses/test_stream_client.mjs tools/examples/js/test_response_project_receipt.mjs
```

首条命令离线核验。重新采集时追加工作目录和 SDK 路径表。工作目录提供新旧包 `new.tar.gz`、`old.tar.gz` 及对应解包目录 `new/`、`old/`。
