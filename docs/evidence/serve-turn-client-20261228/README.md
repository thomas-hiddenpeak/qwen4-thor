# Chat 和 Responses 单轮读取器 · 8 文件独立包

[引擎 #1696](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1696) · [核对省略回执](../../SDK_METHOD_COMPATIBILITY.md#核对跨轮省略的推理条目)

从引擎 `8252ffdca5034d48aeb5cb71f2156e2b1b900e7b` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-background-client-20261228/README.md)一致。
rev798 尚不产生省略回执。仅客户端升级不会改变服务能力。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/7a7a97dce2d4c7f710da808e8243a2260efb1cbfa2b9956b100ef0bd07dd5cba/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-turn-client-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版不能校验省略记录，也无法读取 `q4t_rc5`，
使用前核对原件。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 2edaab97ea224e17c78c1ce0f4b66893dec436c5 --build
python3 -IB tools/ci/client_handoff.py --source-commit 2edaab97ea224e17c78c1ce0f4b66893dec436c5 --check build/clients/21b2f0e1a886c9f40fb9fc1a707778e746c00ddde50f705588b5e6fac8f5421e/q4t-chat-responses-handoff.tar.gz
```

## 原始回放

旧包在原请求带输出字段、回执记录无关 ID 或额外文本时仍会交付工具。两端各两项定向单测先失败再通过。
在最初 218 例对照中，每端有六个有效的前台 JSON 创建后 SSE 查回在发送前被拒绝。
按原生 GET 规则修正后补入十个单独修改增量文本的反例。独立评审另发现 MCP 审批决定与本地模板、继承历史和引用原件的边界，
两端先复现再核对有效和矛盾的回执。引擎初审又发现后台 JSON 轮询与等待子消息的遗漏。
补验了原键和已知 ID、排队和执行中状态、已知空历史与有来源的正例，另验等待中子消息与后续用户输入。
最终 Python 682 项、Node 649 项读取和工具恢复回归通过。
[跨语言断点样例](../../../tests/fixtures/responses_fields/turn_checkpoints.json)覆盖 187 和 511 字符，使用公开测试键。

[输入](cases.py)在[新旧归档回放](observations.json.gz)中各执行 228 例。Python 2.8.1、2.33.0、
3.42.1、3.55.1 分同步与异步，Node 6.34.0、7.47.0 各一种读法，共 2,280 组配对。
使用内存传输，没有新模型启动。两端逐条核对请求、工具 ID 或答案，另存结果类别、发送次数、查询参数和游标。

* 有效组 580，其中 280 使用[四条设备记录](../serve-input-transformations-20261228/http.json)
  的普通与 beta 答案或移除新字段的旧版对照。前台 JSON 创建的 60 组 GET 恢复从误拒转为成功。
* 460 组原请求带有输出字段，在进入传输前拒绝。1,240 组错误响应在交付结果前拒绝。
  其中包含改动次序、重复或外来 ID、进度与终态矛盾、字段消失和文本增量冲突。
  两类错误合计中前版误收 1,360 组，其中 400 组交出了调用对象。均未执行外部工具。
* 对只有前序响应 ID 的请求，客户端无法独立还原隐含的原始历史。只核对可见来源、格式与跨事件一致性。
  未携带回执的旧记录仍可读取。断点校验不提供工具副作用的去重保证。

[收集程序](collect.py)对每个 SDK 使用两代解包后的单轮包，另在新一代三个包上重放项目查询。
按当前回执在离线环境执行上方 verify 命令即可复核已保存结果。重采时按收集程序的目录布局准备归档和 SDK 路径，
并在项目独占租约下完成整轮。设备部署和独立工具仓按各自渠道核对。
