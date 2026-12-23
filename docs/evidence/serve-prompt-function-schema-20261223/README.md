# 函数结果、严格参数与项目查询恢复

[#1426](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1426) 核对登记时可见的函数约束。
原生依据为 `responses_input.cpp` 中的调用声明检查、`schema_graph.cpp` 的两种用途、
`responses_tool_search.cpp` 和工具历史解析。此项不改变服务端、模型或设备版本。

* [主线对照](before.json.gz)使用 [#1427 最终提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/a9fc1a6e9d09ccb1e466e6a7490afc88a4b6ca84)，与主线 `ec3619f0` 的树相同。
  六版 SDK 共 190 组、7,600 次项目资料查询，2,920 次正常交付，另有 4,680 次在原件冲突时仍交付了项目标题。
* [用例](cases.py)包含父轮命名空间、续答全局函数、被后续同名声明覆盖的历史和中断重放。
  三组中断反例先用合法原件签发，再换入失效版本。分别核对严格与省略、推断回退、延迟和搜索声明、
  嵌套布尔规则、开放对象、局部引用、递归、无效分支、重复数值与错误范围。
* [基础组修订后](final.json.gz)沿用[同一查回驱动](../serve-prompt-catalog-tools-20261223/README.md)。
  4,680 次在请求前拒绝，2,920 次合法查回的请求和结果逐项不变。
  检查 19,040 次 GET、1,400 次只查回 POST 的方法、目标、分页、游标、标准与 beta 选择和独立多代理头。
  传输由本地夹具提供，未调用真实外部服务。
* Python 418 项、Node 341 项。新增回填对照验证字符串原有空白、禁止字段、开放字段的类型和原件不变。
  对照保留显式非严格和省略时的兼容回退，同时在存在发现历史时提前拒绝原始无效参数。

## 审查后补验

[首轮审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1429#pullrequestreview-6472779874)指出两处差异。
[补充对照](review.json.gz)使用首版 `576eb7b78478`。新增 40 组、1,600 次，640 次超限声明被接受，320 次布尔搜索规则被拒绝，其余 640 次正常。
原生在省略或显式留空严格模式时先尝试推断。图容量、引用遍历和长度计数超限时拒绝原件。
显式非严格和开放对象阻止推断时保留兼容路径。只对搜索参数接受布尔根，`false` 不允许实际调用通过。

[最终回放](final.json.gz)共 230 组、9,200 次。3,880 次合法交付，5,320 次发送前拒绝，
25,280 次 GET 和 1,880 次只查回 POST。定向 418 和 341 项重验通过，含 63 与 64 条引用、两种布尔搜索的实际调用与普通函数根类型。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1429#pullrequestreview-6472815979)补充了同时存在多个错误的反例。
原实现对缺少 `items` 且 `maxItems` 超限的数组错误地回退，对收集节点就会失败的空 `anyOf` 又错误地报超限。
两端现先收集整张图，再按原顺序检查声明。限内与越界、交换字段顺序、省略与显式空值均有定向对照。
修订后的 9,200 次回放与上一次结果逐字节一致。

[子树边界复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1429#pullrequestreview-6472870604)还发现，
当父级 `anyOf` 为空、子树先超过容量时，两个客户端都会错误回退。改用同一套递归收集流程后，
20,000 个节点仍可回退，`properties` 与 `$defs` 子树的第 20,001 个节点会先报超限。
若超限子树位于 `items`，或开放对象使默认值推断提前结束，仍保留原有回退。两端五组对照通过。

用 `python3 -IB docs/evidence/serve-prompt-function-schema-20261223/verify.py` 离线核对。
持项目独占租约时可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)复放。

[八文件单轮包](../serve-prompt-function-schema-reader-20261223/README.md) · [十文件续答包](../serve-prompt-function-schema-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-function-schema-title-20261223/README.md)
