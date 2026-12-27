# SIP 语音与电话按键的 C++ 处理

2026-12-27，#1644，L2，Thor CPU。源码交付，设备继续使用 rev796。
[回执](host.json)固定未替换的引擎、信令和 WebRTC 摘要，记录新媒体程序、系统
Opus 库、直接链接、检查拒绝原因和测试名。`python3 -IB docs/evidence/native-sip-audio-20261227/verify.py`
可复核记录。复核本身不发起通话。

## 现场和结果

* 使用 g++ 14、C++23 和 `-Wall -Wextra -Werror` 构建三个通话目标。媒体编译
  与链接指令没有 GStreamer 或 GLib。C++ 引擎封装器在空搜索路径下封包并复核。
  四个输入与候选逐字节相同。最初收集指令的 PATH 缺少 Ninja，改用构建缓存中
  的绝对路径读取，未重做封包。
* 使用仅有回环接口的独立网络命名空间，添加中继夹具的测试地址后降回普通用户，
  不连接外部电话。将 `Q4T_SIP_MEDIA_WORKER`、`Q4T_SIP_WORKER`、
  `Q4T_SIP_WEBHOOK_WORKER` 分别指向候选目录中的媒体、信令和引擎，按
  [信令记录](../native-sip-20261227/README.md)提供隔离地址、SDK 和独立 SRTP 对端。
  在该环境中执行 `python3 -B -m unittest -v tools.serve_live.test_sip_{media,dtmf,dialog,outbound}`。
* 首轮 44 项中两条旧断言失败。移除所有插件后仍能协商 PCMU，缺少按键生成器时
  仍能协商电话按键。保留两条缺插件场景，改为检查真实双向加密音频、按键结束回执
  及 PCMU 进程的加载记录。新增无系统 Opus 的协商向量、单帧后持续静音、
  扩展头与填充下的乱序和序号回绕。最终 **47 项通过，无跳过**。
* 复用原有 SRTP 与 SRTCP 实现，保留固定对端和密钥保护。独立对端验证双向
  PCMA、PCMU、Opus 音频频谱、报告、两种时钟、切换格式、错误密钥及重放。
  [RTP 与 RTCP](https://www.rfc-editor.org/rfc/rfc3550)、
  [电话事件](https://www.rfc-editor.org/rfc/rfc4733)、
  [Opus 载荷](https://www.rfc-editor.org/rfc/rfc7587)是实现参考，未作完整协议认证。

## 发行条件

源码版电话媒体已去除 GStreamer 和 GLib。原插件间接使用的系统 Opus 编解码器
仍由隔离进程从系统路径加载。发起协商会探测它，收到仅有 G.711 的提议无需它。
未找到时不宣告 Opus，不将其他编码伪装成 Opus。直接 ELF 列表仅含平台库，
强化后的通话程序检查仍拒绝加载器导入。三个通话程序各自未通过严格发行要求。
主备资格、模型业务、真实运营商和持续运行未在此轮验收。没有切换设备。
回退可整体还原本次改动并重新构建，原登记与既有封包未改动。
