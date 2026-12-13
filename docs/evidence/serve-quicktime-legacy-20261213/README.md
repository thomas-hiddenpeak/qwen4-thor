# 无 ftyp 的 QuickTime 视频输入

rev778 的两个程序会拒绝没有 `ftyp` 的自包含 MOV。Apple 将文件类型兼容原子列为可选。候选使用同一个有界顶层原子解析器识别电影与媒体数据，并将轨道、显示变换和帧交回既有的隔离解码进程。Dropbox 返回通用二进制类型时按文件扩展名恢复 QuickTime 类型，MCP 投影保留 `.mov`。私有账号的授权与实物读取仍在供应商验收队列。 [Apple 格式规范](https://developer.apple.com/documentation/quicktime-file-format/file_type_compatibility_atom) · [原生程序与源码差异](native.json)

| 核验 | 实际结果 |
|---|---|
| 原版与候选 | 三项新合同在 rev778 主包源码失败。候选通过 9 项定向合同及 4 项既有对照，其中包括 HEVC、旋转、多轨、PNG 像素、PTS、WebM、取消、损坏输入和受控 Dropbox 下载。 [原失败](before.log) · [候选](after.log) · [对照](controls.log) |
| 独立解码 | 从项目红蓝片段按原码流重封装为 MOV，将首个 20 字节原子等长改成空闲原子。两份输入均为 6 秒、96×64、12 帧；PTS、逐帧 RGB 以及全片 221,184 字节 RGB 的 SHA-256 相同。 [两份原件与像素记录](pixels.json) |
| 公开 HTTPS | 截断输入返回 400。带标记输入直接生成 JSON，无标记输入经 Files 上传、SSE 完成、按 ID 读回。两次实际回答均为开头红、结尾蓝。7 个请求、2 次生成、20 个有序流事件；同一请求形态下两份文件的预估分别为 986 和 992，与各自生成回报逐项相等。 [原始回包](http.json.gz) · [业务回执](result.json) |
| 首次短验 | 四个请求后，驱动错误地要求不同源摘要得到相同的 token 数，在生成前退出。普通请求的计数为 864 和 870。项目会把摘要呈现给模型；原生分词器对两个元数据片段分别计出 67 和 73 个 token。补验使用与生成相同的 schema 和 reasoning，对每份文件分别核对实际用量。 [首次失败与清理](first-attempt.json.gz) · [独立分词结果](token-identities.json) |
| 设备 | 两次独占租约分别为 33.8 秒和 37.8 秒，各启动一次同一候选。补验只观察到候选模型使用 GPU，监控已回收；两次结束后端口可用，13 份客户与恢复状态相同。设备继续登记 rev778、STOPPED。 [补验租约](lease.json) · [原登记](../serve-tools-stream-release-20261213/issued.json) |

从仓库根目录运行以下命令可复核归档。候选从 rev778 主包原生源码生成，1,152 项协议输入中包含新增的容器头文件；与原主包的差异固定在 7 个协议输入。设备驱动复用已验的原生 TLS、独占租约及清理流程。 [业务驱动](business.py) · [复用的设备驱动](../serve-response-idle-20261213/device.py)

```bash
python3 -IB docs/evidence/serve-quicktime-legacy-20261213/verify.py
```

用设备上的 `ffprobe` 查看时间戳，或用 `gst-launch-1.0 -q filesrc location=capture.mov ! qtdemux ! h264parse ! openh264dec ! videoconvert ! video/x-raw,format=RGB ! filesink location=frames.rgb` 在构建目录复核像素；对 `source.mov` 使用相同命令。模型的分词输入片段可从分词记录交给 `tools/serve_reliability/tokenizer_probe.cpp`。这些工具用于交叉核对。生产执行继续使用已有的原生工作进程和软件解码组件。
