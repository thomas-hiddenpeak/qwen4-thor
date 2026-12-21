# Responses 交给业务的函数参数

[#1129](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1129) · 2026-12-21 · A07、A12、Q01 · L1
· [接入说明](../../SDK_METHOD_COMPATIBILITY.md#responses-向业务交付工具参数)
· [包身份](readback.json)

## 适用条件

使用主线源码或 [Chat 和 Responses 独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)
`d9fef1cfb2445ca312aeeafa2cdb1808a0362f5aff92bc317a0892270d8ea42f`。八个文件中仅 Python、Node 的 Responses 读取器变化。
回退包 `f954a6e6cc64d88914bf491ed78ff16cb01cf3f1eceaffded43b0c287d0aa2da` 和 rev794 随包版本需要业务在执行前另查显式非严格参数。
已有游标、操作键与业务确认记录继续使用原读端，避免重复派发。未改推理、持久对象、接入策略或设备包。

## 对照如何判定

在 Thor 上核验与[前一阶段](../serve-response-parameter-selection-20261221/README.md)相同的
[1,157 项来源](../serve-mcp-mixed-resume-20261221/sources.json.gz)、引擎和 14 个链接库。
[主对照](probe.cpp)通过 `ParseResponsesEnvelope` 和 `PrepareResponsesGeneration` 取得原生约束和当前模型工具。
约束生效时，对构造的完整对象运行 `OutputSchemaGraph`，必要时走原生开放参数图。
[边界对照](extra.cpp)还按[继续生成的逻辑](../../../src/server/responses_file_search_execution.cpp)
显式设置预算已耗尽的状态，放开已经满足的 `required`。
这是规划与取值对照，未启动工作进程运行工具、生成模型输出或访问在线服务。
首次选择补验链接目标时误选了需要启动参数的文件夹具，退出码 255，零条输出。修正入口并核对[补验来源](host-link.json)后才记录数据。

| [原生记录](native.json.gz) | 请求数 | 应放行 | 应拒绝 | 旧包误收 | 旧包误拒 |
|---|---:|---:|---:|---:|---:|
| [显式非严格函数、选择和同轮工具](cases.py) | 296 | 198 | 98 | 98 | 0 |
| [程序预算和隐式默认值](edges.py) | 96 | 58 | 38 | 34 | 24 |

两组共 392 条，普通和多代理选择器各半。原生判定以约束生效和参数值为准。
[旧包](previous.json.gz)和[候选](verified.json.gz)分别在独立目录读取。
第一组逐条检查 JSON、完整流与只剩终态的续流，第二组检查续流。每个版本两种语言共 1,968 项。
额外保留[中间候选](intermediate.json.gz)在 68 条边界中误拒的 14 条，原因包括同轮其他函数的枚举、数值或标注无效，无法推断严格模式。
最终候选的两组均与原生对照一致。

## 客户端与业务

四个 Python SDK（2.8.1、2.33.0、3.42.1、3.55.1）各测同步和异步，
两个 Node SDK（6.34.0、7.47.0）各测异步。使用 SDK 自带的反序列化和内存传输，核对方法、查询、原键查回、工具参数和游标。
从主对照选择 11 种请求，每种包含有无必填字段、普通与 beta 查询。两种选择器的含义见[手册](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。

| 每个版本的入口 | 合法 | 非法 | 对非法回包的检查 |
|---|---:|---:|---|
| 按 ID 取得 JSON | 260 | 180 | 不交付函数 |
| 按 ID 取完整流 | 260 | 180 | 游标保留在序号 1 |
| 断点续流 | 260 | 180 | 已确认序号 5 保持原状 |
| 清洁断流后查询 | 260 | 180 | 只查原 ID，游标仍为 1 |
| 按原键查 JSON | 260 | 180 | 仅查回，不再次创建 |
| 按原键查流 | 260 | 180 | 未交付非法调用 |

旧包交付了全部 2,640 次，候选拦住 1,080 次且保留 1,560 次。
另用[原生项目查询记录](../serve-program-choice-20261216/http.json.gz)回放 20 次程序子调用和回填，
60 次结构化答案读取与续读。记录里的 792 是当时的版本号，不代表当前安装版本。

[首次失败与单元结果](units.json)保留两套原测试的预期冲突。
程序工具本身启用约束，程序耗尽退出后的下一步才可能恢复普通提示。
新增历史用例一度漏填回包中的 `previous_response_id`，补齐后再检查缺失与可证实的历史。
最终 Python 367 项、Node 357 项通过。一般正则仍交给服务端。离线回放未证明隐藏目录、未见步骤、远端权限或模型质量。

## 独立审查后的补验

[首版评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1130#pullrequestreview-6433806541)发现，已计费的工具可能与直接调用处在同一次生成中。
[继续条件](../../../src/server/chat_generation.cpp)要求本轮调用全部由原生工具完成且没有客户端等待。
[搜索结果](../../../src/server/responses_tool_search_output.cpp)在调用之后发布。
对等待客户端、搜索或程序尚未返回、先直接调用再搜索等可区分情况，读取器保留同批约束，整轮预算照常累计。
单独出现的已完成文件搜索无法证明生成分界，保留已完成步骤可续答的解释。

[补验输入](boundary.py)以同一原生规划器检查 64 个起始或续步请求，允许 40 个、拒绝 24 个。
另核对字段省略、元组、共享对象、无类型联合、数组索引和同名对象键。
[补验记录](review.json.gz)保留首版候选 `b2baafc7f380` 和修正版的 JSON 与断点读取各 256 次。
首版 Python 误收 24 次、误拒 36 次，Node 误收 24 次、误拒 44 次。修正版均与原生对照一致。
六版 SDK 按上表六种入口分别回放同批客户端搜索和直接函数。首版接受 240 次，修正版放行 120 次且拦截其余 120 次。
失败时整流停在 1，续流停在 7，成功可确认到 8。首次回放脚本错误地读取首个搜索项作为函数参数，
修正为读取最后的函数项后，新旧两包原有回放结果逐字节一致。以上均为离线对照。

## 事件顺序与注册提示

[第二轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1130#pullrequestreview-6433846149)发现，函数参数的首个增量可能早于文件搜索或 MCP 完成。
完整流、从参数增量续流和断流查回都保留所见顺序。JSON 或只含终态的续流仍缺少此前的顺序。
注册提示使用[模板合并顺序](../../../src/server/prompt_registry.cpp)中当前输入的追加声明，按可见选项收紧本地约束，不从回包读入工具权限。
[48 次原生准备](ordering.py)以展开后的请求及显式续步状态运行，允许 32 个，拒绝 16 个。未调用线上提示注册服务。

[六版 SDK 回放](ordering.json.gz)对第二版 `7cd56b397f7f` 和修正版各读 1,760 次。
修正版保留 1,160 次合法交付，阻止 600 次错误交付。文件搜索和 MCP 覆盖整流、从首个参数增量开始的续流及此处断流查回。
注册提示还覆盖按 ID 取 JSON。完整流被拒时游标保持 1，续流保持传入的已确认序号。查回仅查询原 ID。
第一轮补验在最终独立包上再次运行，结果未变。

## 连续续流的全部截点

[第三轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1130#pullrequestreview-6433892839)将断点后移一个增量，复现函数开始时间误判。
[输出侧](../../../src/server/responses_output.cpp)先发布调用开始，[按序重放](../../../src/server/responses_api.cpp)和客户端连续性检查保证余流不缺号。
已看见函数片段或结束、却未看见开始，可以断定调用先于本段余流。

[逐截点记录](cuts.json.gz)复用以上 16 条文件与 MCP 组合。
在终态前每个序号之后分别读到终态或省去终态按原 ID 查回，包含仅剩尾帧和空余流。
六版 SDK 对第三版 `df1be8a1053f` 与最终版各 3,680 次。最终版保留 2,760 次合法读取。
有顺序依据的非法组合从拦住 440 次增加到 680 次。另有 240 次已错过托管完成，无法仅从余流确认同批。
它们依旧会交付，未记为合法。若业务要求分辨，应先验证完整事件记录，无法核实时暂缓派发。
拒绝时游标只保留原序号或已确认的进度事件，查回从未重新创建响应。

## 复核

在仓库根目录使用 Python 3.12。第一条只需仓库文件。
若要重新回放，分别用已验证的包解出 `root`，`sdk` 指向六个 SDK 的本机路径映射。
映射以 `python-版本` 或 `node-版本` 为键，值分别为 Python 解释器和 Node 的 openai 包目录。
输出写入独立的空目录。

```bash
d=docs/evidence/serve-constrained-function-arguments-20261221
python3 -IB "$d/verify.py"
out=$(mktemp -d .q4t-work/argument-check.XXXXXX)
python3 -IB "$d/direct.py" "$root" "$out/direct.json"
python3 -IB "$d/run.py" "$root" "$sdk" "$out/sdk.json"
python3 -IB "$d/run.py" "$root" "$sdk" "$out/project.json" --project
python3 -IB "$d/direct.py" "$root" "$out/direct-review.json" --review
python3 -IB "$d/run.py" "$root" "$sdk" "$out/sdk-review.json" --review
python3 -IB "$d/run.py" "$root" "$sdk" "$out/sdk-order.json" --order
python3 -IB "$d/run.py" "$root" "$sdk" "$out/sdk-cuts.json" --cuts
```
