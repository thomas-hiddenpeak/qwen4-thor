# Chat 和 Responses 单轮读取器 · 8 文件独立包

[引擎 #1698](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1698) · [核对工具用量](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对工具用量)

从引擎 `4e219a4d8f220774b83c3930713cc2f7ef668911` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-turn-client-20261228/README.md)一致。
rev798 不生成托管计费用量。缺省保持未知。客户端更新不改变服务端计费或工具执行能力。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/f696a63de05be1bf1eb414da32f72d5e2ecc445162de17f5cdfa73e40845784f/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-tool-usage-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版能读 `q4t_rc5`，但不会核对 `tool_usage`，
且会在轮询前漏检模型用量。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --build
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --check build/clients/7a7a97dce2d4c7f710da808e8243a2260efb1cbfa2b9956b100ef0bd07dd5cba/q4t-chat-responses-handoff.tar.gz
```

## 原始回放

旧包读取负搜索次数后仍交付函数调用，排队响应的模型总数错误时仍交付轮询 ID。
旧版回放也未核对工具用量被新增、移除或替换。独立审查后又复现只收到异常终态时空游标会先记录错误 ID。
现已核对首帧终态、下一次读取中断和同一游标重试。另测 Python 仅通过 `model_extra` 表达的缓存写入量和
整数值 `Decimal` 的终态重读。常规六版 SDK 在修正前后均拒绝超额缓存。
读取与工具恢复测试 Python 687 项、Node 653 项通过。原始请求不接收输出字段 `tool_usage`。

[输入](cases.py)基于[网页搜索 JSON](../serve-web-provider-20261128/responses.wire)、[离线 SSE](../serve-web-provider-20261128/responses-offline.wire)、
[排队记录](../serve-background-options-20261228/http.json)及[前版跨轮与工具用例](../serve-turn-client-20261228/cases.py)。
原响应没有托管计费字段。新增字段、执行中状态和反例均为受控变体，不能证明生成图片、接通供应商或发生计费。
Python 2.8.1、2.33.0、3.42.1、3.55.1 分同步与异步，Node 6.34.0、7.47.0 各一种读法。
在每个读取路径上对照新旧两代包各 263 例，共 [2,630 组](observations.json.gz)。全部走内存传输。

* 1,180 组有效结果保持一致，覆盖 400 组工具调用、620 组答案和 160 组轮询。
  核对普通及 beta 的请求、返回 ID、参数、可见答案或工具 ID、游标和终态。
* 150 组带输出字段的创建原件在发送前拒绝。1,300 组错误回包在交接前拒绝，包含负数、
  精度丢失、缓存越界、无效首帧及轮询总量错误。续读失败只保留已核实的前缀。
* 在这 1,450 组反例中，旧包交出工具调用 580 组、答案 630 组、轮询状态 240 组。
  没有实际执行外部工具。合法计数仅表示内部一致，不能据此验证供应商账单。

[收集程序](collect.py)对每个 SDK 使用两代解包后的单轮包，另在新一代三个包上重放项目查询。
按当前回执在离线环境执行上方 verify 命令即可复核已保存结果。重采时按收集程序的目录布局准备归档和 SDK 路径，
并在项目独占租约下完成整轮。设备部署和独立工具仓按各自渠道核对。
