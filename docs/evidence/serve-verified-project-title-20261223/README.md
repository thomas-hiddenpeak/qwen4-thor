# 按注册提示的输出格式核对项目标题

[#1383](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1383) · [应用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [八文件读取器](../serve-registered-text-reader-20261223/README.md) · [十文件续答包](../serve-registered-text-package-20261223/README.md)

## 缺口与合同

[原生展开](../../../src/server/prompt_registry.cpp)以请求的整个字段覆盖注册项。
[输出设置](../../../src/server/responses_plan.cpp)要求 text 和 format 在提供时是对象，按可见选项填默认值。
客户端过去只按原提交的显式格式检查。单独提供版本也不能让提取器使用模板格式，项目查询示例还会丢失版本和历史。
现在从提交时保留的版本取格式与详细程度，在响应、事件、按键查回、取消前检查和断点上核实。
原始请求、已选版本及模板约束分别保存，不从响应回显推断可信合同。

## 证据

* [样本](cases.py)复用[原审批和实际读取](../serve-followup-structured-20261222/README.md)及[注册版组合](../serve-followup-prompt-20261223/README.md)。
  以[两个 Git 快照](../serve-followup-structured-20261222/records.py)重建原记录并逐项对照。两版前三行一致、全文摘要不同。
  其余变体与断线为模拟。最初的历史样本在同步函数等待期间加入开发者消息，无法签发断点。改用用户消息并同步更新输入页。
  整体覆盖为纯文本时，首帧也要随之修改。未完成帧没有最终答案，只在有输出的帧中设置反例。
* [修复前](before.json.gz)取 `79c4e62d813caf9fdbdcc39443f33e2e7c9eaf2d`。23 组共 920 项。240 项显式格式对照成功。
  120 项合法继承答案、80 项拒答无法提取。360 项格式、默认值或内容不符时通用读取器仍交给应用，示例最终拒绝。
  另有 120 项快照冲突在核对文档前已因缺少格式被拒。
* [最终对照](final.json.gz)用[Python 同步和异步](client.py)、[Node](client.mjs)交叉普通、beta 和多代理标志。
  六版 SDK，78 组共 3,120 项。600 项交付，80 项保留拒答。1,480 项在通用读取和输入页核实时停止，
  120 项最后一页断线，840 项在最终提取与业务核对时停止。11,440 次 GET 和 920 次仅查回 POST。没有重复执行。
  覆盖原件、模板前序与引用、按 ID 和原键、断点、目标切换、审批替换、返回正文类型和文档版本。
* 运行 `python3 -IB docs/evidence/serve-verified-project-title-20261223/verify.py` 可离线核对。
  按项目独占租约追加 SDK 路径表可复跑。需要同一提交的项目标题示例及其客户端依赖。
  L1 采用内存传输，未联系真实账户、调用模型或变更设备。旧包不能证明继承的输出约束。
  冲突时保留签发包、原始正文与原件，可用新版按响应 ID 重新核实整笔任务。

## 显式覆盖的边界

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1386#pullrequestreview-6467281974)
发现一个可复现的误拒。模板根引用指向缺失的定义，显式请求提供另一种格式或仅指定详细程度时，
两端原先仍解析旧引用，Python 报 Invalid local response schema reference，Node 报 Invalid response schema root。
注册仍须满足外层结构，具体引用只按展开后生效的选项查找。两个读取器分别验证整体替换、继承失败、
模板结构错误和显式非对象在查回与取消前的拒绝。项目标题与读取器定向用例共 15 项通过。
重跑六版 SDK 的 3,120 项记录，与本目录 final.json.gz 逐字节相同。
