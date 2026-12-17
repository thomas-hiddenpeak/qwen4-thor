# 压缩历史中的旧版 MCP 错误

2026-12-17，L1。修复[上一组](../serve-recovered-item-identity-20261217/README.md)写回执正例揭示的请求校验差异。原生运行时、独立客户端 `4a8a30dfd0f3` 和已登记设备 rev792 均未更改。

## 使用

按同一仓库提交取用[应用声明](../../serve-application-v1.schema.json)、[内嵌声明的 OpenAPI](../../serve-openapi-bundle-v1.json)和[配套校验器](../../../tools/serve_protocol/check_contract.py)。`load_validators()` 的五个入口可直接对原始 JSON 请求做检查。压缩示例使用调用方保存的原始输入。

```python
from tools.serve_protocol.check_contract import load_validators, strict_json

request = strict_json(raw_json)
load_validators()["response_compact"].validate(request)
```

- 会话创建和追加分别选 `conversation_create` 和 `conversation_items_create`。创建 Responses、计数和压缩分别选 `responses`、`input_tokens` 和 `response_compact`。
- 保留 `mcp_call.error` 的标准对象形式。只有 `status=failed` 且同一输入中稍后存在带非空密文的 `compaction` 条目时，允许旧 SDK 的字符串错误。解码后必须是有效的 MCP 错误对象。多段历史以每条错误后面是否还有压缩条目为准。校验器不改写待发正文。
- 通用 JSON Schema 工具能检查结构和同批存在的压缩条目。顺序、内嵌 JSON 重复键、对象错误类型和容量需要配套规则 `x-q4t-sealed-mcp-errors`。会话写入保留 20 条上限并考虑存储路径深度与键名字节数。运行时仍需核实租户、来源、密文真实性、全局资源和执行权限。

## 证据

[原生探针](resolve.cpp)按[链接记录生成脚本](link.py)核对 1,156 份服务端输入和库摘要。使用[既有服务器库](../serve-dense-object-reply-20261217/README.md)直接调用 `ResponsesState::ResolveItems`，普通和多代理各 49 次。会话创建和追加共 98 个判定，复用[磁盘驱动](../serve-invocation-type-20261217/README.md)和上一组已保存的 1 个相同查询。真实落盘 36 个成功、56 个 400、6 个 413。结果记录保留了原始失败和两次探针收集脚本未覆盖的边界。已有 [C++ 续传约束](../../../tests/server_responses_compaction_test.cpp)保持不变。

| 核对范围 | 结果 |
|---|---|
| [49 组输入](corpus.py)对应的 8 个请求声明 | 392 次与原生相应输入阶段一致，修复 126 次误收和 28 次误拒 |
| [打包声明与外部压缩入口](bundle.py) | 5 × 49 加 49 共 294 次一致。另 48 个旧样本与先前原生结果一致 |
| 直接受影响的检查 | 105 项自动选择、4 项指定应用合同通过。保留首次隔离解释器未加载仓库模块的失败输出 |
| 资源与执行边界 | 普通解析可接受的 21 条历史、深层内容和长键可能超过会话预算。检查使用合成密文，只验证输入解析和会话存档，没有执行工具或发起生成 |

运行 `python3 -IB docs/evidence/serve-sealed-mcp-input-20261217/verify.py` 可[复核](verify.py)压缩保存的[原始判定、构建摘要和测试日志](observations.json.gz)。本组未启动 GPU 模型或变更服务，后续随包检查并入综合发行。
