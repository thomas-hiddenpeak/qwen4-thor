# 用同租户的原件核对缺少调用号的已存函数结果

[#1381](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1381) · [接入步骤](../../SDK_METHOD_COMPATIBILITY.md#按条目-id-核对已有的函数结果) · [八文件包](../serve-registered-target-reader-20261223/README.md) · [十文件包](../serve-result-originals-package-20261223/README.md)

## 依据与边界

[原生保存与查回](../../../src/server/responses_state.cpp)先规范化空选择条件，按显式 ID 读取当前所有者的旧条目，
补全省略或空的调用号，并比较旧原件。随后才为[待回答调用](../../../src/server/tool_result_contracts.cpp)匹配新结果。
只给客户端提供提交前独立核实过的输入页原件。客户端无法证明任意 ID 从未使用、租户授权或隐藏合同。
本次只在私有副本中核实已有结果，保留请求与检查点。调用号显式给定、无条目 ID 和整条引用继续分别处理。

## 记录

[生成样本](targets.py)复用[已结算调用](../serve-prompt-results-20261223/history.py)中真实视频的回填值和模拟后续调用。
使用[Python](../serve-prompt-references-20261223/client.py)同步和异步、
[Node](../serve-prompt-references-20261223/client.mjs)及前轮六版 SDK。
每组十个入口，交叉 beta 查询和多代理头四种选择。传输在内存中模拟，没有联系真实账户、启动模型或执行工具。

* [基线](before.json.gz)在 `0a1aded73a2abeaee157660806fd2e6ea63c03e4` 核实。按 ID 读，1,360 项漏交付，120 项显式调用号对照正常。
* [首轮](trial.json.gz)的 123 组核实父轮输入、父轮模板与续答模板。80 项本次回填的原件冲突到读完页才拒绝。
  最终把这两种冲突提前。早期同名样本 `name` 与 `absent` 重复，最终为前者增加显式完成状态，
  并加入伪造来源的反例。断点由合法凭据签发，坏凭据在签发前就会失败。
* [最终](final.json.gz)共 304 组、12,160 项。4,440 项交付。5,920 项本地拒绝，
  1,800 项读取到首个冲突页即停止。共 36,920 次 GET、2,080 次只查原键的 POST。
  核对同名候选、相邻未指明目标、声明与结果、混合引用、调用方、命名空间、条目身份、分页和断点。
  原件缺少、替换或重复不能据唯一候选、回显或后续页补造。

`python3 -IB docs/evidence/serve-result-originals-20261223/verify.py` 离线逐项核实请求序列、返回值和拒绝位置。
在项目独占租约内追加沿用的 SDK 路径表可复跑最终组合。旧任务保留签发包与原件，冲突时先暂停自动交付。
回退或更换读取器时，按已知响应 ID 和原件重新核实。L1 记录不替代真实服务、持久状态或长稳验收。
