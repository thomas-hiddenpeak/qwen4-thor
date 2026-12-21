# Responses 交给业务的函数参数

[#1129](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1129) · 2026-12-21 · A07、A12、Q01 · L1
· [接入说明](../../SDK_METHOD_COMPATIBILITY.md#responses-向业务交付工具参数)
· [包身份](readback.json)

## 适用条件

使用主线源码或 [Chat 和 Responses 独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)
`b2baafc7f3805df923c0ab484e63c60f932f853987c270d1699eb452526a48e8`。八个文件中仅 Python、Node 的 Responses 读取器变化。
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
最终 Python 363 项、Node 353 项通过。一般正则仍交给服务端。离线回放未证明隐藏目录、未见步骤、远端权限或模型质量。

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
```
