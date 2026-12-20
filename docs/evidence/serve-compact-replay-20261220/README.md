# 自定义工具压缩窗口的再次接入

2026-12-20 · [#982](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/982) · [#984](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/984) · L1 · [回执](change-validation.json) · [使用方法](../../SERVE_ACCESS.md#node-读取压缩窗口)

## 客户端选择

Node 使用[独立包](readback.json) `7de5ebd670d98335ad3ba98b3098c313b476e6b8e64272565d025d5fc5c42eb8` 中的模块和类型声明。
回退到[前一包](../serve-node-compact-history-20261220/readback.json) `2529b55afa005c441ed683eb8ca4d6a88765d09e61a98e99af6c7e6b52c030ff` 时，
应用必须自行拒绝带有 `status` 的自定义调用或结果。无法判断时保留原上下文，停用该轮续接。
带状态的历史数据可传给新版 `inspectCompactArchive` 离线核对。原始响应必须尚未读取。
该入口不调用 SDK，也不验证服务端签记或授权下一轮操作。不要改写标记、删字段或重新执行工具。

## 同一窗口对应的三条请求

* [五份服务记录](../serve-compact-retained-20261220/README.md)分别为标准、beta、归属读取、失败及取消。
  每个续答请求的输入都以对应窗口原样开头，实际回答均为 794。
  [合同测试](../../../tools/serve_responses/test_contract.py)检查原回包、原创建请求和按各自字段集投影的计数与再次压缩请求。
  逐一添加调用或结果的内部状态，四处均拒绝。只复用既有推理，保留原摘要生成失败。
* [本机 CPU](host.json.gz) 核对同一组 1,157 个原生输入和链接库。
  [测试](../../../tests/server_responses_async_test.cpp)使用新建本地存储和对应租户的有效标记。
  比较计数与生成在分词前的实际提示、解析后的历史、附件内容及标记后追加的用户消息。
  覆盖保留原文、替换一条摘要、异步截断、失败及取消。新摘要允许改变提示，
  调用状态、用户历史、文件和结果仍要一致。跨租户计数与压缩均拒绝。
  计量回调及摘要为受控输入，未测分词数值、摘要质量或新一轮线上推理。
* 首次整编 API 测试文件缺少故障注入入口 `ObjectWorkerEntryForTesting`。
  保留编译错误，改用相同编译参数、原选择器用例和原异步测试文件链接生产库。
  标准和 beta 目标及读取参数由该选择器复核。共 5 项通过，未运行无关故障注入。

## SDK 发送记录

[观测](observations.json.gz)使用 Node 24.18.0、TypeScript 5.9.3、官方 SDK 6.34.0 和 7.47.0。
使用内存传输。旧包[重放摘要](../serve-node-compact-history-20261220/observations.json.gz)与[原逐请求记录](../serve-node-compact-tools-20261220/observations.json.gz)相符。
原 446 组中只有 12 组变为拒绝，覆盖标准和 beta 的自定义文件、图像和交错历史。
[独立构造的 12 份公开格式](cases.py)均能发送。合计 458 组，102 次续接，356 次在续接前停止。
另有 72 个传输及错误反例，34 次存档对照，330 组网页和命令窗口及 94 组写入查回。
[声明检查](archive.mts)区分公开窗口与存档，[示例](probe.mjs)确认存档原文可继续读取。
Python 模块未变，复用[原传输核验](../serve-python-compact-wire-20261220/README.md)。

在本提交的仓库根目录运行 `python3 -IB docs/evidence/serve-compact-replay-20261220/verify.py` 复核记录。
设备 rev794 主备包均未改动。真实服务须包含 [#976 的修复](../serve-compact-retained-20261220/README.md)。
