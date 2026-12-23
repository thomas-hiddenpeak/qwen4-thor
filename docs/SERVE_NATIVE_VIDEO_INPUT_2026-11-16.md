# 原生视频文件输入闭环

2026-12-14 的源码已声明 MKV。文件名、MIME 和 EBML 标识用于选路，派发前还须在封装边界内找到已识别的文档类型和视频轨。已在 CPU 验证 H.264、HEVC Main、AV1 以及可从末帧推算时长的 VP8、VP9。原生 TLS 实测覆盖 H.264 内联和 VP9 上传。MCP 接受标准类型和旧别名，受控 Dropbox 下载缺少媒体类型时可按扩展名推断。rev782 尚未包含这批更改。[原件、边界与离线核验](evidence/serve-matroska-input-20261214/README.md)

2026-12-14 的 L2 候选允许 WebM 省略总时长。已收齐的文件必须能从压缩包得到末帧结束时间，并由解码器复核。六色和红转蓝 VP8、VP9 已核对，尾块不完整或末帧缺少时长时仍拒绝输入。[时间轴、文件和流式读回](evidence/serve-webm-timeline-20261214/README.md)

2026-12-13 的 L2 候选补齐可省略 `ftyp` 的 QuickTime 视频。无标记输入须有完整顶层电影元数据和媒体数据，复用既有帧数、像素、取消、期限和轨道呈现合同。受控 Dropbox 下载和实际 Files → Responses 已验证。该项旧式 MOV 后续已由 [rev780 两包交付](evidence/serve-observer-mov-release-20261213/issued.json)。 [对照、真实回包与使用边界](evidence/serve-quicktime-legacy-20261213/README.md) · [Apple QuickTime 规范](https://developer.apple.com/documentation/quicktime-file-format/file_type_compatibility_atom)

本项继续A07/A10/A11与Q01—Q03。rev134已发布服务端只处理调用者提供的
video_frames，MP4容器解码在客户端Python示例中。MCP下载的video/mp4
目前进入input_file，通用文档解析不能替代视频准备。该缺口必须实现，
不以字节传输、文档披露或不支持声明结案；默认rev134保持。

## 固定合同与实施顺序

1. 原生有界codec worker：实际识别MP4/WebM容器，以固定软件解码组件
   取得帧、尺寸和原始PTS；采样策略和时长必须明确，不能将采样帧声称
   为完整视频。复用已有独立worker、父死退出、期限/取消、进程回收和
   容量槽，不运行外部Python/ffmpeg程序，不自动切换到硬解码。
2. 统一文件准备：标准input_file与MCP视频共用取得/提取路径，输出
   实际PNG帧、时间戳和来源/codec身份；复用持久快照，重启续接不重新
   下载或解码。进入现有模型video_frames处理，不能用无时序的散图
   冒充视频；补齐Responses工具角色和token计数/生成一致性。
3. 资源与失败边界：源字节、边长、时长、扫描帧/像素、输出帧/字节、
   worker内存/CPU和wall deadline分别有上限，进入跨工具共享预算。
   缺库、畸形、过量、取消和超时只影响该准备请求；未回收worker继续
   占槽，核心readiness和健康模型不能因此停止或重启。
4. 验证与交付：成组冻结针对性CPU，使用本机生成的真实MP4/WebM，
   覆盖颜色/帧顺序/PTS、损坏、缺库、预算、取消、快照续接与业务接线；
   然后做必要的有界SDK/GPU业务、恢复资格及可回退发行。实际云账户
   资料仍独立验收，不把本机文件称为Google/Dropbox真实账户证据。

## 依赖与已有实现

现有GStreamer 1.x系统库与软件插件可承担容器/codec；本机具备
qtdemux、Matroska、OpenH264和VPx插件。新增使用应仅发生在视频worker，
不链接为核心启动依赖，不以随包携带外部程序替代原生实现。代码应
固定允许的库/插件与载入路径，记录实际身份，隔离解析不可信字节。
缺失时返回视频请求错误，普通文字和已准备快照不应受影响。

复用已有FileExpansion、InputSnapshotStore、MCP资源冻结和共享准备
预算，扩展所需的数据合同；现有普通文档/图片和原视频processor的
数值合同保持。原生CPU codec并非Jetson硬解码验收，也不扩大视觉并发。

官方参考：[appsink](https://gstreamer.freedesktop.org/documentation/app/appsink.html)、
[OpenH264解码器](https://gstreamer.freedesktop.org/documentation/openh264/openh264dec.html)。
实现、构建、CPU与GPU状态分别记录；全部master仍active。

## 当前进度

[worker CPU证据](evidence/serve-native-video-worker-cpu-20261116/README.md)：
13项不同C++最终通过，完整引擎零警告，原生固定软件H.264/VP8/VP9已
验证真实颜色与时间。线程累计创建限制复用既有内核通知broker，
不是仅约定线程友好使用；CPU/地址空间/输入输出上限分别生效。
默认与GPU未动，统一输入、快照、共享预算及实际业务尚待完成。
旋转/非方形像素等实际格式组合要保留为后续核对项，不能宣称所有
MP4/WebM变体已经兼容。硬解码和视觉并发仍不扩展。

[统一接线CPU证据](evidence/serve-native-video-input-cpu-20261116/README.md)：
38项不同C++、1项实际CLI策略封包及7项来源负控最终通过，完整引擎
零警告。候选已接通来源/PTS快照、Files与MCP、工具角色、计数、审核、
私有程序结果载体和跨入口零余额；原件删除或缺codec不会触发再获取。
下一步实际SDK/模型业务及恢复发行；旋转/非方形像素组合仍需完成。

## 帧显示区间修复

真实工具续答暴露PTS与结束时间表达缺口。当前开发将源buffer的实际
时长通过同一segment映射到流时间，保存与验证每帧显示区间，投影为
[start,end)；未知时长保持unknown，不从容器总时长推测。v1转换记录
仍可离线恢复，v2保留时长；视觉processor的帧/时间合同不改。
GStreamer的PTS是显示时间，duration可未知；参见
[buffer时间语义](https://gstreamer.freedesktop.org/documentation/gstreamer/gstbuffer.html)
与[segment流时间映射](https://gstreamer.freedesktop.org/documentation/gstreamer/gstsegment.html)，
2026-11-16查阅。业务修复仍须原请求短验，不以模板描述改动代替通过。

## rev142 实际交付

本阶段真实业务、媒体主轻资格、受控RAM压力主轻主、精确保留包及
整树版本恢复均通过，已可回退发行到rev142，服务保持STOPPED。
见[发行证据](evidence/serve-managed-vision-delivery-20261116/README.md)
和STATUS的逐项实际证据。早期候选/待验记录保留时间语义；当前状态
以本段与STATUS为准。旋转/像素比例、缓存/分块prefill及其余总计划
缺口继续；不扩展硬解码/视觉并发，不冒称云账户或长期稳定通过。
