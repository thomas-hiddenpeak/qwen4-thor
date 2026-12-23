# 封存历史与工具续答的公开页

[用法](../../SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页) · [#1440](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1440) · [十文件包](../serve-sealed-followup-package-20261223/README.md) · [项目标题包](../serve-sealed-followup-title-20261223/README.md)

`responses_state.cpp` 先在持久化历史中定位省略的函数结果编号。
`responses_execution.cpp` 只在生成历史中展开缺失前文。
`responses_api.cpp` 的输入页仍读取持久化历史，推理项默认隐藏密文。
[用例](cases.py)沿用[项目标题](../serve-verified-project-title-20261223/README.md)的实际资料，模拟封装、公开页和断线。

原版 `9044121d4` 首次准备对照时未展开直接输入中的模板变量，弃用该次结果。
[修正对照](before.json.gz)有 2,800 项。按 ID、原键两路的 800 项合法续答全部误拒。
公开页混入私有行时误交付 384 项，另 16 项 Node 因继承顺序不同而拒绝。
[更新后](after.json.gz)六版 SDK 共 3,760 项，增加原组合的 600 项断点续读及 360 项新推理与压缩组合，同时核对私有绑定。
覆盖前置压缩、推理密文、继承加推理、模板压缩和模板推理，分别组合 beta 与代理选择。
1,440 项返回正确标题，1,600 项在访问前拒绝，720 项第一页变更时停止。
核对 11,280 次 GET 和 720 次原键 POST 的路径、参数、选择及页游标。没有代执行应用工具。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1443#pullrequestreview-6474184078)后补测继承条目。
会话与上一响应中的压缩条目在各位置都要有与公开封装相符的 ID，绑定前文的推理项也要有 ID。
[复现记录](review.json.gz)中，压缩后新增加密推理时 120 项省略调用编号的续答曾在读完页面后被误拒。
允许后续推理使用独立密文后，传输逐项不变，显式和省略编号都能核对，变更的页面仍拒绝。

```sh
python3 -IB docs/evidence/serve-sealed-followup-20261223/verify.py
```

复跑 SDK 时在项目独占租约内为命令追加本地 SDK 路径表。
[Python](client.py) 与 [Node](client.mjs) 使用内存传输，检查完整提交和独立本地绑定。
客户端不负责认证密文。没有测试服务解密或执行新推理，设备登记不变。
旧包回退时保留原提交、断点签发包和独立前文，避免让旧版处理此类续答。
