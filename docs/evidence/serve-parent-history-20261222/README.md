# 续答时核对父程序和子调用

[#1290](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1290) · A07、A08、A12、Q01 · L1。
基线 `9179665e40475e4aa3e4ebe4b0206e64ac93bc50`。[八文件独立包](readback.json) `589d1cbf91a5`，回退 [`d9892c68e1e0`](../serve-cancel-tools-20261222/README.md)。
只改 Python 和 Node 的 Responses 读取器、声明及测试。服务器、设备与存储不变。

## 为什么要保留原派发

[原生执行](../../../src/server/responses_execution.cpp)按解析后的历史[恢复程序状态](../../../src/server/responses_program.cpp)。
每个程序必须先出现，子调用和结果均属于该程序。完成需要收齐此前的结果。中断可以在结果不全时结束程序。
[续接](../../../src/server/responses_program_execution.cpp)使用已有的声明和指纹。[程序事件](../../../src/server/responses_program_output.cpp)在首次发布时就带完整子调用，随后由[关闭条目](../../../src/server/responses_output.cpp)发布参数结束事件。

旧包即使收到可核验的完整历史，仍可能把陌生程序当成不可见的前一次派发。失败、截断和取消时还可能漏查父程序的先后顺序。
本次核对已知的父 ID、子调用类型和结果归属。只传历史片段或隐含上下文时，读取器不能证明未见程序不存在。
声明、权限和原始调用参数仍需单独核对。原生服务负责验证指纹。[使用边界](../../SDK_METHOD_COMPATIBILITY.md#续答时核对程序归属)

## 对照与反例

[生成输入](cases.py)复用[登记查询](../serve-sdk-parsed-20261222/README.md)的真实请求、回填和已存回答，核对历史版本 792。
从原件派生会话、第二次调用、失败、截断和冲突等对照，仅用于读取协议。未让模型执行这些派生输入。
每包 2 种前序来源 × 3 种终态 × 16 个场景 × JSON、SSE、缺尾后同 ID 查回 3 个入口 × 10 种 SDK 运行方式。
[Python](read.py)四版均测同步和异步，[Node](read.mjs)两版。使用进程内传输，每组只创建一次。没有访问网络或启动服务。

| 预期 | [旧包](old.json.gz) | [候选](new.json.gz) |
|---|---|---|
| 1,260 组可读记录，包括已核实、未提供前序、引用、已回填、新程序、后续调用和未完成程序 | 全部可读 | 全部可读 |
| 1,620 组冲突，含先后颠倒、未知或已结束程序、缺少回填、错误子调用和跨程序回填 | 拒绝 120，漏报 1,500 | 全部拒绝 |
| 触发显式 GET | 960 | 780，已知历史本身冲突时在读取事件前失败 |

候选确认 420 个流式终态，包括失败与截断。查回结果不代替终态事件。可读记录不能自动触发回填或业务交付。
[相邻路径](regression.py)重新采集 320 项普通及 beta 程序取消和查回、820 项多阶段回答，[逐项对照](regression.json.gz)与已验包一致。

首轮把仅附结果 ID 的局部输入当成完整历史，两端各两项旧检查先报父程序缺失，掩盖原来的身份冲突。
已区分局部输入、含完整声明的请求和用户提供的完整历史，未改旧断言。
新增的重复结束反例起初复用了条目 ID，改用另一个条目 ID 后单独验证同一程序不能再次结束。
流式子调用先导补回原生的参数结束事件，排除缺帧导致的提前拒绝。首轮 Python 465 项、Node 446 项通过。

## 首审的补充反例

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1293#pullrequestreview-6453601095)发现已结束程序的子项仍可能进入待执行清单。补充 [Python](../../../tools/serve_responses/test_stream_client.py) 和 [Node](../../../tools/serve_responses/test_stream_client.mjs) 各 5 个单元测试。
在首版 `48fa61f21` 的读取器上各 5 项失败。第一次修订后 Python 470 项、Node 451 项通过，候选包重复核对上表及相邻路径，旧包未变。

- 先排除已经结束的程序子项，再返回关联的待办。单独保留其他程序、直接调用及诊断原件。
- 补齐本地 Shell、名称、命名空间、状态、输出、精简回执与[共享调用 ID](../../../src/server/responses_input.cpp)的核对。
- 已知没有活跃父时拒绝程序解释器。新程序受当前可见工具限制。旧程序的权限仍由封存声明决定。
- 同一程序已观察到的事件不能逆序。中断时补丁的首帧、完成帧和查回不能换父或改动作，允许合法续读省略前缀。
- 精简回显的首轮夹具遗漏响应所需的完成状态，补上状态才验证能按条目 ID 映射回原始回执。

## 复审的补充反例

[第二轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1293#pullrequestreview-6453691867)后两端各增 4 项，均在 `2de7215f3` 复现。
修订包 Python 474 项、Node 455 项通过。重新采集上表候选及相邻路径，原包身份与输入保持不变。

- 本地 Shell 的回填按[输入类型图](../../../src/server/contracts/openai_item_types_v1.json)和[解析器](../../../src/server/responses_item_shape.cpp)检查。允许空数组、省略状态及数字退出码，拒绝错误类型和多余行字段。
  初版反例把小数作为无效退出码，两端各一项失败。类型图 491 的 exit_code 引用节点 54，实际为 number，补上小数正例、字符串反例。[托管执行器](../../../src/server/program_worker.cpp)仍限制命令行结果和长度。
- 中断时完整发布的程序子项不能复用父 ID、历史调用或本轮调用 ID。错误查回保留原游标，直接调用仍可提供部分诊断。
- 只能由程序发起的新 MCP 动作需要可能存在的父程序。未知历史、既有审批回执单独判定。
- 已终止程序的子项不能代替结构化答案，其他活跃程序仍然可以等待工具结果。

## 从输入页恢复本地 Shell 的结果

[第三轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1293#pullrequestreview-6453754438)追到[分页助手](../../../tools/serve_responses/write_client.py)会保留小数。
新增 Python 测试从模拟的 JSON 响应调用 `read_response_input_page`，保留 `Decimal` 的退出码和长度，再将该条目和原调用按顺序交给读取器。
`bbf2c80e4` 误拒，修复后原值不变，非有限值、越界值、布尔值和直接提交的非 JSON 类型仍被拒绝。
Python 475 项通过，Node 代码与 455 项测试未变。修订包重采 SDK 矩阵和相邻回放。分页助手仍需同版本源码。

## 复核

在对应提交运行 `python3 -IB docs/evidence/serve-parent-history-20261222/verify.py`。
按[独立包复核方式](../serve-effective-settings-20261222/README.md#复核)准备 `SDK_MAP` 与 `PAIR`。后者包含两个压缩包与 `old`、`new` 两个解包目录。
离线重新[采集](collect.py)使用登记的 SDK 和 Node 24.18.0，可比较解压后的 JSON。

```bash
set -eu
d=docs/evidence/serve-parent-history-20261222
for side in old new; do
  python3 -IB "$d/collect.py" "$SDK_MAP" "$PAIR" "$side" "$PAIR/$side.json.gz"
  cmp <(gzip -dc "$PAIR/$side.json.gz") <(gzip -dc "$d/$side.json.gz")
done
python3 -IB "$d/regression.py" "$SDK_MAP" "$PAIR/new" "$PAIR/regression.json.gz"
```

回退时保留原签发包、可信的完整历史和原始响应。人工核对父子关系和已提交结果，按最后确认的位置恢复。
[第二次调用的类型化回填](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1292)仍需原始派发凭据，不能用当前同名工具替代。
