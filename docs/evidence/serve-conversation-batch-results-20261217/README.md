# 会话批量回填和已存调用的原始约束

2026-12-17，L1。适用于发送前检查会话创建、追加，以及在 Responses 中复用已存的函数调用。使用同一提交的仓库、[校验器](../../../tools/serve_protocol/check_contract.py)、[工具历史规则](../../../tools/serve_protocol/response_tools.py)和应用声明。设备 rev792、服务端和[独立读取器](../serve-inline-output-values-20261217/README.md)均未改动。

## 如何接入

```python
from tools.serve_protocol.check_contract import load_validators, strict_json
from tools.serve_protocol.response_tools import validate_stored_results

body = strict_json(raw_json)
load_validators()["conversation_items_create"].validate(body)
resolved = validate_stored_results(
    body,
    history=prior_items,
    bindings=[(saved_call, original_output_schema)],
)
```

- 追加会话条目时选择 `conversation_items_create`。新建会话使用 `conversation_create`。Responses 创建和计数用 `responses`、`input_tokens`。一般的 JSON Schema 库会忽略 `x-q4t-conversation-tools`。
- 追加时 `prior_items` 须为同一租户同一会话完整的已确认历史，按时间正序传入。缺页或发生并发更新时不要假定历史完整。省略或传 `None` 表示未知前缀，只有确认空会话或新建会话时才传 `[]`。没有原始记录时省略 `bindings`。
- `saved_call` 是调用方保留的原始工具调用，包含条目 ID 和调用 ID。`original_output_schema` 来自调用发生时，明确未绑定才传 `None`。同一已存调用既可完整传入，也可只引用 ID。不要根据新请求中的同名工具推测旧约束，不要将本地记录放进 API 请求。
- 校验发现冲突会抛出 `jsonschema.ValidationError`。创建会话允许空正文，具体错误可能位于外层 `anyOf` 的 `context`。本地记录格式错误会抛出 `ValueError`。补充校验返回 `False` 表示需要原生服务解析状态。返回 `True` 只覆盖传入记录的可见关系。服务端始终核实真实权限、最新状态、私密约束、正则和资源限制。
- 批量提交时可以单独存档缺少原调用且带显式调用 ID 的结果。新调用的字符串回填必须满足调用时生效的函数结果约束。内容分段按消息格式校验。调用方省略 ID 时，必须能确定唯一的待处理函数。已存回执查询保持原始目标和正文，不能用今天的会话推断原写入结果。

## 验收

[判定记录](observations.json.gz)保留早期反例。复用[工具类型修复的存储探针](../serve-invocation-type-20261217/unit.json.gz)及其已验服务库，在隔离临时目录执行会话请求和准备续答。数据含前次真实项目工具的归档回放。本次未启动模型，未请求外部工具。

| [对照](check.py) | 已知上下文时的结果 | 只检查正文的边界 |
|---|---|---|
| [180 份批次](corpus.py)各创建和追加一次 | 360 次与原生一致，162 次接受、198 次拒绝 | 修正原来的 193 次误收，另 5 次需确认追加前会话为空 |
| [6 种已存状态](history.py)各追加 8 种正文 | 48 次均一致，18 次接受、30 次拒绝 | 18 次需已存历史才能识别冲突 |
| [原始调用导入](imports.py) | 54 次均一致，30 次接受、24 次拒绝 | 原来按当前声明误拒 3 次。仅凭公开 ID 无法判断之前绑定的具体值，24 次拒绝需要原始约束 |
| [程序化工具片段](programs.py) | 20 次均一致，14 次接受存档、6 次拒绝 | 有 1 次隐式调用 ID 需要知道历史。接受存档的 7 组片段全部在[实际准备续答](resume.py)时得到 400 和 `invalid_program_state`，不能获得程序权限 |

合计 482 次判定，224 次接受、258 次拒绝。所有拒绝的字段位置均与原生一致。最初对空正文分支的断言未读取内部错误，修正后又发现多次结果的错误路径有 6 次误用了 `namespace`，现已修复。还保留了样例导入重名、类型标签写错和程序片段被当作已授权调用的初次失败。

[原有配对和存档](regression.py)的 1,320 次判定保持一致。[发起时声明](../serve-inline-output-values-20261217/README.md)的 548 次新调用判定没有变化。原有 32 次项目回放含显式条目 ID，本次在保留原始调用约束的条件下复核，结果和错误路径相同。缺少原始记录时，这些显式 ID 的值检查需要交给服务端。合计回归 1,900 次。

应用、生成、历史、文件、音频与文档等定向测试共 138 项通过，含 41 条现有业务回包或事件检查。内置声明与独立 OpenAPI 文件仅增加会话两处扩展。运行 `python3 -IB docs/evidence/serve-conversation-batch-results-20261217/verify.py` 可[离线复核](verify.py)。
