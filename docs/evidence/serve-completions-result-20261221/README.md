# 核实多条提示的补全结果

[#1071](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1071) 仅改变源码客户端、验收桥和对应测试选择。按 L1 验收。
回退到 `9f7e54360` 后须逐条对照原请求与原始事件。服务、设备包、独立 Chat 与 Responses 包不变。

## 证据与界限

* 复用[历史业务原件](../serve-completions-20261108/README.md)中五组请求、原始正文和 SDK 结果，
  包括双提示三选择的 JSON 与 SSE、六选二的 `best_of`、Unicode 回显、带后缀的补全。
  [原失败](../serve-completions-20261108/business-01/result.json)是驱动误计取消，
  [原独立复核](../serve-completions-20261108/business-review-01.json)仍保留。[用例](cases.py)逐个核对摘要。
  旧记录只证明当时发出的请求和回包。本轮无模型加载，未重新测推理、语义和计费。
* [前后对照](comparison.json)以同一段历史流的 37 个 JSON 事件为基础，分别删除最后一个选择、
  删除用量、替换首个文本片段、只在正文保留标记、去掉结尾分隔符，再以 LF 重组。
  原桥放过三种不完整结果并错误拒绝含标记的正文。最初尝试把正文放在空的起始帧，使有文本的帧缺少所需的概率列，
  这个组合仍会被拒绝。对照试验改用带概率的首个文本片段，另有原生 CRLF 原件回放。
* [Python](probe.py) 同步、异步覆盖 2.8.1、2.33.0、3.42.1、3.55.1，[Node](probe.mjs) 覆盖 6.34.0、7.47.0。
  各用静态密钥夹具，除 Python 2.8.1 外另用工作负载身份夹具。传输在进程内模拟。请求方法与路径对照
  [单次发送矩阵](../serve-conversation-pages-20261220/sdk.csv)，另核对请求体、发送次数和重试计数。
* [首批 900 个观测](observed.json.gz)按 18 种组合各 50 例。36 个单次发送的 SDK 资源方法对照均读到缺项或 206 的选择。
  新入口 90 个历史回包、36 个合成正例符合预期，612 个异常回包被拒，36 个无效请求在发送前被拦截。
  307、401、429、503 和断线各 18 例，未重发。首次汇总错将每组 34 个异常回包记作 33 个，汇总断言失败。
  保留同一份逐项观测，核对 50 例构成后修正总数。单例预期未变。
* [接入示例](../../SERVE_ACCESS.md#核对多条提示的补全结果)在六版 SDK 上以两个提示、四个选择的合成流验证过。
  [类型用例](types.mts)按两个版本的 Node 声明检查。原生用量按[候选计数](../../../src/server/completion_response.cpp)理解。
  无回执、无逐段编号，不能证明中间内容没有变化。SDK 桥仍仅用于有界验收，应用助手按完整响应聚合。

## 首轮评审补验

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1072#pullrequestreview-6431360966)指出
原始 `c07de3bf4` 会误收其他请求 ID、用量越界及文字回显错配。
[修复前 360 个观测](first-review.json.gz)中 288 个异常结果均被错误接受。
修复后 JSON 和 SSE 各有 8 个反例及 2 个正例，18 种组合均只发送一次。
[最终 1260 个观测](observed.json.gz)中首批 900 个结果不变，新增 288 个拒绝和 72 个通过。
按[请求标识](../../../src/server/chat_generation.cpp)、[候选预算](../../../src/server/completion_plan.cpp)
和[默认上限](../../../include/q4t/server/completion_plan.h)核对输入、输出及回显。提示 token 数仅在无后缀、
直接提供 token ID 时精确核对，其他输入使用可独立推导的下界。非空 token ID 不能在客户端还原文本。

## 核对方法

在对应 Git 提交执行 `python3 -IB docs/evidence/serve-completions-result-20261221/verify.py`。
附加 `--sdk` 和本机六版路径清单可重新执行模拟传输，清单按版本名指定 Python 可执行文件或 Node 的 openai 包目录。
[助手身份](helpers.json)记录共用的单次写入和解码实现。[验证清单](change-validation.json)另含补全入口、本地回环测试和用例摘要。
运行含本机 HTTP 的受影响检查时遵守项目阶段租约。
