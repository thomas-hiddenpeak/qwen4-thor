# 音频、转录与实时会话

[项目首页](../README.md) · [文档导航](README.md) · [设备登记](STATUS.md#当前实际默认) · [版本与限制](DELIVERY_QUEUE_2026-12-12.md)

设备命令在原登记目录运行，研发脚本在[配套工作区](DEVELOPMENT_WORKSPACE.md)根目录运行。示例涉及本机路径时，先检查对应的模型、密钥或发行包是否可用。
开发验证由[同一 GPU 租约](../AGENTS.md#硬性约定)覆盖整个阶段。历史回执只证明对应版本与场景。

## 原生音频

[音频来源与首条音轨](evidence/serve-audio-source-routing-20261218/README.md)通过 L2。带 ID3 的 FLAC 和 AAC 现按实际编码解码。无音轨的 MP4、WebM 和 MKV 返回 400。两条音轨中首条为 FLAC 时可保留原语音。一次私有启动的 12 个 TLS 请求通过，5 次转录一致，已存 Chat 保留原音频。rev794 仍需提供无前置标签的录音，事先确认视频有音轨，并避开 Matroska 和 Ogg 中的 FLAC。

Chat 仍只接受 WAV 和 MP3。声明 MP3 时，预检、原生入口和历史读取器均检查标签后的帧头。文件转录还支持前置 ID3 的裸 FLAC 与 ADTS AAC。最多跳过 4,096 个完整的 v2.2、v2.3 或 v2.4 标签，按 [ID3v2.4 结构](https://github.com/id3/ID3v2.4/blob/master/id3v2.40-structure.txt)核对大小与声明的页脚。输入限额、摘要和历史仍按完整原件计算。标签内的字节不参与音频探测。容器按首条音轨解码，后续默认音轨不覆盖它。仅视频轨先到时会等待 [GStreamer 完成分轨](https://gstreamer.freedesktop.org/documentation/gstreamer/gstelement.html#GstElement-no-more-pads)。头部预检不能代替完整解码。

原生转录、词时间戳、完整segment统计、SRT/VTT、VAD切片和说话人
标注已在[rev296可回退交付](evidence/serve-speaker-delivery-20261118/README.md)。
支持multipart、JSON/text/SSE、实际usage/logprobs、language/prompt、
取消及显式资源预算。双SDK、原生TLS、主轻与整包恢复后的实际多段
对齐均有[业务证据](evidence/serve-audio-auxiliary-service-20261118/README.md)。
原数值差分及驱动失败保留；不作完整模型质量、性能或长稳主张。

ASR资产通过`--asr-model-dir DIR`按部署启用；固定revision/权重在
加载时核验，不要求vLLM或Transformers运行服务。默认预算为30秒
音频、4096上下文token、1024输出token、1024MiB workspace，可用
`--asr-max-audio-seconds`、`--asr-max-context-tokens`、
`--asr-max-output-tokens`、`--asr-workspace-mib`调整。

Chat语音输入已进入[rev306可回退交付](evidence/serve-chat-audio-delivery-20261118/README.md)。
启用ASR后，`/v1/chat/completions`支持user消息中的
`input_audio: {data, format}`，其中data是标准base64，format为
`wav`或`mp3`。真实转录按原片段位置送入主模型，支持文本回答、
工具/结构化输出、多choice、JSON/SSE和Batch；存储保留原音频。
例如使用OpenAI Python客户端：

```python
import base64
import os
from pathlib import Path
from openai import OpenAI

client = OpenAI(base_url=os.environ["Q4T_BASE_URL"],
                api_key=os.environ["Q4T_API_KEY"])
reply = client.chat.completions.create(
    model="qwen3.8-flash-next",
    messages=[{"role": "user", "content": [
        {"type": "text", "text": "请概括这段录音的内容。"},
        {"type": "input_audio", "input_audio": {
            "data": base64.b64encode(Path("recording.wav").read_bytes()).decode(),
            "format": "wav"}},
    ]}],
    modalities=["text"], max_completion_tokens=128,
    extra_body={"enable_thinking": False},
)
print(reply.choices[0].message.content)
```

每请求最多8段、解码前源字节合计25MiB；所有片段共享配置的音频
时长和转录输出预算，不静默截断。准备阶段与主回答共用deadline、
RPM/TPM和取消；`usage.q4t_audio_preparation`报告真实准备量，
多choice只计一次。此输入路径识别语音内容，非语言声学理解仍待补齐。
续聊时，助手消息的 `audio` 字段只传 `{"id":"audio_…"}`。
rev782 随包及源码客户端的 `make_request` 和 `makeRequest` 可从已完成的助手消息
提取引用。rev780 随包客户端直接使用已保存历史时，请先转换为 ID。
[语音续聊与工具回填](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)

语音输出及 assistant 音频历史已交付。rev426 已验证同一
Realtime conversation的真实音频输入、手动commit、VAD自动回答/
打断、混合输入及空闲。原生WebSocket/TLS、PCM/G.711、音色/语速、
播放取回/截断、函数工具与持久Prompt沿用同一核心与客户配额；取消
按实际文字/音频用量结算。已完成[真实恢复与可回退交付](evidence/serve-realtime-duplex-delivery-20261120/README.md)。
前序rev396已[重新签发初始凭据](evidence/serve-realtime-duplex-credential-reissue-20261120/README.md)，
后续rev416/rev426继承更正后的初始化凭据，客户配额和用量保持，旧包保留作历史证据。
原错误答案与模型质量FAIL独立保留，默认采样未改。Realtime MCP也已
交付；[原生追踪](SERVE_REALTIME_TRACING_2026-11-20.md)已随rev426
可回退交付，辅助存储/采集恢复不重启健康核心。
[Live及剩余兼容](SERVE_LIVE_2026-11-21.md)继续按总计划实现，
正常播放听感仍待用户安排。

Live 支持 `client.live.create({session, transport: {type: "webrtc", sdp: offer}})`。
将返回的 `transport.sdp` 设置为对端描述，保留 `session.id`。浏览器音轨协商
Opus、PCMU 或 PCMA，前端数据通道的权限在 `session.client.data_channel` 指定。
部署时将可选媒体程序 `q4t-live-webrtc` 放在 `q4t` 同目录，提供 GStreamer
WebRTC、NICE 与对应编解码插件。ICE 默认绑定回环，受控内网可用
`q4t serve --live-webrtc-address IPv4` 指定客户端可达的本机接口。
此入口需要已配置的原生 ASR 与语音模型。[通话验收及边界](evidence/serve-live-media-create-20261123/README.md)。

只部署软件音频插件时，在启动 q4t 或 Guardian 的环境中将 `GST_PLUGIN_PATH_1_0` 设为实际插件目录，并显式设置 `GST_PLUGIN_SYSTEM_PATH_1_0=''`，即可限定插件扫描范围。`GST_REGISTRY_1_0` 指定服务用户可写的注册表缓存文件。部署预先生成并验证的缓存时，可设置 `GST_REGISTRY_UPDATE=no`。Guardian 在模型重建和网关切换后传递相同配置。Thor 在 jtop 与相机服务停用的情况下完成了软件 WebRTC 通话。 [托管通话实测](evidence/serve-live-media-discovery-20261201/managed.json)

后端用创建通话的具名客户端凭据，在官方 JS SDK 的 `openai/resources/live/sideband/ws` 模块中通过
`new SidebandWS(client, {session_id: id, graceful_close: true})` 接入进行中的 WebRTC 会话。
旁路先回放最近三秒，再接收实时事件。后端可读取静音前的输入 PCM 和带会话时间戳的输出 PCM，
应将这项凭据保存在服务端。每个客户端最多两个旁路连接，实例最多四个。旁路断开后浏览器仍可通话。
[接入、回放及资源实测](evidence/serve-live-sideband-20261123/README.md)。

[源码版来电与外呼信令](evidence/native-sip-20261227/README.md)由 `q4t-live-sip` 直接处理，TLS 和摘要计算仍用系统 OpenSSL。已登记的 rev796 仍需 Sofia-SIP（LGPL-2.1-or-later）。[源码版电话媒体进程](evidence/native-srtp-20261225/README.md) `q4t-sip-media` 用项目 C++ 处理 SRTP 和 SRTCP，只接受原有的 `AES_CM_128_HMAC_SHA1_80`。[源码版媒体目标](evidence/native-sip-audio-20261227/README.md)不再需要 GStreamer 开发文件或插件。PCMU、PCMA 和电话按键由本项目实现。Opus 仍需系统 `libopus.so.0`，不可用时只宣告 G.711 和按键。rev796 的电话媒体进程仍需 GStreamer 和 libSRTP2，WebRTC 也有独立的 SRTP 插件。以下实测对应原发行程序。真实通话已覆盖接听、工具回填、版本播报和挂断。[电话验收](evidence/serve-tool-enum-padding-20261123/README.md)

外呼能力在 `GET /v1/capabilities` 的 `live.sip_outbound` 中声明拨号方式和期限。发起通话时，客户端在 `POST /v1/live/sessions` 的 `transport.trunk` 中提供 `sips:` 中继。来电使用部署时配置的中继文件。振铃最多 180 秒，接通后最多 7200 秒。 [外呼与录音验收](evidence/serve-live-outbound-sip-20261201/connected-audio.json)

从源码准备发行目录时，编译启用的媒体目标后，运行
`cmake --install .q4t-work/dev-build --component q4t-live-workers --prefix /absolute/path/to/staging`。
该组件只安装本次构建生成的 q4t 媒体程序。将其与引擎置于同一目录，由部署环境为启用的功能提供相应运行库和插件。[迁移验证](evidence/serve-live-worker-install-20261123/README.md)

以下旧组件打包流程适用于原已验收的 Ubuntu 24.04 arm64 发行决定，保留其运行依赖。用发行决定中固定的
SHA 运行以下命令，再用 apt 安装生成的本地包。apt 会解析 GStreamer NICE、
Sofia-SIP 和 SRTP 等运行依赖。安装后的程序位于 `/usr/lib/q4t/live-workers`，
可传给 `q4t service prepare --live-workers-dir`。普通文本服务独立运行。

```bash
python3 tools/serve_live/package_workers.py --workers "$WORKER_DIR" \
  --decision "$ENGINE_DECISION" --decision-sha256 "$DECISION_SHA256" \
  --version "$PACKAGE_VERSION" --output "$PWD/q4t-live-workers.deb"
sudo apt install --no-install-recommends ./q4t-live-workers.deb
```

部署 SIP 时可以先检查已签名组件在本机能否加载。命令只检查选中的组件，
输出缺失的共享库名称。入呼拒接验收在启动模型之前执行同一检查。

```bash
python3 -m tools.serve_live.worker_runtime --engine "$ENGINE_DIR" \
  --worker q4t-live-sip --worker q4t-sip-media
```


Live 提供按会话录制。启动 `q4t serve` 或托管 `prepare` 时使用
`--live-recordings` 开放权限，具名客户端在 `session.start` 中传入
`store: true` 启用本次录制。部署关闭录音权限时，历史录音的下载也返回 404。收到 `session.closed` 后，同一 API Key 对应的客户端可调用
`client.live.sessions.downloadRecording(session.id)`。下载为双声道 16 位 PCM WAV，
左声道是接受的输入，右声道是发出的音频，采样率沿用会话协商值。
录音保留 30 天，占用应用对象存储配额。存储出错会在会话内报告
`param=session.store`，语音仍可继续。默认发行版本见 [当前状态](STATUS.md)。

真实时间戳由独立Qwen3-ForcedAligner-0.6B提供，通过
`--aligner-model-dir DIR`启用；默认30秒、4096上下文token、512词、
1024MiB workspace，分别用`--aligner-max-audio-seconds`、
`--aligner-max-context-tokens`、`--aligner-max-words`和
`--aligner-workspace-mib`配置。VAD使用Silero固定16k模型，通过
`--vad-model-dir DIR`启用，`--vad-max-chunks`限制切片数（默认64）。
托管服务prepare同样接收这些选项；主轻及回退资格绑定实际身份和
预算，不能在回退时悄悄删除能力。独立客户端上传/输入/输出额度仍
生效；codec/ASR/对齐/VAD故障只降级相应能力，共享设备故障保留保护。

音频codec在隔离worker复用系统GStreamer音频库/固定插件，核心不
链接或加载它们，不启动外部解码程序；插件按系统包保留LGPL等许可。
Speech 的压缩输出复用同一隔离机制。MP3 用 LAME、AAC 用
VisualOn AAC、Opus 用系统插件，PCM/WAV 保持原生。
当前源码对 [FLAC 输出](evidence/native-flac-20261227/README.md)采用内置 C++ 编码。
完整与流式路径都在隔离工作进程中运行，无需额外编码线程。24 kHz 单声道音频不补尾样本。
流式头部不预报总样本数，完成回执记录实际样本数、输入和输出摘要以及
`q4t-flac` 实现摘要。收到成功终态前不要将已收分块当作完整录音。
FLAC 输入解码和原登记版仍使用系统插件。系统插件故障不影响健康核心，
源码版 PCM/WAV/FLAC 输出也不依赖这些插件。
真实Speech HTTP及生成流式已完成针对性验收；4倍语速保留直接
ASR质量限制，并按用户确认做速度归一化内容复核，正常听感仍待验。
原生对齐与VAD不增加PyTorch/ONNX运行依赖。Qwen3-ASR和ForcedAligner
的固定来源及Apache-2.0许可见[声明](../third_party/licenses/qwen3-asr/README.md)，
Silero的MIT许可见[声明](../third_party/licenses/silero-vad/README.md)。
日/韩分词已实现，实际语言业务与人工时间精度尚未验收。

上传录音需要英文译文时，可通过 `POST /v1/audio/translations` 提交
`multipart/form-data`，包含 `file` 和 `model`。`whisper-1` 与
`qwen3-asr-0.6b` 选择同一条本地 Qwen ASR 和 Chat 翻译路径。默认返回
JSON；`text`、`verbose_json`、`srt` 和 `vtt` 可通过 `response_format`
选择。字幕时间取自源语音，需配置 `--aligner-model-dir`。
[官方 SDK 双配置验收](evidence/serve-audio-translation-20261124/profiles.json)

原生说话人后端通过`--speaker-model-dir DIR`启用，同时配置ASR、
对齐和VAD资产。`POST /v1/audio/transcriptions`使用
`response_format="diarized_json"`和`chunking_strategy="auto"`，
返回实际声音聚类与词时间戳对应的说话人片段，支持JSON/SSE；
`known_speaker_names`和`known_speaker_references`可提交最多4人的
2—10秒音频参考，仅在当前请求内匹配，不接外部身份数据库。
窗口长度/步长默认3000/750毫秒，可用`--speaker-window-ms`和
`--speaker-step-ms`调整；`--speaker-max-windows`、
`--speaker-max-speakers`、`--speaker-workspace-mib`限制窗口、人数和
工作区（CLI默认256/16/128）。rev296已验托管配置明确使用8个窗口，
超限返回容量错误。speaker资产失效不拖停健康Chat/ASR，真正设备
故障仍保留保护。使用与资产准备见[说明](../tools/native_speaker/README.md)。

实现参考SpeechBrain ECAPA-TDNN及其Fbank合同；固定来源、作者和
Apache-2.0许可见[声明](../third_party/licenses/speechbrain/README.md)。
权重按部署启用，开发专用转换/参考工具不成为服务运行依赖。

重叠语音已在rev316接入固定SpeechBrain SepFormer两源分离图，沿用上述
Apache-2.0声明；权重仅为显式部署资产，CPU转换/参考不成为运行
依赖，见[实施合同](SERVE_NATIVE_OVERLAP_2026-11-18.md)。
离线质量诊断参考[Demucs的移位平均思路](https://github.com/facebookresearch/demucs/blob/main/demucs/apply.py)
（Meta，MIT），采用独立实现；本次候选未改善信号，不进入生产，
不引入Demucs或其Python运行依赖。

原生语音合成按[实施计划](SERVE_NATIVE_TTS_2026-11-18.md)推进；
固定Qwen3-TTS配置与权重头的Apache-2.0来源见[声明](../third_party/licenses/qwen3-tts/README.md)。
原生合成、六格式Speech、Chat音频输出及私有音频历史已在
[rev316可回退交付](evidence/serve-tts-delivery-20261118/README.md)。
主轻配置、原生TLS和整包恢复均验证实际收音/发声、完整音频与用量；
TTS 资产通过 `--tts-model-dir DIR` 显式启用。
CPU参考工具和Python模型框架不进入生产运行依赖；压缩格式复用
已有隔离媒体worker，PCM/WAV由原生代码生成。

```python
with client.audio.speech.with_streaming_response.create(
    model="qwen3-tts-12hz-1.7b-customvoice",
    voice="ryan",
    input="Hello, this is a native speech test.",
    instructions="Speak calmly.",
    response_format="mp3",
) as speech:
    speech.stream_to_file("speech.mp3")
```

部署可通过 `--tts-max-text-tokens`、`--tts-max-prefill-tokens`、
`--tts-max-frames`、`--tts-workspace-mib`、`--tts-max-output-mib`
配置预算。已验默认分别为512、512、160、2048MiB、16MiB；
文本与音频codes共同计入请求用量，客户端输出额度也须覆盖它们。
rev316显式将alpha客户端输出上限从256扩至2817，RPM/TPM原额度
与已使用量保持。输入后端和TTS权重分组互斥驻留，切换时从已核验
SSD资产按需冷加载；所有驻留与中转计入统一RAM。

指定混音中保留句意的hurt→hurts已按用户决定接受，原WER=1/7
和失败证据保留；漏句、额外说话人及丢失重叠仍不能接受。
[音色注册](evidence/serve-voice-delivery-20261119/README.md)和
[实时转录](evidence/serve-icl-realtime-delivery-20261119/README.md)已有交付记录。
[音频计划](SERVE_NATIVE_AUDIO_2026-11-17.md)保留语速、风格和多接口组合的阶段记录。
听感与相似度还需人工验收。
当前设备的长稳命令和检查点见[长稳入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。
计划预检和短验不提供 24 小时运行结论，实跑由用户安排。

实时语音会话设计已纳入[Orator参考记录](evidence/serve-orator-reference-20261119/README.md)，
固定来源为[Orator d456d838](https://github.com/thomas-hiddenpeak/Orator/tree/d456d8381e76787d7907f31d8cdd8f59450fe717)
（AGPL-3.0-or-later）。当前仅研究时间轴、流水线及终态设计，未移植其
源码，也不构成发行或运行依赖。
