# Responses 原生音频短验

显式传入 `q4t_audio={"format":"pcm16","voice":"Ryan"}` 后，原生 Responses 使用自己的文本回答调用同一请求下的 TTS。四版 Python 和两版 Node SDK 均定义了两种音频和两种转录事件。它们的创建方法都没有命名的音频选择参数。项目在普通和多代理 Responses 创建协议里发布了此扩展，服务通过 `/v1/capabilities` 公布可用性。[固定版本合同](request-contract-before.json) · [调用示例](../../../tools/serve_responses/README.md#spoken-responses)

| 检查 | 实测 |
|---|---|
| 原始音频和真实文本 | Python 3.55.1 通过 TLS 创建流。9 个音频片段组成 72,960 字节的单声道 24 kHz PCM，时长 1.52 秒。原回答和音频转录均为 “Hello, world.”。同一设备的独立 ASR 只收到 WAV，返回 “Hello world.”。 |
| 六个客户端、存储和续读 | 其余三版 Python 和两版 Node 以同一 ID 读取。所有客户端收到相同的 24 个事件、声音摘要和转录。序号 8 后续读的 15 帧逐项一致。其他租户和未存储的响应都返回 404。 |
| 取消、预算和既有 Chat | 收到首个实际音频片段后取消后台请求。保留 33 个原始事件和已执行用量，最终状态为 `cancelled`。20 token 的请求在耗尽可用语音帧预算时返回 `incomplete`。普通 Chat 和 Responses 的同一句回答均为 103 个输入、310 个输出 token。独立非流式 Responses 也返回了可解码的音频。 |
| 设备和范围 | 成功租约 75.248 秒，1 次候选启动，20 个公开请求，75 次严格 NVML 查询全部成功。程序以 0 退出，三个监听端口均释放。登记为 rev764，测试前后均是 `STOPPED`。 |
| CPU 和声明 | 8 个 Responses 用例、8 个共享 Chat 音频用例、7 个请求合同测试通过。另用发布的 JSON Schema 核验了 5 份实际资源和 99 个事件实例。 |
| 累计矩阵 | 在先前 49 种真实事件的基础上新增 4 种，累计 53/59。余下 2 种受托管 shell 输出和 4 种真实图像生成事件。 |

首轮夹具给 Python 3.55.1 导入了错误版本的 HTTP 传输包，在创建 Responses 前退出。第二轮严格监控在 `compute_v3[0]` 查询时超时并中止候选。监控恢复后，第三轮沿用原标准通过。三次租约均释放，前两次保留各自的原始退出记录。[历次运行](attempts.json) · [成功租约](gpu-lease.json)

原始 HTTP 内容以 `wire.json.gz` 保存，包含音频、转录、权限错误和独立 ASR 的回包。复核可执行 `python -IB docs/evidence/serve-responses-audio-20261212/verify.py`。数据来自单一候选和 rev764 的主容量配置。发往设备的双包资格留到下一次综合发行。[原始回包](wire.json.gz) · [客户端结果](readers.json) · [设备结果](execution.json) · [事件矩阵更新](coverage.json)
