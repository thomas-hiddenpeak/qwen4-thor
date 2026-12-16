# 提示模板的创建、追加与读回

原生 `/v1/prompts` 支持两类模板。此前应用声明会拒绝显式 `api`，也会拒绝已保存的 Realtime 版本。现在省略 `api` 时使用 Responses，显式值可选 `responses` 或 `realtime`。两类模板各自限定持久字段。Realtime 的数字输出预算为 1 到 4096，也接受 `"inf"`。登记时允许隐式会话类型和单独的前置 `input`，不允许通过模板递归选择其他模板。

工具声明不应保存非空的 MCP 凭据或容器域名密钥。检查覆盖顶层工具、`additional_tools` 和 `tool_search_output` 中的声明。每次执行时按部署要求提供凭据。不要向版本接口或日志提交实际密钥。

## 复现与使用

在仓库根目录，使用安装了 [校验依赖](../../../tools/serve_protocol/requirements-schema.txt) 的 Python 环境检查请求。已有的模板可用 `prompt_version` 校验整个版本对象。追加时改用 `prompt_append` 并传入 `expected_revision`。

```python
import json
from pathlib import Path
from tools.serve_protocol.check_contract import Validator

schema = json.loads(Path("docs/serve-application-v1.schema.json").read_bytes())
check = Validator({**schema, "$ref": "#/$defs/prompt_create"})
check.validate({"definition": {
    "api": "realtime",
    "variables": {"question": "string"},
    "request": {"input": "{{question}}", "output_modalities": ["text"],
                "max_output_tokens": 128}
}})
```

`x-q4t-prompt-variables` 只扫描模板中可替换的原始指令和输入文本。核对声明和使用、媒体位置、同条消息展开后的 1,024 段上限，空文本占一段。变量名上限为 64 个 UTF-8 字节。`x-q4t-prompt-search-history` 仅用于保存的 Responses 输入，客户端检索按调用 ID 核对，服务端检索按顺序结清。进行中结果保留待回填状态。

## L1 验收

| 对照方式 | 误拒 | 误收 |
|---|---:|---:|
| 旧版声明及原有配套校验 | 71 | 16 |
| 更新后的普通 Draft 2020-12 | 0 | 35 |
| 更新后的声明和配套校验器 | 0 | 0 |

207 组样例包含 182 份直接交给生产 `ValidateDefinition` 的模板、12 份 POST 请求体和 13 份成功回包。独立声明和 OpenAPI 内嵌声明结果一致。92 份形状合规，115 份不合规。修正前会整类拒绝显式标明 API 的模板。允许这些类型后，标准校验器仍会漏过 20 份变量或分段错误、14 份检索配对错误及 1 份超字节变量名。需要这些检查时使用上面的配套校验器。

另用原生 `HandlePromptRequest` 和隔离的对象存储执行 21 次操作。用[五份现有模板](../../../tools/serve_realtime/prompt_definitions.json)建立五版记录，重新打开后按版本读回，逐字段核对。其他租户读回为 404，旧修订追加为 409，五个非法版本号为 400。版本切换、列表、删除与删除后读取均核对。旧修订追加请求体本身合法，冲突由实时状态决定。此处的输入和成功回包已经计入上表。

复用 [Realtime 历史业务](../serve-realtime-prompt-business-review-20261120/README.md) 的六份注册表回包及 [Responses 原始记录](../serve-prompt-output-fix-20261110/fixtures/prompt-wire.jsonl) 的十四份对象和事件，全部通过。保留原 Realtime 业务的错误答案及失败结论。45 项定向测试和生成一致性检查通过。

```bash
python3 -IB docs/evidence/serve-realtime-prompt-contract-20261216/verify.py
```

[记录](records.json.gz)包括原生输出、逐项对照、构建来源及测试日志。复核使用已有记录。原生实现、设备 rev792、模型及工具执行路径均未修改。匹配真实版本、实际变量值和展开后的总字节数、租户权限及工具可执行性仍须由服务检查。没有追加 GPU 测试。
