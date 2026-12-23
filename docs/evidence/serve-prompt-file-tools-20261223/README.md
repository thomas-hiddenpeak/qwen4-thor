# 文件检索与项目标题续答

[#1415](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1415) · [操作说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的文件检索) · [L1 回执](change-validation.json)

项目查询同时保留文件检索、客户端函数和独立审批。原续答器按函数名检查注册声明，拒绝了没有函数名的 `file_search`。
现在两端先按[检索定义](../../../src/server/responses_file_search.cpp)和[过滤条件](../../../src/server/vector_search_plan.cpp)核对版本原件。
[激活顺序](../../../src/server/responses_tool_catalog_history.cpp)决定检索结果受哪组限制。显式覆盖不能修复不合法的登记。
顶层比较省略运算符时，按等于判断。保留原文，不改写登记或查回正文。

[用例](cases.py)从[已保留的项目记录](../serve-verified-project-title-20261223/README.md)派生。
登记版本、搜索配置和检索命中为合成输入，模型文档文本、函数结果、审批、明确决定及最终标题与引文取自原记录。
父轮按请求决定是否展示结果，后续轮的输入页保留查询和调用位置，结果隐藏。
覆盖父轮、续答轮、开发者追加替换和以原件引用的搜索结果。每组走六版 SDK 的同步、异步和 Node 入口，
分别核对标准、beta 和多代理头，使用按 ID 读取、仅按键查回及断点续读。
模拟传输不访问资料库、外部 MCP 或模型，不能据此确认隐藏结果、真实命中来源或账户权限。

- [前版](before.json.gz)取自主线 `81789289bdcf899df6cf3adb9acdb363e282925f`。六组有效输入的 240 次操作均在发送前被拒。
  早期草稿误将父轮可见结果带入默认隐藏的输入页，已用正确页重新采集前版对照。泄露结果的页保留为反例。
- [本版](final.json.gz)共 209 组、8,360 次，交付 1,920 次，发送前拒绝 5,040 次，首个响应拒绝 80 次，
  对应输入页拒绝 1,320 次。核对 17,960 次 GET、1,320 次仅查回 POST 的路径、分页位置、选择头和断点。
  反例覆盖错误声明、选择器、缺失原件、未完成搜索、过期目录、错误资料库回显、命中不合过滤条件、
  分数或数量越界、可见性不符、审批变更。资料库原件与续答回显冲突只能在首次读取响应时判定。
- 本机定向回归 Python 252 项、Node 245 项。包括 16 个资料库、标识符 128 字符、选择展开 128 项、
  非负混合检索权重、默认比较与实时覆盖。设备登记保留 rev794。
- 运行 `python3 -IB docs/evidence/serve-prompt-file-tools-20261223/verify.py` 离线核对摘要和结果。
  项目独占租约内可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)重放。

[八文件单轮包](../serve-prompt-file-tools-reader-20261223/README.md) · [十文件续答包](../serve-prompt-file-tools-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-file-tools-title-20261223/README.md)

## 首轮评审后的复核

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1418#pullrequestreview-6471626743)
发现覆盖后的工具约束、完整空历史和精确小数在恢复时可能失真。
[首轮对照](first-review.json.gz) 保留 `e74557e5` 的 480 次结果。
资料库 ID 重复、混合权重均为零、错误选择与无效续答覆盖共 320 次错误交付，另 160 次原本即拒绝。
修复后 480 次均在发送前拒绝，已计入上面的总数。
定向单测另从输入页读取 `0.70000000000000001`，保留阈值和过滤条件，
仅把阈值改为 `0.7` 或 `0.70000000000000002` 都须拒绝。完整历史无声明与历史缺失分别验证。

[第二轮复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1418#pullrequestreview-6471733452)提出，
工具发现结果作为唯一检索来源时，Python 在实时选择校验处漏算了 `status: null`。
原提交 `fb4793f2` 仅该项误拒，Node 对照通过。两端定向用例覆盖省略、显式空值、
`completed` 和 `incomplete`。登记和实时选择都可使用前三种结果，未完成结果不能提供检索声明。
