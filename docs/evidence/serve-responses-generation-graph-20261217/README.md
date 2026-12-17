# Responses 结构化输出与工具选择的发送前检查

2026-12-17，A04、A05、A07、A12 和 Q02 的 L1 修复。使用同一提交的[应用声明](../../serve-application-v1.schema.json)、[独立 OpenAPI](../../serve-openapi-bundle-v1.json)和[配套校验器](../../../tools/serve_protocol/check_contract.py)。只改请求声明、离线校验和检查规则，设备仍登记 rev792。

## 使用

在仓库根目录使用[固定的校验依赖](../../../tools/serve_protocol/requirements-schema.txt)运行以下示例。多个命名空间下有同名函数时，用限定名选择。

```python
from tools.serve_protocol.check_contract import load_validators

routes = load_validators()
fn = dict(type="function", name="read")
groups = [dict(type="namespace", name=k, description="文档", tools=[fn])
          for k in ("project", "archive")]
request = dict(input="查询版本", tools=groups, tool_choice=fn)
for endpoint in ("responses", "input_tokens"):
    assert not routes[endpoint].is_valid(request)
    routes[endpoint].validate(dict(request, tool_choice=dict(fn, name="project.read")))
```

- `responses` 对应 `POST /v1/responses`，`input_tokens` 对应 `POST /v1/responses/input_tokens`。这两个入口核对合并的请求类型。使用多代理字段还需协商 `responses_multi_agent=v1`。计数允许 `text` 和 `tools` 为 null，不接收 `prompt` 或 `q4t_replay_only`。创建回执查询另需原 `Idempotency-Key`、原请求与支持回执的入口和引擎。
- `text.format.type=json_schema` 要求最终根为对象。配套扩展核对局部引用、嵌套和累计预算。函数显式设置 `strict=true` 时，所有属性都应列入 `required`，即使禁用、延迟加载或置于白名单之外。省略或传入 null 可由原生端补齐参数并尝试推断严格模式。`output_schema` 约束工具结果，有单独的语义和执行进程。
- 内联函数和自定义工具在各自命名空间内不能重名。选择时按类型查找，先查全局精确名，再查限定名，最后查唯一的裸名。配套校验器会拒绝同一工具以不同名称重复进入白名单。框架可为命名空间内的中文名映射内部名称。
- 普通 JSON Schema 工具会忽略 `x-q4t-generation-schema` 和 `x-q4t-response-tools` 等扩展。已有会话、注册模板、搜索结果和内建工具可能影响可用目录，须在原生端解析。涉及非空参数的隐式严格推断、结果校验、语法编译、权限与执行仍由服务端裁定。验证通过不能保证资源可用或模型生成成功。

## 核验结果

在 [d110b42d3](base.txt) 对应的 Thor 主机运行 CPU 请求准备路径，使用隔离对象目录。创建调用 `ResponsesExecution::Prepare`，计数调用 `PrepareResponsesTokenCount`。两份探针核对同一组 1,156 项源文件与 14 个库。没有执行生成、实际分词、HTTP 或 GPU 测试。

| 覆盖 | 案例 | 原生接受 / 拒绝 | 旧误收 / 误拒 | 修订后对照 |
|---|---:|---:|---:|---:|
| 41 种参数图和回答图、25 种作用范围，分别检查创建和计数的普通与多代理入口 | 428 | 164 / 264 | 252 / 8 | 应用定义、两种 OpenAPI 的联合类型和对应选择器共 2,140 次一致 |
| 名称、调用方、命名空间、选择器与边界 | 148 | 68 / 80 | 42 / 34 | 普通请求经原生准备，普通和多代理两份声明共 296 次一致 |

两组都包含了显式严格参数为 null 的创建与计数。按操作、协议和请求内容去重后共 574 个输入，旧版误收 294 个、误拒 42 个。另做 864 次回执标记对照，检查创建保留原有准入、计数拒绝该标记。应用图新增 7 个定义，只改动既有创建和计数的 4 个请求根，其他 4,867 个定义内容相同。

保留三次失败。第一版探针未分派工具结果校验进程，4 个合法的 `output_schema` 案例得到 503。首次补验脚本有语法错误，未进入原生调用。补上入口、修正脚本并逐项比对输入哈希后，仅复查这 4 项，均通过。新测试误把 `prompt` 当作计数参数，按原生字段清单和 SDK 图拆分正反断言，重验受影响套件。最终 109 项单测和两份生成文件检查通过。空白名单得到的原生错误码 `invalid_mcp_binding` 已如实保留，本轮只判定准入。

[观测和首次失败记录](observations.json.gz)与[原始驱动](drivers.json.gz)均为压缩 JSON。前者包括输入摘要、准备结果、修订前后判定和单测日志，后者包含本机构建和比较步骤。构建步骤依赖保留的本机产物。使用以下命令直接复核归档，无需重新构建。

```bash
python3 -IB docs/evidence/serve-responses-generation-graph-20261217/verify.py
```
