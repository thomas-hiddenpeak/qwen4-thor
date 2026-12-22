# 两轮注册提示下的工具续答

[#1368](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1368) · [用法](../../SDK_METHOD_COMPATIBILITY.md#核实两轮注册提示) · [独立包](../serve-followup-prompt-package-20261223/README.md)

保存首次选择的版本后，即使原请求没有写明版本，也要在恢复时核对。
[底层读取器](../serve-prompt-scores-20261222/README.md)已支持核对提示的版本和概率设置。
本次把父轮与续答的两份独立记录传到工具助手，并逐条核对模板消息、审批、工具结果和原输入页。
父轮先核对原请求与原版回包，再按[模板实现](../../../src/server/prompt_template.cpp)
和[追加顺序](../../../src/server/prompt_registry.cpp)对照私有展开副本。
仅使用已有的独立工具声明。应用提交、原键查回与断点绑定均保留未展开的续答请求。

## 回放与结果

复用[视频会话与项目资料](../serve-followup-resume-20261223/README.md)的业务值、原始审批和输入。
[样本构造器](cases.py)给两类原件加入模拟注册版本、概率设置及模板消息。
视频事件源为服务 SSE，文档事件由 JSON 构造。版本选择与模板组合均为客户端对照。
没有访问真实注册表、外部账户、启动模型或改变设备。

* [原助手](old.json.gz)使用 `75e4d739e89741ad3ba35d66a4921fdaf2c45fad` 的上一组 SDK 驱动，
  逐项复核 16 个输入、四种选择器、十个客户端入口，共 640 项。
  40 项显式声明函数的文档父轮与 80 项继承概率的续答被误拒。
  请求没有指定默认版本时，80 项不同版本仍被交付。其余 440 项符合预期。
* [修改后](observed.json.gz)保留上述原提交和回包，以独立版本为依据，误拒和错版本交付均为零。
  再加两轮版本、显式空值、错误候选数、变量、前序和模板页错位、审批反转、结果替换与页数不足等对照。
  六版 SDK 共 78 × 4 × 10 = 3,120 项，960 项交付，2,160 项拒绝。8,480 次 GET，680 次原键只查，
  核对请求方法、路径、选择、检查点与每页游标，未执行工具。原 1,480 项无模板回放逐项相同。
* 首次模拟给文档父轮指定了可见概率，但实录没有对应行。保留 `missing-visible-scores` 拒绝，
  合法覆盖改用显式空值。视频父轮的原投影未记录模型，组合用例补入同次续答的模型名。
  初版仅传版本，父轮仍因隐含工具历史无法匹配函数。现按原件和展开副本分别核对。
* [首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1369#pullrequestreview-6464789500)
  指出 Python 展开后的类型化变量仍指向调用方字典。在首次请求回调中修改字典，原页面被误拒、替换页被误收，
  同步与异步共四例均复现。修正后统一从未对外暴露的提交副本展开，这四例均通过。
  保留[原失败提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/3225e9ce893446253a5de51c263009f6b514d5a8)，不交付首版包。
* 这组证明只覆盖可独立核对的消息前缀、版本与概率设置。模板内工具条目及仅靠模板声明的父轮工具，
  仍须独立处理来源和顺序。多代理头仅核实传递。未据此判定全部模板语义或业务完成。

## 本机复核

`python3 -IB docs/evidence/serve-followup-prompt-20261223/verify.py` 重建输入并核对两批记录。
实际 SDK 回放在项目独占租约下追加 SDK 路径表，键为 [VERSIONS](verify.py) 列出的版本，
值为 Python 解释器或 Node 的 openai 包目录的绝对路径。旧对照由上一组的 `collect` 使用 `dict(simple(samples()))` 生成。
Python 19 项、Node 14 项定向单元通过。TypeScript 5.9.3 用
`--strict --exactOptionalPropertyTypes --module NodeNext --target ES2022 --noEmit` 核对 [contract.mts](contract.mts)。
回退时原件与已选版本同存，依赖注册提示的任务保留支持双版本的客户端。
