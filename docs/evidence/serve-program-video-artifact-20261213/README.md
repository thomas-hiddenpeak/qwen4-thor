# 程序化工具交付二进制视频文件

rev776 的程序化 Python 在容器里读取项目 MP4，写出带标记的 1,888 字节视频。严格 JSON、文件引用、两次下载和持久回放均与原件核对。其他租户请求已有及缺失文件均得到 404。成功短验用了 1 次模型启动、9 个 HTTPS 请求，取得 41 个流事件，设备租约 173.1 秒。 使用现有的程序化工具、文件存储和原生 TLS，实际客户服务保持停止意图。

输入是仓库中的 6 秒 H.264 夹具，共 12 帧。工具通过二进制模式读取原视频，追加一个 MP4 free box，得到单独的输出文件。两次下载的每一个字节均与独立构造的对照匹配。源文件和输出的帧数、时长、编码以及画面尺寸已经用 ffprobe 检查。图像与视频生成方法继续等待相应后端。 [源文件](../../../tests/fixtures/file_video/transition.mp4) · [CPU 对照](prepared.json) · [客户业务回包](http.json.gz) · [设备回执](result.json)

首次请求在 120 秒的客户端等待时间用尽时已生成 127 个 token。服务记录 client_disconnected，退出时端口已释放，13 份受保护状态一致。复验只将这条流式请求的读取等待调至 360 秒，按服务时间戳在 139 秒完成。整次设备检查仍限时 480 秒。两个独立租约各启动一次模型。 [首次请求、客户端与原始失败](first-attempt.tar.gz)

离线检查命令为 `python3 -IB docs/evidence/serve-program-video-artifact-20261213/verify.py`。实机沿用前例的[设备驱动](../serve-program-file-citation-20261213/device.py)，将其与本例的 [business.py](business.py) 置于同一构建目录，通过独占租约传入 [rev776 登记](../serve-integrated-recovery-release-20261213/issued.json)。 发行程序和两份包沿用本次登记的身份。
