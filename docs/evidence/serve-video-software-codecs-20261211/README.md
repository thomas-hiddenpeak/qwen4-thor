# HEVC Main 与 AV1 文件输入

原生 Responses 使用了两段 3 秒的视频，每段 12 帧。上传的 HEVC 从红变蓝，内联 AV1 从蓝变红。两段视频使用中性文件名，提示只询问首尾颜色。主程序和回退程序的标准、轻量配置均答对两段视频。四次预计数和生成用量都是 975 个输入 token。四次删除上传原件后，截断视频分别返回 400。详见[实际请求记录](device.json)。

可以用 Python 检查保存的 JSON 和 SSE 响应。另一个命令用 GStreamer 软件解码这两份实测输入，将全部帧的每个颜色通道与原始 RGB 值比较。

```sh
python3 -IB docs/evidence/serve-video-software-codecs-20261211/verify_device.py
python3 -IB docs/evidence/serve-video-software-codecs-20261211/verify_inputs.py
```

本机已分别验证 MP4 hvc1、MOV hev1、WebM AV1 和 MP4 AV1 的真实像素与时间戳。单独缺失解码插件时，另一种编码与 H.264 仍可处理。已冻结快照可在原文件删除、解码器不可用时回放。主程序和回退程序可从各自的公开前置提交和随附 Git bundle 独立还原。[CPU 对照](cpu.json) · [源码与构建身份](build.json)

两份封装服务分别通过自己的正式入口重复了两段视频的请求，正常停止后进程均已回收，端口可重新绑定。可离线复核各自的 HTTP、SSE 和回退记录。[受管服务记录](managed.json) · [发行包身份](packages.json)

```sh
python3 -IB docs/evidence/serve-video-software-codecs-20261211/verify_managed.py
python3 -IB docs/evidence/serve-video-software-codecs-20261211/verify_packages.py
```

Python 客户端使用 `files.create` 上传 HEVC，之后把返回的文件 ID 交给
`responses.input_tokens.count` 和 `responses.create`。内联 AV1 作为
`input_file` 传入，`file_data` 是原始 WebM 字节的 Base64。流式调用逐条
读取 `response.output_text.delta`，并在 `response.completed` 取得完整答案。
截断文件返回 `BadRequestError`，可从 `code` 读取 `invalid_file_video`，
从 `param` 定位到 `/content/0`。

四版官方 Python SDK 在本机 HTTP 回放了两份程序的 36 份原生及受管服务回包。
每版均检查了实际上传字节和内联视频、输入计数、JSON 答案、SSE 顺序和终态、
文件删除及截断错误。复核时，将下列命令的 `sdk-plan.json` 替换为本机清单。
清单的 `sdks` 对象将 `python-2.8.1`、`python-2.33.0`、`python-3.42.1`
和 `python-3.55.1` 映射到各自的 Python 可执行文件。 [SDK 回执](python-sdk.json)

```sh
python3 -IB docs/evidence/serve-video-software-codecs-20261211/verify_python.py --sdk-plan sdk-plan.json
```
