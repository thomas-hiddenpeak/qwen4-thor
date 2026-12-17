# Responses 直接函数的回填值检查

2026-12-17，L1。配套校验器在创建和输入计数前检查函数调用时有效的 `output_schema`。使用同版仓库的 [load_validators()](../../../tools/serve_protocol/check_contract.py) 及 [Responses 规则](../../../tools/serve_protocol/response_tools.py)。普通 JSON Schema 库不会执行这个扩展。

## 接入方法

```python
from tools.serve_protocol.check_contract import load_validators, strict_json

body = strict_json(raw_json)
validators = load_validators()
validators["responses"].validate(body)
```

检查计数时选择 `input_tokens` 并传入计数请求。保留实际 JSON 字符串和调用 ID。两个入口都检查普通和多代理声明。对于仅由当前请求确定的直接调用，按命名空间、名称与工具类型绑定。已完成的工具搜索和开发者追加能改变后续调用，不能改写已有调用。即使异步结果跨轮、并行结果倒序或省略了可唯一推断的调用 ID，仍使用调用时的约束。

- 有约束的字符串需为单个合法 JSON 值。空对象约束仍要求合法 JSON。重复键、损坏的 Unicode、过深嵌套或不满足约束的结果都会被拒绝。错误指向结果项的 `output`。判断布尔、枚举、区间和倍数时保留十进制精度。
- 内容分段数组沿用原有的消息格式检查。没有对应函数声明时允许普通文本。自定义工具不继承同名函数的结果约束。
- 已存会话、提示引用、历史回答、跨程序调用及其他需要外部状态的组合由服务端核实。会话记录仍可单独存档。一般正则表达式由原生工作进程判定，本地仅匹配有首尾锚点的字面模式。需要动态类型切换保护时，搭配[已修复的原生版本](../serve-invocation-type-20261217/README.md)。设备 rev792 尚未包含该服务端修复。

## 客户端和证据

[独立包](readback.json) `c34a4616bf54` 仅更新 Python 共享数值比较。独立包不含仓库的发送前校验器，使用方法见[独立客户端选择与核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。[上一版](../serve-stored-write-client-20261217/README.md)保留回退。应用传给 SDK 的选项仍需能序列化为 JSON。不要把解析后的 Python `Decimal` 对象直接传入 SDK。首次测试把它当成可序列化选项，触发了请求指纹保护。保留该错误，并分别检查精确值匹配、非法选项拒绝及常规 SDK 选项。

[逐次结果](observations.json.gz)由[离线检查](verify.py)比对正文、入口、归档及错误路径。记录包括以下范围。

| 来源 | 结果 |
|---|---|
| [137 个直接调用正文](cases.py) | 普通与多代理创建、计数共 548 次。264 次接受，284 次拒绝。修复了 71 个正文在四种模式中的误收。复用 144 次[原生判定](../serve-invocation-type-20261217/unit.json.gz)，新增 404 次 |
| [项目工具回放](business.py) | 从以前的真实 TLS 记录取出声明、调用、错误结果及修复值，组成 8 个输入。32 次原生与本地判定相同，无新工具读取 |
| [历史配对回归](regression.py) | 321 个正文、1,284 次判定及错误路径与[原记录](../serve-inline-tool-pairing-20261217/README.md)相同 |
| [客户端样例](sdk_cases.py) | 复用[模拟传输](../serve-reader-implicit-arguments-20261217/sdk.py)，4 版 Python SDK 在独立包上同步及异步读取 JSON 与 SSE。96 次模拟 GET，合法与非法各 48 次 |
| 定向测试 | 合同 28 项、读取器 207 项、受影响测试选择 32 项、文档 12 项通过 |

没有修改推理、内存、存储、恢复或已登记程序。没有启动模型。下次综合发行合并核对随包文件。
