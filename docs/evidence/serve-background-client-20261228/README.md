# Chat 和 Responses 单轮读取器 · 8 文件独立包

[引擎 #1692](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1692) · [核对原请求](../../SDK_METHOD_COMPATIBILITY.md#responses-后台窗口与原键查回)

从引擎 `3ec9674a1405a9a57a1c2bda7714310d2e710abf` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-client-dependencies-20261228/README.md)一致。
rev798 仍不支持提交后台窗口。客户端检查不改变服务能力。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/21b2f0e1a886c9f40fb9fc1a707778e746c00ddde50f705588b5e6fac8f5421e/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-background-client-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版不会拒绝所有非法后台选项，
使用前核对原件。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 26d69426bab95f0e3f64f536f09274df7ab43917 --build
python3 -IB tools/ci/client_handoff.py --source-commit 26d69426bab95f0e3f64f536f09274df7ab43917 --check build/clients/3acdd12a04b066ebf923f91a5c501b7e33cf5b644b5623fcd97ba23e2df637cd/q4t-chat-responses-handoff.tar.gz
```

## 原始回放

先复现前版在错误窗口、空值和不合法组合下仍会交付工具的问题。定向单测先失败后通过。
Python 675 项和 Node 642 项读取与工具恢复回归通过。按两个独立归档解包，
在内存传输中使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步 SDK，
以及 Node 6.34.0、7.47.0。未重新加载模型，未对外发送请求。

[输入](cases.py)对照[前后观察](observations.json.gz)，共 2,220 组。配对计数包括六个 SDK 的十种读法。

* 720 组合法请求的目标、调用次数、结果类别和断点保持一致。其中 120 组用[真实 Thor 回答](../serve-background-options-20261228/http.json)
  验证 `2h`、`8h`、`soonest` 的普通及 beta 读取与原键查回。重复使用三条合成算术问答，
  保留多代理视图，并在 SDK 传输中确认请求体、工具 ID 和答案。
* 1,500 组非法原件在旧包各触发一次请求。新包在提交前拒绝，游标不变。
  覆盖选项为 null、未知成员、无效窗口、关联值为 null和流式长窗口。空对象 `{}` 是合法选项。
* 完整请求需显式选择后台模式才能使用长窗口。只有部分记录时，按字段检查已有信息，
  长窗口仍要求返回的后台标志与后台执行相符。部分回包如有处理层级，必须为 `default`。
  评审补充的冲突层级用例在两端先失败再通过。仅凭最终响应无法证明原关联标识。
  运行中的任务保持原包。独立工具仓与设备登记各自核对交付。
