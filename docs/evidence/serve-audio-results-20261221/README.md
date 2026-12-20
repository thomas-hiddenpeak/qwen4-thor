# 直接语音请求的结果检查

[#1073](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1073) 按 L1 核对主线源码。
[合成后转录](../../SERVE_ACCESS.md#核对合成音频与转录结果)在使用音频前检验原始响应。
回退到 `97bffdf58` 后，调用方须在交给下一步前自行核对。原生服务、独立 Chat 和 Responses 包与设备登记未变。

## 实测问题和修复

* [最初观测](before.json)使用 Python 3.55.1 的模拟传输。原合成读取器在结束帧缺少分隔符或事件名变成 error 时
  仍取出 115244 字节，随后可以进入转录。历史业务另有[事后复核](../../../tools/serve_audit/session_speech_business.py)，
  不能替代上传前检查。缺少 done 的转录迭代正常退出，206 翻译能读到正文。
* [六版读取脚本回放](readers.json)分别走合成转录、双人转录及翻译入口。18 个正常组合通过，
  30 个故障组合在预期位置失败。末帧异常时两个合成反例都没有后续转录请求。第一次回放时 Node 6.34.0 的
  206 翻译路径在等待响应副本取消时以 `Detected unsettled top-level await` 退出，未得到协议错误。
  复用已读原文后返回明确的状态错误，另检查转录的同类情况。Python、Node 分别保留原 SDK 结果与原始响应核对。
* 手册初稿省略了归档显式指定的默认语速，和按原字段比较的输入不符。补齐语速和转录格式后，
  六版手册例子对照合成输入、上传内容摘要及转录文本通过。[类型检查](types.mts)初次把未指定格式的 JSON
  判为字符串或对象。修正后两个 Node 版本均验证了默认对象、流式终态、字幕和可空用量。
  共用的字节读取逻辑另复核 12 项 Completions 客户端单元。

## 首轮评审补验

[原提交](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1074#pullrequestreview-6431462308)
的[逐例观测](first-review.json)对照修复后的 342 个合成样本观测。六版 SDK 每个入口和鉴权组合增加 19 项。
普通分段缺失或变文、空分段、普通时间交叠、词序颠倒、非空正文无概率、字幕倒退或超时等错误均被拦截。
Node 先前还会把 `97.0000000000000001` 舍入为有效字节。原有 184 个误收全部修正，
Python 原有 14 个拒绝保持，144 个有效结果保留，包括恰好 600 秒、静音、纯标点、只取词时间及相邻片段。
按[对齐结果](../../../src/server/asr_alignment_output.cpp)和[多片段拼接](../../../src/server/asr_chunk_output.cpp)核对。
`logprobs` 在最终结果上检查有无，单个流式增量仍可没有对应的新词元。

## 证据来源和复核

* [六种格式的原生响应](../serve-speech-http-20261118/README.md)来自归档中的 `http-03`。
  校验归档、请求、正文和 HTTP 记录摘要。另复用 [rev694 语音业务](../serve-session-speech-streams-20261205/session-speech.json)
  的命名事件、WAV 与转录正文。按原客户端分别核对合成内容 SHA-256。
* [rev602 双人转录](../serve-transcription-discovery-20261128/clients.json)保留模型的原识别误差和说话时间重叠。
  按 SDK 保存的对象重建 JSON 和 SSE。五种翻译格式使用 [rev634 原文](../serve-audio-translation-20261124/issued-six-sdk-20261130.json)。
  本次 SDK 上传使用 rev694 还原的 WAV 作为 multipart 夹具。双人及翻译样本来自各自原业务，
  不能把它们解读为模型对本次上传的回答。状态、请求头与异常在进程内模拟，无设备或真实云账户测试。
* [用例](cases.py)与[单次发送矩阵](../serve-conversation-pages-20261220/sdk.csv)核对三个 POST 路径。
  [Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，[Node](probe.mjs) 6.34.0、7.47.0。
  使用静态密钥夹具，除 Python 2.8.1 外另用工作负载身份夹具。[1728 个观测](observed.json.gz)
  含 450 个有效回复、1008 个坏回包和各 54 个 307、401、429、503 及断线。每次操作只发一次业务请求。
* 按 [WAV 输出](../../../src/audio/pcm_output.cpp)核对固定的单声道 24 kHz PCM 头和长度，
  [原生编码器](../../../src/server/speech_codec_stream_worker.cpp)的 MP3 和 AAC 核对帧长，Opus 核对 Ogg 页与结束标志，
  FLAC 只核对流信息和首帧同步字，PCM 检查样本对齐。不能排除完整帧缺失或等长替换。
  这不是解码、听感、声纹或模型正确性验收。无逐段序号的传输仍需业务核实。
  静音可能生成空字符串，纯文本的无损性取决于传输和已知长度。

在对应提交执行 `python3 -IB docs/evidence/serve-audio-results-20261221/verify.py` 核对归档。
加 `--sdk` 和六版路径清单可运行模拟传输。执行 `python3 -IB docs/evidence/serve-audio-results-20261221/readers.py SDK_PATHS OUTPUT`
对照现有读取脚本，路径清单按版本名指向 Python 可执行文件或 Node 的 openai 包目录，输出选用工作目录内新文件。
[共用助手摘要](helpers.json)与[完整验证清单](change-validation.json)绑定本次实现和回执。
