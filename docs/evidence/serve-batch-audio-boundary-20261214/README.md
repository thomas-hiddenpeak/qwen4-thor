# Batch 中 PDF 展开后的音频缓存断点

在 Thor 的本地文件系统上，将已有 Chat 录音请求和真实 PDF 写入 Batch JSONL。验证进程冻结输入、删除上传的 PDF、关闭并重新打开对象存储，再读取持久行及其输入绑定。PDF 展开后，录音从原消息的部件 2 移到有效提示的部件 4（均从 0 计数）。转写保留原始部件 2 的来源标记，最终缓存规划器在部件 4 保留 43,200 秒 TTL。队列仍按 12,288 个输入 token 的容量上界准入，另留 1,024 个 ASR 输出 token 和 32 个回答 token。[Thor 观测](host.json) · [主线原生结果](main.txt)

rev780 的原生规划器在冻结时拒绝同一音频标记。主线的两个 CPU 用例通过，分别覆盖常规回归夹具和真实录音请求的离线重放。后者使用历史 ASR 识别文本，原始 Batch 实机回答是“交易”。本轮重开的是对象存储，模型启动数为 0。线上音频缓存命中的证据来自独立的 Chat 实测。[rev780 原件](registered.txt) · [既有 Batch 回包](../serve-chat-audio-http-20261118/batch-result.wire) · [在线缓存实测](../serve-chat-audio-cache-20261214/README.md)

后续原生回归可用 `q4t_tests --required-list FILE` 选取 `batch_chat_audio_preserves_originals_and_reserves_without_transcribing`。仓库根目录执行 `python3 -IB docs/evidence/serve-batch-audio-boundary-20261214/verify.py` 可核对原件、编入的测试代码和两套原生结果。[验证入口](verify.py) · [本次原生探针源码](native-source.tar.gz)
