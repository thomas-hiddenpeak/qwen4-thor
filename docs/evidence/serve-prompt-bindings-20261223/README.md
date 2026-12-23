# 用原登记和历史材料核对模板绑定

[#1432](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1432) 对照[登记与渲染](../../../src/server/prompt_template.cpp)、[展开与覆盖顺序](../../../src/server/prompt_registry.cpp)、[消息合同](../../../src/server/responses_item_shape.cpp)及[请求选项](../../../src/server/responses_plan.cpp)。

* [样本](cases.py)保留[项目资料查询](../serve-verified-project-title-20261223/README.md)的原材料，使用[双端适配器](../serve-prompt-catalog-tools-20261223/README.md)核对 63 组原件。父轮和续答分别覆盖多余字段、传输选项、缺失的变量与显式空值。父轮还核对未用变量、消息角色、阶段、内容和缓存边界。变量里的花括号按字面保留。续读反例保留签发时的合法父轮，检查失败后原断点不变。
* [修订前](before.json.gz)取自 `fedec3ee2ed618b8fe6c9f34daad80c41cb929ce`。6 版 SDK 共 2,520 次本地模拟，200 次带额外定义字段的材料仍交付了项目标题。单轮新用例在 Python 出现 22 处预期拒绝未发生，Node 在首个额外字段处失败。两端还复现了字符串形式的模板输入发生变化仍调用续读，以及实时覆盖掩盖原件中的错误选项。
* [修订后](after.json.gz)全部 2,040 次无效材料在查回前拒绝，480 次合法查询的结果和请求保持不变。[验证程序](verify.py)复核 3,200 次 GET、160 次只查回 POST 的路径、分页、断点、标准和 beta 选择及多代理标头。原件和审批均未被改写。
* Python 178 项、Node 168 项定向通过。中间各有一个旧用例发现合法条目引用的 `type: null` 被误拒，已按原合同恢复。普通消息仍检查类型。旧的部分记录不推断缺失的声明，绑定完整性取决于保留了哪些材料。
* 声明、变量与展开分别计量。核对输入媒体的外形与来源字段，不下载或解码。原有 JSON 数字精度限制仍在，已解析对象不能还原全部原始拼写。设备运行、模型质量及持久状态不在此次变更中。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1435#pullrequestreview-6473347952)发现登记历史的引用范围会误拒整值小数。
在一个汉字的末尾，文件引用位置 `1.0` 在 Node 通过，Python 报范围错误。
改由原有输入合同检查数字与身份，再核对位置及区间。两端接受 `1.0` 与区间 `0.0` 到 `1.0`，
拒绝布尔、分数、空区间和越界。原件不做转换，流式序号合同保持原样。

用 `python3 -IB docs/evidence/serve-prompt-bindings-20261223/verify.py` 离线核对。
持项目独占租约时可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)复放。

[八文件包](../serve-prompt-bindings-reader-20261223/README.md) · [十文件包](../serve-prompt-bindings-package-20261223/README.md) · [十六文件包](../serve-prompt-bindings-title-20261223/README.md)
