# 独立客户端读取已存 Chat 音频

独立包 `c1db15fbd9965aadd673edfd24fc63a70392051e35a6cabbe265aba8523818e0`。按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)生成或只读核验。设备 rev792 和[上一版独立包](../serve-chat-prefix-recovery-20261217/README.md)保持原状，均没有本次音频头检查。

## 接入

Python 使用 `api.stored_messages(completion_id)` 读取，已保存全部分页时使用 `restore_stored_messages(completion_id, pages)`。Node 对应 `api.storedMessages(completionId)` 和 `restoreStoredMessages(completionId, pages)`。若能从创建记录确认输入消息数，建议传入 `expected_count` 或 `expectedCount`。页面按升序提供。查询和本地恢复均以 `ProtocolError` 拒绝损坏的历史，调用方应保留原页定位故障，避免拿部分记录继续对话。

客户端先核对规范 Base64，再按源格式核对 WAV 的 RIFF 大小、分块和子格式，或 MP3 的 ID3 和 MPEG 标识。只解出头部所需的 Base64 片段。输入中的音频合计最多 8 段。两端仍限制历史合计 32 MiB，Node 通过 SDK 读取时还限制每页 8 MiB。服务端 25 MiB 的音频预算按解码后的源字节计算，达到该上限的内容在 Base64 编码后会先超过客户端预算。容器头通过后仍须由服务端处理编解码和识别。

## 核验

- L1 用[已核对的原生输入](../serve-chat-audio-contract-20261217/README.md)中 58 组可容纳用例，逐条比对原始请求哈希。每组分别读取投影页及按消息拆页的原文。旧包和新包各从 8 个已核对的文件独立加载，Python 仅用标准库，Node 使用 SDK 6.34.0 与 7.47.0。传输在内存中完成。
- 新旧包各有 348 组本地和 GET 配对结果，各发送 402 次模拟 GET。旧版对 21 种错误来源误放行。新包每个入口接受 96 组，拒绝 252 组，和原生结果一致。接受的输入逐项核对原文，含缓存标记和跨页计数。拒绝样本包含重复数据段、格式错标、过多分块和 ADTS。反向篡改结果及页数的 4 项检查均拒绝。
- 348 项客户端、桥接、协议及检查规则回归和 44 项任务回归通过。L2 在 Thor 独立 SQLite 副本上读取 #764 至 #767 共同的 18 份任务源码。已完成、已保存工具结果、模型请求未知和工具结果未知均保留，未重复读取工具。更改来源身份会拒绝升级。仅在需要更换管理器源码时按[任务迁移说明](../../../tools/project_tasks/README.md#双包切换前检查)显式执行，独立客户端包本身不会迁移任务。

用 `python3 -IB docs/evidence/serve-stored-audio-headers-20261217/verify.py` 在本次提交复核[记录](change-validation.json)。未运行模型、真实语音识别、长稳或设备登记。
