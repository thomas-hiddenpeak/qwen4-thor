# 发送 Chat 前核对严格工具参数和回答结构

2026-12-17，A01、A04、A05、A12 和 Q02 的 L1 合同修复。在同一提交使用[请求声明](../../serve-chat-request-v1.schema.json)和[配套校验器](../../../tools/serve_protocol/check_contract.py)。本次没有更改推理、服务端规划器、独立客户端或登记的 rev792。原生服务仍会检查实际后端、语法编译、资源、最终输出与工具执行许可。

## 使用

例如以下函数的 `location` 没有列入 `required`，严格模式下会在发送前拒绝。把必填项改成 `["location"]` 即可通过本项检查。要允许空值，可为字段声明包含 `null` 的类型。

```python
from tools.serve_protocol.check_contract import load_validators

parameters = dict(type="object", properties={"location": {"type": "string"}},
                  required=[], additionalProperties=False)
function = dict(name="weather", strict=True, parameters=parameters)
body = dict(messages=[dict(role="user", content="查天气")],
            tools=[dict(type="function", function=function)])
chat = load_validators()["chat"]
assert not chat.is_valid(body)
parameters["required"] = ["location"]
chat.validate(body)
```

普通 JSON Schema 验证器会检查参与编译的严格工具参数形状。`x-q4t-generation-schema` 由配套校验器执行，核对各自的局部引用、有效根、可递归结构、嵌套层数、字段覆盖、枚举和长度关系。回答的 `json_schema` 也走这些检查。非严格回答可以省略部分必填项，列出的字段仍须存在。非严格函数可能使用完成后校验的开放参数，不能套用严格生成约束。

`tool_choice="none"`、旧式 `function_call="none"` 或空的自动白名单会跳过参数编译。非空白名单在筛选前编译，未被选中的严格函数仍须合法。历史调用与本轮声明分开处理。按键查询创建回执也要满足原请求合同，预检不允许查询标志。

## 结果与复核

- [原生规划器对照](observations.json.gz)复用[已核验的 CPU 程序](../serve-candidate-inputs-20261217/probe-build.json)，重新核对全部 1156 份输入、链接库和探针哈希。270 条 Chat 和预检请求中，90 条应接受，180 条应拒绝。旧版误收 164 条，误拒 2 条，后者为带 `anyOf` 兄弟约束且引用到对象的根。修复后四种 Chat 声明和两种预检入口总计 810 次判定全部一致。另对 135 份回执原请求做 405 次检查。
- 5,000 个属性、1,000 个枚举值、120,000 个受限字符及超过 250 项时 15,000 个枚举字符分别测试上限与超出一项。首轮边界命令的外层状态异常，保留[原始判定](observations.json.gz)中的 `bounds` 和实际[日志](bounds.log)。以相同输入哈希和原生判定独立运行[公开 OpenAPI 入口](profile_limits.py)，8 项全部吻合，退出码为 0。
- [嵌套消息](matrix.py)另有 394 条。388 条直接一致。6 条带助手音频 ID 的输入在通用探针中因未读取历史转写而无法渲染。保留初始结果，单独链接同一服务库，在[临时对象存储](audio.cpp)写入测试转写并重开。6 条同租户请求均保持原文与拒答，转写各出现一次，Chat 与预检提示一致。所有 6 次跨租户读取返回 404，未覆盖合法结果。[实际规范化输入及提示](resolved.json)。此项未合成语音。
- [100 项单测和 55 个受影响的原生合同](tests.json.gz)通过。三项由仅要求服务拒绝加强到同时要求配套校验拒绝。最初选取用例的临时脚本缺少列表文件，未调用原生程序。补齐列表后按[固定选择](selection.txt)执行。

在仓库根目录运行 `python3 -IB docs/evidence/serve-nested-chat-fields-20261217/verify.py` 离线复核。采集脚本按原工作目录保存，实际运行需要在 build 下准备原生程序和固定的 schema 环境。本次不含实机生成、重新发行或性能验收。
