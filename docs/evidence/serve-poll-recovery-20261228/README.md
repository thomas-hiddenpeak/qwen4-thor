# Chat 和 Responses 单轮读取器 · 8 文件独立包

[引擎 #1704](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1704) · [轮询接续](../../SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)

从引擎 `e24a95d40a8565ba53859912cfd67b11a4b3048d` 生成，更新 Python、Node 读取器和 TypeScript 声明。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-output-limit-20261228/README.md)一致。
客户端验证来自相同响应的回执，不改变服务的调度、生成和设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/1840fc20adffb62b1fc51a7271c18af529041d6f5e7c523be866df048972ba3d/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-poll-recovery-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。前版可以继续使用 `q4t_rc6`，但无法打开 `q4t_rp1`。只存响应 ID 时，
不能确认先后两次读取的模型、创建时间和实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --build
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --check build/clients/4464ece8de69ccda231c001f7caed28dfbfd23ad9b0a19a20e670f722e28be10/q4t-chat-responses-handoff.tar.gz
```

## 原始回放

[输入](cases.py)取自真实 [2h 和 8h 后台收据](../serve-background-options-20261228/README.md)及[已留存的流](../serve-tool-usage-20261228/cases.py)。
首次用原键查回排队 JSON，或用已知 ID 读取执行中快照。后者从相应流的创建帧取值。
后续覆盖原键、按 ID 查询、取消回包、续流和完整重放。取消使用已完成时的响应以核对结果归属，
没有实际发出取消。省略请求模型或预算、显式空预算及冲突回包均为离线变体。
[首轮审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1705#pullrequestreview-6528404788)后另加普通 2h 的数字与 Unicode 元数据键和 beta 8h 的小数温度变体。
原候选 `dc81f25dd` 两种情形双向查回均误拒，新版保留原有输入及新增变体的对照。

[采集程序](collect.py)在不同进程使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步接口，
以及 Node 6.34.0 和 7.47.0。SDK 使用内存传输。每步只有一次请求。未调用在线服务、运行模型或执行实际工具。

* [42 个签发输入](observations.json.gz)在 10 条路径上产生 420 份记录。同一输入的记录逐字节一致。
  Python 从 Node 7.47.0 的结果恢复，Node 从 Python 3.55.1 同步结果恢复。
  示例密钥只用于公开测试数据，不能用于业务。
* 402 个后续输入分别走同样 10 条路径，比较原先仅凭 ID 的流程与携带轮询断点的流程。
  1,260 组合法结果一致，含 360 组函数或自定义工具调用及 900 组答案。
  2,760 组修改后的结果原本会交付，携带断点后全部拒绝，含 480 组工具调用、2,280 组答案。
  复核请求数、普通或 beta 选择器、终态与游标。错误不能触发额外读取、重建或工具派发。
* Python 697 项、Node 662 项读取及工具恢复测试通过。包含各四项专项检查，覆盖签发与恢复、
  错误范围、选择器与请求、稀疏进度、取消和流式游标冲突。TypeScript 5.9.3 检查入口如下。

```bash
tsc --strict --noEmit --module NodeNext --target ES2022 docs/evidence/serve-poll-recovery-20261228/poll.mts
```

重采须持有项目独占租约，首个参数为按 `reader/old`、`reader/new`、`followup/new`、`title/new` 展开已验证包的目录，
第二个参数为将 `python-版本号` 映射到解释器、`node-版本号` 映射到 SDK 包目录的 JSON 文件。复核留存记录无需 SDK。
