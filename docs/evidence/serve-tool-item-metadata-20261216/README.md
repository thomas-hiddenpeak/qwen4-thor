# 工具输出项和调用方的历史校验

函数与自定义工具的输出项 `id` 和调用 `call_id` 各限 256 个 UTF-8 字节。同一回答内，消息和工具不能共用输出项 ID。读取器会在派发前检查调用方和显式状态，过长的参数事件 ID 会立即中止读取。六版 SDK 模拟传输保留 130 次有效选择，拦下原先漏过的 190 次异常。

当前独立包位于 `build/serve-tool-item-metadata-20261216/q4t-chat-responses-handoff.tar.gz`，SHA-256 为 `d56bdb4e56d42f3fd55a5b2dbeff7105fc25eed7035abe311fc6de5c61c19de0`。
它延续[上次工具回填修复](../serve-tool-history-handoff-20261216/README.md)，仅更换两个 Responses 读取器。
[打包命令](../serve-tool-history-handoff-20261216/README.md#如何接入)适用于包含本次修复的同一源码树。
解压后按 [读取器说明](../../../tools/serve_responses/README.md#function-and-custom-tool-results)接入。
rev790 的两份已签封包未动。需要内置新版读取器的部署仍需在下次综合发行核对。

## 复核范围

* 对照 [原生输入](../../../src/server/responses_input.cpp) 的 ItemMetadata、DirectCaller、程序化子调用和 item_ids。
  省略调用方或传 null 均可表示直接调用。显式的直接调用只接受 type，程序化子调用还需要 caller_id。
  可省略状态。显式 null 不能回填。SDK 生成的缺省值不作为已发送字段。
* 向旧读取器分别输入三组反例，两种语言均发生三项失败。修复后 Python 127 项和 Node 120 项通过。
  同一条消息与工具交换顺序、相同的调用 ID 与消息 ID、非法参数事件的提前终止均有独立断言。
* 四版 Python 同步和异步、两版 Node 各核对 32 个场景。完整流中的 80 次非法前缀只发 POST，
  其余 110 次异常来自同 ID 的 GET，均未暴露待执行调用。合法情况包括 256 字节边界、
  省略状态、空调用方和[实机项目查询记录](../serve-structured-timeout-ops-20261216/README.md)。
  仅在进程内回放，未执行外部工具、未连接设备服务、未启动模型。
* 回放沿用前序 [SDK 驱动](../serve-tool-history-handoff-20261216/sdk_matrix.py) 与 Python、Node 传输。
  仅替换 [场景集](scenarios.py)。[核验器](verify.py)逐项检查原始对照、游标、方法顺序和调用选择。
  [打包记录](readback.json)绑定两次独立包、源码摘要和实机记录。旧版的 190 次漏检保留在 old.json.gz 中。
