# 提交前检查计算机工具和确认项

[#1168](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1168) · A01、A07、A12 · L1 · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)

[原生服务](../serve-native-computer-20261221/README.md)会在取图前拒绝确认不全、确认错误与调用 ID 不符的回填。主线 `b1b4798ce` 的本地预检会放行。使用同版源码中的校验器和读取器，按原样传入调用与待确认项，避免生成或修补确认。回退至该基线时须自行核对上述内容，服务仍会检查已存条目。

[复核程序](replay.py)取自[原始实机记录](../serve-native-computer-20261221/thor.json.gz)的两个合法回填与三个拒绝。每个回填分别只给父响应 ID、在输入中显式给出原动作、将原动作作为已核实前缀传入。后两种构造只用于对照，不要把父轮作为新请求重复提交。另从[复审补验](../serve-native-computer-20261221/revised-thor.json.gz)取普通和 beta 的两种声明选择正反例及一组新历史截图。两个入口都使用原始公共字段，校验前后比对请求与前缀，未发送 HTTP 或执行动作。

| 创建与计数合计 | [修订前](before.json) | [修订后](after.json) |
|---|---|---|
| 错用条目 ID、漏确认或确认 ID 错误，已提供原动作 | 12 次放行 | 12 次拒绝 |
| 未声明的内部函数名 | 4 次放行 | 4 次拒绝 |
| 正确声明、同名公开函数和截图回填 | 14 次放行 | 14 次放行 |
| 只给父 ID、缺少可信前缀 | 10 次留给服务 | 10 次留给服务 |

调用方仍负责执行前授权、可信历史与同一租户原件。服务才可查询已存内容，离线放行不能断言已获同意、文件可读或动作与服务端原件相同。会话归档有独立的片段合同。下一组 Shell 选择差异见 [#1170](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1170)。

从源码根目录用合同测试环境运行 `python3 -IB docs/evidence/serve-computer-preflight-20261221/replay.py`，结果应等于 `after.json`。保存两版的[输入和产物摘要](change-validation.json)。运行 `python3 -IB docs/evidence/serve-computer-preflight-20261221/verify.py` 核对已存结果和两轮原始响应。

## 补查可信前缀

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1171#pullrequestreview-6437631417)指出本轮没有计算机动作时的误放行、历史截图跳过确认、旧式 Shell 跨类型混排及文件 ID 检查缺口。修订前加载同一测试的[失败记录](prefix-review.txt)保留 12 次断言失败，移除本地工作区路径及行末空格。修订后[四组通过](prefix-fixed.txt)，原 40 组重放结果不变。

仅历史投影可以隐藏截图地址。提交时明确只给一个来源。首次反例设计曾假定未使用项可显式为 null，实测公开条目形状先于文件层拒绝该字段。用[同版原生计划探针](../serve-native-computer-20261221/revised-probe-link.json)复核[六条边界请求](sources.jsonl)，[原始结果](sources.txt)保留 128 字符文件 ID 正例、超长、空格、斜杠和两种显式 null 拒绝。
