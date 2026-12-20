# 按原问题核对 Decisions 复核项目登记的结果

2026-12-21 · [#1069](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1069) · A12、Q01 · L1。
基线 `8277a41e1`。使用[同版源码助手](helpers.json)和[登记记录示例](../../SERVE_ACCESS.md#用-decisions-复核项目登记记录)。
回退到基线时须自行核对原始响应及其业务含义。没有新增服务回执、独立客户端或设备登记。

## 样本和验证边界

* [历史 rev634 的六版投影](../serve-project-review-sdk-20261130/issued-six-sdk-wire.json)含每版实际问题、选项顺序、成功及重复选项错误。
  [三题结果](../serve-decisions-http-20261123/result.json)来自 rev426 的[登记资料](../serve-live-responses-http-20261123/result.json)。
  [用例](cases.py)按记录的摘要核对资料和[原始调用脚本](../../../tools/serve_live/decisions_sdk.mjs)，重建题目。
  这些是重新编码的历史 JSON，传输状态、拒答和其他故障为模拟。未用历史版本代替当前部署。
* [Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，
  [Node](probe.mjs) 6.34.0、7.47.0。各用静态密钥夹具，除 Python 2.8.1 外另用工作负载身份夹具。
  新入口统一用通用 POST，控制组按各版历史资源或通用方法发送。均使用进程内传输。
* 每种调用方式 42 例，[共 756 次观测](observed.json.gz)。36 个对照均可读到缺题或 206 的答案。
  新入口保留 36 个历史结果、18 个合成的单题拒答组合和 36 个首个最高项的并列样本。18 个重复候选在发送前拦截，
  522 个错误回包拒绝。307、401、429、503 和断线各 18 例，未自动重发。
  六个版本已按完整路径和方法核对[单次发送分类](../serve-conversation-pages-20261220/sdk.csv)。
* 对照[原生打分](../../../src/server/decision_scoring.cpp)和[答案投影](../../../src/server/decision_plan.cpp)，
  核对类型、顺序、概率、加权等级、题数与用量。候选概率之和按[登记记录校验](../../../tools/serve_audit/project_review_business.py)
  核对，加权等级沿用[多题业务校验](../../../tools/serve_live/decisions_acceptance.py)。
  42 项 Python 和 38 项 Node 单元通过。[类型示例](types.mts)覆盖三种题型和拒答。
  以手册示例对照六版原 JSON 请求，分别核对原答案、拒答和格式正确的错误答案，18 例符合预期。
* 助手验证业务结构，不证明模型回答正确。相同名称与候选的多题无法单靠回包区别相互调换。
  原结果未决时不重提。本次没有启动模型、访问真实身份提供方或改变 Live 与评分行为。

## 首轮评审补验

[首轮发现](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1070#pullrequestreview-6431272333)表明
基线候选 `ef3208ace` 会接受任一并列最高项。[修复前的 72 例](first-review.json)中，
原顺序、交换前两项的顺序各有 18 例错误接受第二项。修复后只接受回包中首个最高概率项，
另补布尔值和同名字符串的并列反例。原 684 个观测逐项不变。若原始权重不同但输出概率并列，
以可见数据做保守核对，不推定原始权重。

## 复核

在仓库根目录运行 `python3 -IB docs/evidence/serve-decision-results-20261221/verify.py`。
可选 `--sdk` 接受从六个版本名到 Python 解释器或 openai 包目录的 JSON 映射，重新运行内存对照。
[类型示例](types.mts)同级可解析对应 openai 包，`../client/` 包含写入助手和声明。
用 `tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts` 核对。
