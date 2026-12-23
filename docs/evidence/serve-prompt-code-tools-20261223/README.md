# 代码解释器与项目查询共用注册提示

对照[原生容器声明](../../../src/server/responses_python.cpp)、[调用权限](../../../src/server/responses_program.cpp)、
[工具选择](../../../src/server/responses_program_plan.cpp)和[结果投影](../../../src/server/responses_file_search_view.cpp)，
核对已保存的解释器调用、函数回填、审批及项目标题。回放只读取模拟执行记录和真实项目资料，不创建容器、不执行历史代码。
日志字段的格式及归属可核对，单独的日志不能证明程序执行正确。

- [旧版](before.json.gz)取自 [#1420 的最终提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/69a014b75defa3742aed1e776e655dd215d3ac6c)，
  对应主线 `36855ec7`。父轮、开发者追加、原件引用三种历史按 ID 和原键查回。240 次合法输入都被提前拒绝。
- 首次候选中的允许列表对照让提交使用 `auto`，回显仍为 `required`，因此触发了正确的冲突保护。
  两者一致后的[开发对照](selector-review.json.gz)暴露出 160 次误交付。原始选择清单指向未启用的操作，
  实时覆盖不能使错误的登记生效。修复后这 160 次均在发送前拒绝，另 160 次合法选择保持交付。
- [独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1422#pullrequestreview-6472103693)指出自动容器 ID 与同轮归属缺少约束。
  [修复前](auto-review.json.gz)的 1,200 次查回全部交付，包括 960 次非法 ID 或中途切换。
  现在对已知登记的解释器校验 `cntr_` ID，并让本轮直接调用复用同一自动容器。这 960 次均提前拒绝，
  另 240 次合法复用继续交付。程序子调用独立分配，新的一轮允许重新分配，固定容器仍须匹配。
- [六版 SDK 回放](final.json.gz)共 296 组、11,840 次。2,720 次交付项目标题与引文，7,360 次在发送前拒绝，
  80 次在首次回显、1,680 次在冲突输入页拒绝。核对 24,720 次 GET 和 1,840 次仅查回 POST 的路径、
  标准与 beta 选择、独立多代理头、分页和断点。对照包含自动与固定容器、空内存限制、调用权限、
  成功和失败的代码执行、日志隐藏、已变更的代码与容器、来源声明和审批原件。
- 本机 L1 通过 Python 303 项、Node 270 项。另核对 ID 和内存选项、完整空历史、错误选择、
  公开快照与实时配置分离。使用 `python3 -IB docs/evidence/serve-prompt-code-tools-20261223/verify.py` 离线核对。
  项目独占租约内可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)重放。

[八文件单轮包](../serve-prompt-code-tools-reader-20261223/README.md) · [十文件续答包](../serve-prompt-code-tools-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-code-tools-title-20261223/README.md)
