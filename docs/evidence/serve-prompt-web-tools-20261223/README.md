# 项目查询在注册提示中使用网页搜索

[原生声明](../../../src/server/web_search_contract.cpp)和[工具启用顺序](../../../src/server/responses_tool_catalog_history.cpp)
决定某轮可用的搜索范围。正式版和预览版按具体类型替换，选择时各自包含同系列的日期别名。
保留两个版本的登记、输入原件和审批。标题与引文仍取自独立核实的项目记录。
模拟命中使用保留域名，验证客户端读取及恢复流程，不证明在线内容、账户权限或实时搜索质量。

- [上一版](before.json.gz)在 [#1418 的最终提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/5d1c88388ddab0c2774bf0f6785205615d123ccc)
  采集，与主线 `57a21363` 的源码相同。六组合法历史经六版 SDK 共 240 次都在请求前被误拒。
- [本版](final.json.gz)共 265 组、10,600 次。覆盖父轮工具、追加目录、由原件恢复的发现结果、正式版与预览版、
  域名和位置、文本和图像、搜索与打开和页内查找、来源与结果投影、实时覆盖与审批决定。
  2,880 次正确交付。6,320 次在发送前、80 次收到首个响应时、1,320 次读到冲突页时拒绝。
  核对 24,200 次 GET 和 1,800 次仅查回 POST 的路径、标准或 beta 选择、独立多代理头、断点及分页位置。
- 本机定向通过 Python 265 项、Node 256 项。旧版仅普通消息的模板会把五个无效实时选择或覆盖交给 SDK。
  两端现均在发送前拒绝。历史筛选器中的普通小数原先未计入操作数预算。
  使用 `0.75` 及末位不同的精确小数，核对 64 KiB 筛选器和含小数的 256 KiB 登记刚好到限与超出一个字节。
  字节数按保留的数字或对应 SDK 序列化计算，不能从已舍入值反推原始请求的数字拼写。
- 执行 `python3 -IB docs/evidence/serve-prompt-web-tools-20261223/verify.py` 离线核对。
  项目独占租约内可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)重放。

[八文件单轮包](../serve-prompt-web-tools-reader-20261223/README.md) · [十文件续答包](../serve-prompt-web-tools-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-web-tools-title-20261223/README.md)

## 图片和来源核对

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1420#pullrequestreview-6471880380)指出客户端没有对图片地址套用相同的域名限制。
[原生执行](../../../src/server/web_execution.cpp)会过滤图片、限定来源页数并跳过纯图片搜索中没有图片的页面。
[结果投影](../../../src/server/responses_web_context.cpp)按来源页顺序保留每页图片。
[原提交 34f1d8a7 的对照](first-review.json.gz)保留 28 组、1,120 次误收，涵盖禁止域、外部域、遗漏或重复的来源、
结果交叉或倒序、隐藏来源后的超量页面以及单页操作出现多个来源。修复后这批均在查回前拒绝，计入总数。
新增 400 次正常对照覆盖图文混合、重定向、单独隐藏来源或结果、同一页连续多图。单元回归还保留了原来的域外图片地址作为反例，
不能用分别许可页面和图片的两份声明拼出授权。
