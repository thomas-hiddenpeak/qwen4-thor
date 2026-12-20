# 压缩后继续工具回合

2026-12-20 · [#973](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/973) · L1 ·
[使用示例](../../SERVE_ACCESS.md#压缩后继续工具回合) · [文件摘要](files.json) · [验收回执](change-validation.json)

## 交付

在同一主线提交取 `tools/serve_responses/compact_client.py` 和同目录的 `program_client.py`，
保留目录结构及许可证。可以在源码目录中直接导入。使用示例还依赖同提交的单次写入助手 `write_client.py`。
在装有 OpenAI Python SDK 的环境使用。无需安装代理或更新设备。只分发压缩文件仍能读普通窗口和历史 MCP 错误，
旧 SDK 需要配套的程序读取器才能得到完整工具类型。

rev794 的主备包在 `engine/clients/tools/serve_responses` 中均带有旧版两文件，已按摘要复核。
八文件 Chat 和 Responses 独立包不包含这两个模块。需要回退时，改用提交
`ae3350bbcd098457463882521edac52963eee603` 的两文件。保留已核实的原始窗口和工具结果。
回退版可能误拒有效条目或放过损坏的关系，应人工核对，不能靠重跑工具重建结果。

## 服务版本限制

客户端成功解析不能保证服务可提交所有派生窗口。
[原生 #976](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/976) 已复现
规范化自定义工具条目的状态字段被原生输入及会话校验拒绝。此类历史先保留原上下文，避免重发工具。
旧设备未因本次客户端修改得到修复。

## 验收边界

独立压缩会保留用户消息、程序、工具发现及含媒体的整段调用。
客户端按输入历史读回，保留条目 ID、调用方、命名空间和结果的原始顺序。
同一窗口允许并行和仍在等待的调用。已返回的函数或自定义工具结果要与发起它的调用匹配。
程序的子调用与结果须属于同一尚未结束的程序。
程序子调用包括函数、自定义工具、Shell 和补丁。带附件的助手输入与生成消息分开解析，图片可指定 original。
客户端搜索按调用 ID 识别，服务端搜索不带非空 ID，进度结果不消耗终态。
原生依据见[保留范围](../../../src/server/responses_compaction.cpp)、
[输入归属](../../../src/server/responses_input.cpp)和[发现次序](../../../src/server/responses_tool_catalog_history.cpp)。

- 使用[六版 SDK 原始记录](../serve-sdk-routes-20261126/compact-six-sdk-wire-20261130.json)里的四版 Python。
  每版取标准与 beta 各一例，分别经过同步与异步 SDK。另用[原生保留场景](../../../tests/server_responses_compaction_test.cpp)
  派生工具组合并将记忆内容换成无效占位符。所有传输均在内存中。
- Python 2.8.1、2.33.0、3.42.1、3.55.1 分别跑 26 项定向测试。
  [回放](observations.json.gz)共 1,728 组新旧对照，两个入口各 864 组。
  修正 116 组误拒、540 组误收。352 组通过类型检查且下一请求正文与预期一致，其中 16 组为原始记录。
  1,376 组反例在发送续接请求前被拒。每组再对照默认客户端加显式严格校验的示例，结果一致，未重复计数。
- 观察点是 SDK 发出的续接 JSON。内存传输在捕获后返回约定的 400，避免把派生历史当成服务已接受的输入。
  未调用模型或真实工具，未校验派生窗口的服务端可信性。严格类型无法恢复解码前的重复字段，
  也不替代服务端对窗口、工具权限及文件的验证。原实机普通窗口与异租户拒绝记录仍按原版本使用。

用 `python3 -IB docs/evidence/serve-compact-tools-20261220/verify.py` 核对固定证据。
重放时加 `--sdk 版本表路径 --previous 旧版两文件目录`。版本表把四个 `python-版本` 键映射至对应解释器。
[输入与派生规则](cases.py) · [SDK 传输](probe.py) · [复核](verify.py)
