# Chat 嵌套消息与工具历史的字段存在性

2026-12-17，L1。以[主线提交](base.txt)在 Thor 构建 CPU 探针。比较 869 个命名场景，
按完整请求去重后共 826 个。未修改运行时和客户端，设备保持 rev792。

| 请求组 | 不同请求 | 接受 | 拒绝 |
|---|---:|---:|---:|
| 六种角色、助理推理与拒答、工具回填以及文本和拒答分段 | 616 | 115 | 501 |
| 已标识函数、自定义工具、无 ID 嵌套或扁平函数、旧式函数 | 210 | 30 | 180 |

每个请求核对独立 Chat 声明、引用式和单文件 OpenAPI 的 Chat 与预检声明，以及原生 Chat 与预检两条路径。
七处判定一致，681 个被拒请求在原生路径的错误对象也一致。声明均使用配套扩展校验器。
[逐项记录](observations.json.gz)保存每个场景的输入、别名、五个声明判定、两个原生结果和构建身份。
[输入清单](change-validation.json)绑定编译单元、实际包含的项目头文件、声明和验证逻辑。

## 客户端需要区分的输入

| 输入 | 结果与案例 |
|---|---|
| 普通助理历史的 `content` | 有显式 null 时可接受。遗漏且没有工具、拒答等内容来源时拒绝。见 `assistant-content-null` 与 `assistant-content-omit` |
| 旧式函数回填的 `content` | 字符串或显式 null 可以通过。见 `function-content-null` |
| 工具回填的 `tool_call_id` | 不可用 null 代替先前调用的 ID。见 `result-tool_call_id-null` |
| 自定义历史的 `custom.input` | 空字符串有意义。null 不能代替字符串。见 `custom-custom-input-string` 与 `custom-custom-input-null` |
| 已经回填的、带 ID 的函数历史 | 可保留曾被工具拒绝的参数原文。无 ID 的原生函数仍需对象或合法对象文本。比较 `function-function-arguments-bad-text` 与 `native-function-arguments-bad-text`。接受历史原文不授权执行工具 |

## 按需复核

从记录对应的检出根目录运行。首条核对冻结记录，第二条只查看一例。

~~~sh
python3 -IB docs/evidence/serve-nested-presence-review-20261217/verify.py
python3 -IB docs/evidence/serve-nested-presence-review-20261217/verify.py --case custom-custom-input-null
~~~

换用同一来源的本机 [CPU 探针](../../../tools/serve_protocol/build_probe.py)时，
在第二条命令末尾加 `--probe build/serve-nested-presence-review-20261217/native/contract_probe`。
测试过该单例的原生运行，输出和保存记录相同。探针读一组 JSON 行，分别走两条原生路径。
复用时先按[输入清单](change-validation.json)核对所用版本。发生变化的字段只重查受影响场景，
并保留旧判定以便差异复核。

本组没有启动模型、构建服务包或接触部署。五份声明判定与原生准入一致只证明本组兼容性。
尚未覆盖所有字段组合、真实媒体准备、分词、完整生成、运行时投影或各 SDK 对所有缺省值的序列化。
既有已验能力与总计划剩余项均保留。回退本组审计文件不会改变服务行为。
