# MCP 目录与视频历史共同续答

2026-12-20，[#914](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/914)，Thor L2。
基线 `de07c868e4e2473cbbdac9e0f7cd418cd75ed5bd`。在对应主线提交运行
`python3 -IB docs/evidence/serve-mcp-video-20261220/verify.py` 复核[记录](change-validation.json)。
使用方法见[视频历史](../../APPLICATION_SERVICE.md#使用视频历史)。

## 复现和改动

应用在同一条请求里提供视频和已有的 MCP 工具目录。文件处理先把视频展开为说明和内部帧，
随后服务端工具发现返回结果。此时 `PrepareToolMedia` 与 `ContinueFileSearch` 分别调用 MCP 预检，
原代码都按尚未处理的请求检查历史，因而拒绝了已经生成的帧。

只有服务内部构造的续答，且当前请求已标记完成媒体准备，才允许预检读取这类帧。
初次请求和计数仍只接受公开输入。目录认证、调用权限、预算、历史格式和模型计划均未放宽。
[入口和六项用例](entry.cpp)使用[状态测试](../../../tests/server_responses_mcp_state_test.cpp)
及[工具测试](../../../tests/server_responses_tool_discovery_test.cpp)。

## 证据和边界

- [原始主机回执](host.json.gz)保留首次复现。增加错误字段和发现结果断言后，
  同一批测试对照[修复前](first-link.json)及[修复后](units-link.json)的原生库。
  修复前两条路径各报一次 `unresolved Responses content type`，六项中一项失败。修复后六项通过。
- 写入本地 MCP 目录，重开存储，读取真实 [H.264 文件](../../../tests/fixtures/file_video/h264.mp4)。
  验证六帧及顺序、原样目录和工具发现的调用与结果、帧错误回指原片段以及正常终结。
  将相同内部帧复制到新请求，生成和计数均返回 400，定位同一原片段。
  另验目录伪造、作用域和模型、工具定义、视频审查与恢复、跨调用预算和续答定位。
- [设备](device.json)与[程序身份](native.json)绑定[上轮基线](../serve-tool-video-20261220/fields/native.json)。
  1,157 个生产输入仅 MCP 预检实现变化，增量重编 9 个对象，测试另接入视频测试工作进程。
  两轮链接和摘要可按[来源清单](sources.json.gz)复查。
- 原生执行实际本地工具发现，模型增量和终结文本来自测试夹具。没有网络获取、真实外部账户、
  HTTP 或 GPU 验收。此前[视频 HTTPS 回填](../serve-tool-video-20261220/README.md)不包含 MCP。
  仅交付源码。设备 rev794 未变。回退可用上述基线重编，不修改存储。
