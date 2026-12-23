# 登记操作声明、程序入口与项目查询续答

[#1421](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1421) 将六类声明放在同一组 L1 合同中核对。
读取原项目资料、登记快照与合成回执。没有执行历史命令、补丁、程序或设备操作。

* [原版](before.json.gz)来自 [#1422 的复审提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/9e6d53f10b1ef37f88e938f2a96a521bd6932c88)，
  与主线 `6649fc72` 内容一致。24 组、960 次查回中，720 次合法登记提前被拒，80 次合法实时配置正常交付，
  80 次多余的程序开关被接受，80 次错误的续答声明到首次回显时才被拒绝。
* [开发对照](echo-review.json.gz)已接受六类登记并提前检查实时配置。
  父轮回显增加字段、续答回显改变容器时仍有 160 次误交付。补齐公开声明的原始顺序与字段比对后，
  这两组分别在查询前和第一次收到续答时拒绝。早期构造输入页时少算一个回执对占用的页数，已在发送前校正。
* [最终回放](final.json.gz)覆盖 235 组，六版 SDK 共 9,400 次。3,040 次交付项目标题与引文，
  4,960 次发送前拒绝、80 次首次回显拒绝、1,320 次输入页冲突拒绝。
  检查 27,720 次 GET 和 1,880 次仅查回 POST 的请求目标、标准与 beta 选择、独立多代理头、断点及分页。
  用例包含固定或自动容器、本地技能、直接或程序调用、追加或引用、同类覆盖和原始审批。
* 本机 Python 327 项、Node 303 项通过。新增完整继承历史对照在两端复现了未声明的直接调用误收。
  补齐可见历史的声明核对后，完整空历史现在拒绝该调用，缺失前缀和开发者有效追加仍可查回。
  私有配置只用于本地提交对照，不得注入公开登记、历史或回显。
* [独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1425#pullrequestreview-6472365946)在上述组合之外发现两项遗漏。
  修复前，两端均接受了不属于本轮新程序的首个自动工作区和超出单次限制的本地 shell 调用。
  Python 分项对照还复现了指定本地 shell 却没有调用、指定后多次调用以及必选且禁止并行时多次调用。
  现在按原生程序条目 ID 核对新程序的自动工作区，同时保护固定容器和直接调用。直接本地 shell 才计入客户端调用次数，
  程序子调用及托管的多步执行独立核对。未从当前轮次推测旧程序的密封配置。

用 `python3 -IB docs/evidence/serve-prompt-action-tools-20261223/verify.py` 离线核对。
持项目独占租约时，可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)重放。

[八文件单轮包](../serve-prompt-action-tools-reader-20261223/README.md) · [十文件续答包](../serve-prompt-action-tools-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-action-tools-title-20261223/README.md)
