# Responses 函数参数在创建与计数时的生效条件

[#1127](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1127) · 2026-12-21 · A07、A12 · L1 · [提交说明](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)

## 适用版本和回退

同一份显式参数在请求中省略 `strict`、填 `null` 或填 `false` 会有不同后果。
配套校验器在私有副本上按[原生归一化](../../../src/server/responses_input.cpp)尝试推断。
若另一函数需要生成约束，也要验证参与编译的非严格声明。
[发现目录](../../../src/server/responses_tool_search.cpp)还会检查被替换或尚未加载的声明。
已有会话、提示、服务端工具和隐藏输入要交给服务解析。

只交付仓库的 [tools/serve_protocol](../../../tools/serve_protocol/README.md) 和同版依赖。
回退到 `5a0c98892` 后，提交前由调用方另核对函数名、开放参数、局部引用、初始目录和追加声明。
不改设备登记、独立客户端、JSON Schema 产物或服务端。

## 验证

[335 组请求](inputs.py)分别走普通和 `responses_multi_agent=v1` 的创建、输入计数。
在 Thor 逐件核对 [1,157 项来源](../serve-mcp-mixed-resume-20261221/sources.json.gz)和 [14 个链接库](probe-link.json)，
把[原生准备程序](../serve-responses-generation-graph-20261217/recheck.cpp)链接到本次库。
在独立临时对象目录运行 `ResponsesExecution::Prepare` 或 `PrepareResponsesTokenCount`。
先做 304 组，再补 31 组禁用、延迟、发现、嵌套和替换对照。首次与补充结果都在[原始回执](observed.json.gz)。
未执行实际分词、模型生成、工具派发、网络请求、GPU 或发布切换。

| 每个选择器下的操作 | 原生允许 | 原生拒绝 | 基线误收 | 候选差异 |
|---|---:|---:|---:|---:|
| 创建 | 191 | 144 | 114 | 0 |
| 输入计数 | 194 | 141 | 115 | 0 |

两种选择器的统计相同。1,340 次准备共允许 770 次，拒绝 570 次，其中输出约束 330 次、工具发现声明 152 次、其他无效输入 88 次。
每次检查应用声明、两种 OpenAPI 的联合入口与选择器，以及两种选择器下的查回标记，共 9,380 项。
创建的查回只检查原请求形态。计数不能带查回标记。普通 JSON Schema 阅读器不执行配套扩展。
[单元测试](unit.txt)另核对原始请求无修改、不可见历史与原有工具逻辑。

## 首轮审查的两项误收

[首轮意见](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1128#pullrequestreview-6433580512)
指出固定容量失败被当作普通降级，以及内建工具会跳过直接函数校验。
在同一原生库和入口增加 [86 组对照](review_cases.py)。保留 `cdc141b85` 和修订版的[逐次判断](review.json.gz)与[修订单测](review-unit.txt)。
344 次准备中有 96 次计数或引用容量错误、24 次混合工具参数错误，首版都放行。
其余 224 次应允许，包括显式开放、普通语义失败、未启用约束和边界内输入。
修正后 2,408 项新判断和原有 9,380 项全部一致，59 项单测通过。
这些对照覆盖选定的错误顺序，不保证穷尽多重无效声明的所有组合。

## 调用方及内建工具复审

[仅程序调用和内建适配器](caller_cases.py)另覆盖 144 次准备。
`18c3f4e51` 在过滤调用方后才推断严格模式，遗漏 32 次容量错误。
程序工具、文件搜索和四种网页搜索声明还会启用约束，遗漏 24 次失效引用。
保留其余 88 次合法请求，含显式 `false`、开放参数和禁用对照。
修正后 [1,008 项判断](caller.json.gz)、[60 项单测](caller-unit.txt)通过。
三组合计 1,828 次原生准备，12,796 项公开入口判断。

## 追加工具和搜索结果

在 `82d90c02d` 上[补查目录变化](history_cases.py)，
追加或随搜索结果启用的严格适配器可使原来的非严格全局函数名失效。
320 次准备中 48 次误收，另外 272 次为合法对照，涵盖未完成搜索、禁用和非严格内建工具。
按激活顺序检查后，[2,240 项判断](history.json.gz)均吻合，[61 项单测](history-unit.txt)通过。
四组合计 2,148 次原生准备，15,036 项最终公开入口判断。

## 离线复核

在此提交的完整仓库执行。后两条需要项目既有的 [schema 环境](../../../tools/serve_protocol/requirements-schema.txt) 和新的输出路径。
重新采集只读取公开定义和本目录中的构造请求。运行原生准备时必须使用独立的临时对象目录。

```bash
d=docs/evidence/serve-response-parameter-selection-20261221
python3 -IB "$d/verify.py"
mkdir -p .q4t-work
views=$(mktemp .q4t-work/response-views.XXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/profiles.py" "$views"
review=$(mktemp .q4t-work/response-review.XXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/profiles.py" "$review" --review
callers=$(mktemp .q4t-work/response-callers.XXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/profiles.py" "$callers" --callers
activated=$(mktemp .q4t-work/response-activated.XXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/profiles.py" "$activated" --history
python3 -IB "$d/verify.py" "$views" "$review" "$callers" "$activated"
```
