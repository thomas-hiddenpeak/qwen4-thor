# 核对历史页中的检索结果、来源与解释器输出

[主单 #1199](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1199) · [字段选择](../../SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择) · [客户端与合同摘要](helpers.json)

L1，基线 `83258fbdd9d0`。适用于同一提交的完整源码。未改变服务端、存储、独立 Chat 与 Responses 客户端或登记双包。

## 触发和修复

旧版会接受只有外层对象的网页来源、缺少正文的日志及类型错误的文件结果。保存进度后，应用可能错过恢复机会。
[生成器](../../../tools/serve_responses/receipt_shapes.py)复用公开历史合同，比较两个入口并编译五组字段。
Python 和 Node 按所选投影核对查询、命中项、动作、网页结果和解释器输出，末项异常也拒绝整页。
保留文件结果中可省略的字段和自定义属性。只给有整数合同的字段做精确整数检查。
维度保留有符号安全整数和可空语义。不会验证网址的可用性，读取成功也不能确认一次写入或授权执行。

## 检查

1. 复用[原生历史](../serve-history-selectors-20261221/native.json.gz)的 16 种相关选择组合，派生合法变体和反例。
   入口覆盖普通和 beta 输入页、多代理选项、会话分页及单项。游标夹具初次使用旧消息形态，被现有检查拒绝，改用真实字段齐全的检索项。
   项目校验器、JSON Schema 和独立 OpenAPI 合同各核对 347 例，均为 243 例合法、104 例错误。
2. [驱动](verify.py)复用三个历史探针。四版 Python 的同步和异步、两版 Node，使用内存传输模拟密钥和适用的工作负载身份。
   每个版本、身份和入口各发一次 GET，逐次核对选择字段、路径、重试计数与原游标。
   [旧版](before.json.gz)误收 1,872 次，[新版](after.json.gz)均拒绝，4,374 次合法读取无差异。
   计数包含同一输入在不同 SDK 和身份下的重复观测。没有联系外部服务。
3. [上轮分段读取](../serve-history-content-parts-20261221/README.md)重放 4,320 次，2,196 次返回、2,124 次停止，与原记录相同。
   另测末条失败、同名属性、分数、数字舍入和溢出、孤立代理项以及生成器检测两侧合同偏离。

## 复核和回退

在完整检出运行 `python3 -IB docs/evidence/serve-history-tool-members-20261221/verify.py`。
用已有 Schema 环境加 `--contracts` 对照三份合同。用 `--sdk` 提供[SDK 路径映射](../serve-chat-turn-handoff-20261221/README.md#复核)
可重放当前源码。另用 `--before` 指向基线的 `tools/serve_responses` 目录可重放旧版。
生成表用 `python3 -IB tools/serve_responses/receipt_shapes.py --check` 复核。
回退时保留原始页面与已确认的游标，对照原合同检查成员。不要根据不完整的页面开始下一页或重新执行工具。
