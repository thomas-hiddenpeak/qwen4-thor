# 工具参数与结构化回答的字符串校验

2026-12-16，客户端和原生字符串合同 L1，Thor 上的持久任务接续 L2。
[独立客户端](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)可以先行升级。
[8 个文件的核验记录](readback.json)对应包 SHA-256
`aaced837be0928ffc2a0072b923dfbf4ce158fa6c6550747e0caa7da58d850b9`。
登记版本仍为 rev792。原生修复留到下一次综合发行。未启动模型、发送线上请求、修改业务账本或触发发行。

## 接入时如何使用

- Python 和 Node 的 Chat 高层调用使用发出时的声明。Responses 调用
  `read_response_resource`、`read_response_terminal`、`response_client_calls`
  及 Node 对应方法时均需传入原请求。工具名、参数、正文和已保存的流序号都要来自同一次调用。
- 例如，工具参数为 `{"at":"1900-02-29"}`，声明为 `{"type":"string","format":"date"}`。
  此时停止派发，保留最后已核实的游标，按原响应 ID 查证。不要重新提交创建请求。
  `2000-02-29` 合法。直接调用显式指定 `strict: false` 时仍由应用自行验证。
- 校验覆盖 `date`、`time`、`date-time`、`duration`、`email`、`hostname`、`ipv4`、`ipv6`、`uuid`，
  以及 `^docs/MODEL\.md$` 这类只含字面量和已识别转义的锚定模式。通用正则由原生隔离进程检查。
  客户端不访问 DNS。应用仍负责工具授权和业务规则。
- 模板或历史可以引入其他工具。对本轮明确提供的立即可用工具，按名称和命名空间保留调用方、异步标记及参数约束。
  后续 `additional_tools`、搜索结果和不透明输入按原出现顺序处理。无法看到的历史替换、已封存程序和未提交的模板声明，
  需要业务方持有实际生效的定义。遇到与显式声明冲突的回包，先核实替换来源。
- 独立包不会自动升级持久任务。若需切换任务执行器，请按[迁移步骤](../../../tools/project_tasks/README.md#双包切换前检查)先检查来源和计划。
  恢复旧应用时，使用[上一个已验包](../serve-prompt-receipt-20261216/README.md)和对应账本快照。不要强制跨版本写入。

## 验收结果

| 受影响行为 | 观察与复核 |
|---|---|
| 原生与客户端 | 439 条[固定字符串向量](../../../tests/fixtures/schema_formats/README.md)和 56 个补充正反例中，旧包的 Python 和 Node 分别放过 331 条错误工具参数和 336 条错误正文。新包对四条路径分别接受 159 条、拒绝 336 条。 |
| 边界情况 | 2,046 例覆盖 Unicode 域名、邮件转义、UTC 偏移、闰秒和长输入。最初 Python 有 1 例差异，Node 有 41 例。原生修复后 Node 仍有 40 例差异。补齐双向文字检查后四条路径各接受 734 条、拒绝 1,312 条。 |
| 原生校验 | 复用 [#708 的原生库和源码清单](../serve-grammar-step-deadline-20261216/native.json)，将本次的 `schema_idna.cpp` 单独编译并优先链接到探针。旧对象在新用例失败，修复后 13 项通过。另有 3 项检查语法子进程的令牌筛选、依赖错误和恢复。注入项首次使用不带测试选择器的生产对象失败。仅对这一项用 `Q4T_GRAMMAR_PROCESS_TESTS` 编译测试进程重验，通过。 |
| 断线恢复 | 从[已保存的工具与正文事件](../serve-prompts-business-20261110/README.md)构造 20 组一致的变体。第一版独立包在模板与显式工具并存时跳过校验，六个 SDK 版本均失败。修复后，同一输入在 4 个 Python 版本的同步、异步入口和 2 个 Node 版本完成 200 轮。每轮先拒绝错误存储查询和错误续流，原游标不变，再从正确片段恢复。100 轮只选出预期的项目工具，另 100 轮得到正文。全部使用进程内传输，无实际工具执行。 |
| 客户端回归 | Python Chat 115 项、Node Chat 123 项、Python Responses 149 项、Node Responses 140 项。Chat 文件字节在第二次打包时保持相同，复用其结果。 |
| 持久任务 | [上游来源](../serve-chat-argument-budgets-20261216/upgrade.json)及[本次接续](upgrade.json)串接 18 个文件的来源摘要。首次复核误把较早的 TLS 样本和上次升级后的运行文件当成同一版本，校验报错。改为逐段比对两个摘要，12 份业务回包复核通过。Thor 隔离 SQLite 保留已完成、工具待回填、请求结果未知和工具结果未知四种状态，无自动重试和重复工具读取。18 项迁移回归通过。 |

## 实现与复核

设备上的 libidn2 接受了从右到左的标签 `xn--0-ymc5o` 中的两类数字。
按 [RFC 5893 第 2 节](https://www.rfc-editor.org/rfc/rfc5893#section-2)，
原生校验在同一系统库完成注册检查后，用
[`idn2_to_unicode_44i`](https://www.gnu.org/software/libidn/libidn2/reference/libidn2.pdf#page=12)
在固定长度数组解码并逐标签检查。缺少所需符号时返回请求级依赖错误。没有新增系统库。
客户端使用各自的本地标准库及 [RFC 5892 上下文规则](https://www.rfc-editor.org/rfc/rfc5892#appendix-A)。
Python 使用部分 Unicode 15.1 属性表，许可在两个 Python 读取器中，生成逻辑见[属性表脚本](unicode_tables.py)。
两种语言各自保持可独立分发的文件，成对的字符串检查区域由单元测试逐字节比对。更换 Unicode 数据或系统库后需复核边界向量。
本次结论仅覆盖所列集合，未证明任意 Unicode 输入或通用正则在所有客户端等价。

运行 `python3 -IB docs/evidence/serve-reader-formats-20261216/verify.py`
可在本次提交复核[原始记录](observations.json.gz)、SDK 输入、文件身份及隔离账本。
[来源合同](change-validation.json)固定源码及依赖。验证不需要 GPU。
