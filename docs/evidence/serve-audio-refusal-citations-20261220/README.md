# 语音续聊保留单段拒答上的引用

[#941](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/941) · 基线 `b35d1b962496c58b8f032077dc340a58c1a61a0c` · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)

## 复现与修复

一条助手消息的正文只有一个拒答片段，引用覆盖末尾两个 Unicode 字符，音频 ID 指向另一句话。
旧代码把拒答移到顶层，用转写替换正文。短转写导致提示生成失败，长转写仍能生成，但原片段已丢失。
[主机记录](host.json.gz)保留相同测试在原版本的两次失败与新版 20 项通过结果。
对有引用的单段拒答复用混合片段的追加逻辑。无引用的旧表示、相同转写的去重和原始输入校验保持原样。
另有 10 项引用及分页合同和 41 项输入清单反例通过。

## 实际请求

2026-12-20 在 Thor 的[独占租约](lease.json)内用[源码候选](native.json)和私有存储启动一次。
相比 [#937 的服务](../serve-batch-network-20261220/native.json)，1,157 个输入中只改了
`src/server/chat_audio_history.cpp`。重新编译该文件、入口和依赖协议身份的对象，共 9 个。
原生 TLS 网关沿用已核对的 22 个编译单元。模型关闭 MTP，启用媒体，使用登记配置中的原生 TTS。
原始语音只来自本次测试合成的英语句子。租约命令中的主机根目录用 `REGISTERED_ROOT` 代替，省去锁路径。
[业务驱动](business.py) · [请求、回包、计量和清理](https.json.gz)

* 共 9 次业务请求。生成一条 Ryan WAV 及转写，随后在两个不同的拒答片段上复用同一 ID。
  预检检查原文、转写、独立说明、实际引用和顺序。短转写引用范围为 `[43,45)`，长转写为 `[1,3)`。
* 两个回答分别通过 JSON、SSE 返回 794。问题中给出[发行记录](../serve-combined-delivery-20261217/issued.json)的字段，
  这里只检查读取字段和历史组合。两次消息页查询均保留原片段、引用与音频 ID。越界返回 400，异租户返回 404。
* 租约约 60 秒，13 份已登记状态无变化，端口释放，进程请求的 CUDA 字节归零。
  没有评估语音听感、实际内容识别或吞吐，也没有核定整服务物理内存上限。

## 客户端和离线核对

[Python](replay.py) 和 [Node](replay.mjs) 使用 SDK 的内存传输接受原始 TLS 回包。
两次恢复分别核对独立说明和顶层 null 的省略，再提交 Chat 历史，核对 JSON 或每个 SSE 事件。
首次 Node 驱动从错误层级取 ID，在发送请求前失败。改为取 `result.id` 后，
[四版 Python、两版 Node](sdk.json.gz)共完成 12 次 GET、12 次 POST。未新增联网或模型运行。

在本次提交的仓库根目录运行以下命令。复核使用原记录并检查八个改变原文、位置、回执或错误的反例。
需要重新采集 SDK 记录时，分别用各版 Python 解释器执行 `replay.py`，
或用 `node replay.mjs SDK_DIRECTORY VERSION`。路径相对于本目录。

```sh
python3 -IB docs/evidence/serve-audio-refusal-citations-20261220/verify.py
```

主线源码交付，无存储迁移。可以退回基线源码，保留上述历史限制。设备 rev794 和独立客户端均未换包。
下次综合发行在两份包内核对此组合。
