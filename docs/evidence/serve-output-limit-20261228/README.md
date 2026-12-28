# Chat 和 Responses 单轮读取器 · 8 文件独立包

[引擎 #1702](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1702) · [核对输出上限](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限)

从引擎 `c9cd8f7e0ea79fc1b671fd4b64a1e13b4aa8bd92` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-tool-usage-20261228/README.md)一致。
服务在受理时决定实际输出上限。此客户端改动不改变模型预算、服务运行或设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/4464ece8de69ccda231c001f7caed28dfbfd23ad9b0a19a20e670f722e28be10/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-output-limit-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。旧包不能打开 `q4t_rc6`，且原请求省略上限或传 `null` 时，
不能确认断线前后实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --build
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --check build/clients/f696a63de05be1bf1eb414da32f72d5e2ecc445162de17f5cdfa73e40845784f/q4t-chat-responses-handoff.tar.gz
```

## 原始回放

[输入](cases.py)从[此前固定记录](../serve-tool-usage-20261228/cases.py)选择普通和 beta 流，
包含跨轮省略回执、函数与自定义工具调用和结构化项目查询。旧包与新包都使用相同原件及受控变体。
一条样例中原始请求为明确上限 48，省略或显式空值两种请求为离线变体。
收到的第一份有效上限必须与后续进度和完整终态一致。用量包括可能的预处理开销，不通过总用量反推上限。

[六版 SDK 记录](observations.json.gz)按 Python 2.8.1、2.33.0、3.42.1 和 3.55.1 的同步与异步路径，
以及 Node 6.34.0、7.47.0 各一种路径，分别对照新旧包 296 例。每次只产生一条模拟 SDK 请求。

* 1,040 组有效对照结果一致，包含 520 组调用和 520 组回答。部分进度通知可省略上限。
* 1,920 组异常回复在新包中被拒绝，旧包会交付 960 组调用和 960 组回答。
  包括进度上限变化、终态上限变化或丢失、完整回放从首帧就换了上限。
  续读与完整回放从保存过的检查点开始，拒绝或重放均核对旧位置没有被覆盖。
* 以上不涉及在线推理、实际执行工具或供应商计费。Python 693 项和 Node 658 项读取与工具恢复测试通过，
  包括只在已验证的同 ID 补查后记入上限、在首帧完整终态缺少指定上限时保留空游标、精确十进制整数重放及其反例。
  [最大跨语言向量](../../../tests/fixtures/responses_fields/output_limit_checkpoints.json)为 512 字符。

[采集程序](collect.py)分别从旧包、新包读取 `reader/old`、`reader/new` 以及另两套新包的 `followup/new`、`title/new`。
第一个参数为包含这些目录的工作目录，第二个参数为将上述 `python-版本号` 映射到解释器、`node-版本号` 映射到 SDK 包目录的 JSON 文件。
重新采集前按项目约定持有独占租约。复核已有[记录](verify.py)无需 SDK 或设备。
