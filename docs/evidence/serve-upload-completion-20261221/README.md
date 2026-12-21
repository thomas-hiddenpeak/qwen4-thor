# 分片上传完成后的身份和内容核验

[主单 #1195](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1195) · [用法](../../SDK_METHOD_COMPATIBILITY.md#核验丢失完成响应的上传文件) · [校验范围](change-validation.json)

L1，基线 `9249f54436ec`。复用[原生 TLS 观测](../serve-upload-session-client-20261221/README.md)。
此前十个 SDK 入口在丢失完成回包后查到会话，最后由测试驱动下载。这里把下载交给同一 SDK。
本次使用[发行记录](../serve-video-software-codecs-20261211/issued.json)和
[两次一致的完成回包](../serve-upload-media-parameters-20261212/thor.json)中的对象作为当前状态，
按[已验入口能力](../serve-file-recovery-20261217/README.md)模拟原键查回。未启动服务或模型。

## 六版 SDK 的内存传输

[Python 同步和异步](probe.py)使用 2.8.1、2.33.0、3.42.1、3.55.1，[Node](probe.mjs)使用 6.34.0、7.47.0。
各入口设两次重试。按原创建键发送带 `q4t_replay_only` 的查询，核对方法、路径、JSON、键及请求数。
仅在文件身份通过后调用内容 GET，按 4,551 和 4,552 字节两片读取。文件核验只保留计数和摘要。

* [30 组分步对照](before.json.gz)按查回结果直接下载，正常和替换 File ID 的 20 组内容一致，错序的 10 组被拒。
  此对照省略应用手工比对已知文件 ID 的步骤，复现仅检查内容时的局限。
* [160 组组合核验](after.json.gz)中 130 次查询、70 次 GET。正常和明确丢失 File ID 时共 20 组通过。
  30 组因无创建回执能力、缺摘要或无 Upload ID 在发出前停止。60 组因文件或会话身份不符、未完成、取消、到期或键冲突在 GET 前停止。
  另 50 组因 404、410、末尾断线、短读或分片错序停止。每组依次记录结果、请求数、有无交付，Python 另记录二进制流关闭数。
* [类型示例](types.mts)在两版 Node SDK 下通过 TypeScript 5.9.3 严格检查，含三个反例。
  [命令与目录结构](../serve-batch-generation-20261221/README.md#复核与回退)沿用同版声明，示例改用本目录。

## 复核和回退

在完整检出运行 `python3 -IB docs/evidence/serve-upload-completion-20261221/verify.py` 核对原件、结果及请求数。
附加[本机 SDK 路径映射](../serve-chat-turn-handoff-20261221/README.md#复核)可复跑两个场景集。
本轮没有增加服务端方法或重试能力。使用同版完整源码，独立八文件包不含此助手。rev794 继续保留未决状态。
回退至基线时，按原创建键查会话，人工核对原 Upload ID、完成状态、已知 File ID，
再按预期顺序的原件摘要核对内容。保留操作和执行记录，查回不能证明实际分片 ID 或判定哪次操作生效。
