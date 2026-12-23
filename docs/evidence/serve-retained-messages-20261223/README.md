# 查回工具结果前核对独立保留的历史消息

[#1436](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1436) 接续[本次实际提交的消息](../serve-submitted-messages-20261223/README.md)。
对照[引用和消息入库](../../../src/server/responses_state.cpp)、[历史重新用于推理](../../../src/server/responses_input.cpp)和[文本元数据](../../../src/server/responses_item_shape.cpp)。
原键查回旧会话写入仍有[独立的保留规则](../serve-message-append-history-20261220/README.md)。

* [用例](cases.py)基于[项目资料查询](../serve-verified-project-title-20261223/README.md)，保留原 MCP 审批、并行工具结果、分页和标题验证。
  直接输入、注册提示的追加输入和模板本身按 ID 取原件。前序响应和会话使用已核实的在先快照。
  合法图片在原件中保留 URL，在公开页中隐藏。损坏的材料与页面可以一致，这种一致性不能代替对原件的检查。
* [旧版](before.json.gz)为主线 `329a0415a168ffa71598f218c66eea2d1ff1d56c`。
  92 组共 3,680 次。1,440 次合法，480 次在来源冲突、仅有隐藏地址或状态为空时仍交付标题，另 1,760 次发出三条请求之后才拒绝。
  首次运行另遇 [Node 异常](original-error.txt)，引用消息的正文为空时退出，未生成完整结果。
* [新版](after.json.gz)为 121 组共 4,840 次。在可比组以外补查上述空正文四组及模板内部引用 25 组，共 1,160 次。
  [逐项核对](verify.py)六版 SDK，含 Python 同步、异步和 Node，标准、beta 和多代理选择组合。
  3,040 次在发送前返回协议错误，1,800 次合法查询核对标题、12,000 次 GET、600 次按键只查回 POST、分页和续读位置。
  对照组所有合法请求与响应决定保持一致。使用模拟传输，不访问外部地址、不重做审批、不加载模型。
* Python 读取器 600 项、续答 25 项，Node 读取器 576 项、续答 18 项。
  首次 Python 新用例 73 处未拒绝，另有有效图片引用被拒，Node 两组失败。
  旧断点样本补齐原生页要求的状态、标注及概率部件，保留原数值对照，缺字段另作反例。
  另复现并修复代理子消息的旧版省略概率和精确概率被误拒。覆盖封存前缀、原始引用及字符位置、重复读取和断点保持。

* [首轮审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1439#pullrequestreview-6473804641)后补充无模板等待批次、消息与压缩条目重号、概率数值范围及错误历史容器。
  两端先复现漏检，再核对引用和继承两种来源。保留独立消息、真零和最小负数值，覆盖候选概率的下溢和整数溢出。
  先前预期前序 ID 错误仍会访问一次 SDK，Python 8 个组合和 Node 1 组失败。改为断言这项本地冲突零次发送，其余轮询、审批和查回仍核对实际调用。
  封存前缀和工具续答公开页的区别续查 [#1440](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1440)。

在源码目录执行 `python3 -IB docs/evidence/serve-retained-messages-20261223/verify.py` 核对回放记录。
在项目独占租约内追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)可重放新版。
[八文件包](../serve-retained-messages-reader-20261223/README.md) · [十文件包](../serve-retained-messages-package-20261223/README.md) · [十六文件包](../serve-retained-messages-title-20261223/README.md)
