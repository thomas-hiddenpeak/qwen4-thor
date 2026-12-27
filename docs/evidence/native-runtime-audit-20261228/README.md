# #1655 主备候选的按需依赖与进程隔离

2026-12-28，Jetson AGX Thor，L2。基线 `81d9fe409`。
[主备候选](../native-live-proof-20261228/README.md)的两份清单和程序未变。
[本机记录](host.json)与[工作进程结果](probes.json)覆盖两份实际目录。
本轮零模型启动，无 HTTP 负载。设备保持 rev796、STOPPED。未签发自动回退、
托管服务验收或登记许可。

## 实测边界

| 每个包的入口 | 结果 |
|---|---|
| 用户程序与评分 | 两包互为对照，比较工作区和程序回放，含拒绝用例共 55 项。每包 71 次 Python、34 次程序工作进程，覆盖两个方向 |
| 原生 Shell | 22 项拒绝和 5 项压力检查。单文件、双文件、反复申请释放、超出 32 MiB 拒绝整次写回、新进程继续正常执行 |
| 文件与语音 | 实际引擎分别处理 VP8、WAV、MP3 和旧版 Word。保留生产资源代理、进程回收和内核隔离。CPU 驱动仅将测试父进程的自执行目标换为相应引擎。核对私有协议、文件签名或长度。视频内容复用原业务验收 |
| WebRTC、SIP | WebRTC 三种音频编码 OPUS、PCMU、PCMA 分别验证本机双向音调、数据通道和回收。无插件时拒绝。SIP 四项包含三种编码和无插件双向通话。首次测试在导入后才传 SIP 路径，跳过四项，驱动拒绝计入。修正导入顺序后两端均无跳过 |
| TLS | 两份实际 ingress 用原短验的私有配置各执行一次 `--check-tls`。初次读取成功，无遗留读取器。没有证书或配置进入本目录 |

开发端只跟踪本次合成任务的子进程。独立评审发现按文件名排除测试程序会漏掉额外进程。
补充[执行序列复核](executions.py.txt)，逐组验证路径、参数、每个进程的完整执行序列与次数。
原始六组记录共 309 次成功执行，仅两次启动 Python，分别为工作区和媒体测试驱动。
提取夹具时 `tar` 在找到系统路径前有 14 次路径查找失败，均未执行。线程映射按组核验。
在内存中注入额外解释器、同名异路径、执行序列和线程库错配等 10 个反例，全部拒绝。
没有额外模型或媒体运行。274 个用户程序、Shell 和编解码工作进程均先设置
`no_new_privs`，再安装 seccomp。两组对应程序的已识别映射相同。
Python 动态库和 Python 扩展只出现在用户 Python 工作进程。
QuickJS 静态编入程序引擎，其执行范围另见[工作区源码与验收](../native-workspace-20261227/README.md)。
文档转换读取了 Office 组件描述，加载了原生 JVM 桥接库，未观察到 JVM 或 Python 运行时。
未发现服务自有脚本参与以上路径。驱动、SDK、对端和软件包提取均属外部研发工具。

[来源清单](origins.json)记录 271 个已识别的可执行文件映射所对应的不同文件、
原生 GStreamer 插件扫描程序及单独核对的系统 NVML 库，合计 273 个文件、
172 个软件包。每项列出程序摘要、安装包版本、源码包名和发行版许可声明文件摘要。
NICE 使用已核对的发行版归档，其他文件按设备实际安装记录。没有重新分发这些库。
NVML 只核对文件身份，不调设备。WebRTC 对端和工作线程合并计入的库单列，
未据此断言其线程归属。SIP 每侧各一次映射因进程禁止转储而看不到路径。
保持该保护，单独核对 SIP 映像中的固定 Opus 路径、[既有库摘要](../native-sip-audio-20261227/host.json)
和双向音频。路径未观测的两条仍单独记账。此项覆盖列出的工作负载，
不能证明任何未来请求下的全量依赖或整机内存硬上限。

## 正式交接前

主机未安装 `gstreamer1.0-nice:arm64`。实测使用与前一轮 Live 一致的已核对
Ubuntu 24.04 插件，独立目录仅放行本次软件音频模块。
[托管执行入口](../../../src/service/native_managed_exec.cpp)自行构造环境，不能假设
研发进程指定的插件目录在托管重启时仍生效。设备模拟只新增
`gstreamer1.0-nice:arm64=0.1.21-2build3`，零升级、零移除。没有改动系统。
正式交接须在预定媒体环境中复核实际托管入口的 WebRTC 发现、隔离与回退。
未准备该插件时，保留[相应业务降级](../serve-live-managed-workers-20261123/README.md)，
不能据此签发此次完整设备交付。原登记、旧包、原始租约和策略保持可用。

## 复核

公共离线检查执行 `python3 -IB docs/evidence/native-runtime-audit-20261228/verify.py`。
文件末尾带 `.txt` 的驱动是本轮测试快照，原名和摘要见 `host.json`。
仅供开发复核。私有根目录为 `.q4t-work/native-runtime-audit-20261228`。
使用原始记录时只复核摘要，不要覆盖任何输出。跟踪器来自已核对 Ubuntu arm64
软件包 strace 6.8-0ubuntu2，提取到工作区的 local 目录。未全局安装。
跟踪的原始文件含本机路径，禁止随证据发布。

新测量使用新的私有副本。先核对两份清单及程序，使用普通账户、完整断言、
系统工具、原生引擎、已授权夹具和专用的只读测试配置。所有编译和输出均在
`.q4t-work`。[插件夹具](../../../tools/serve_live/webrtc_fixture_plugins.py)优先使用系统插件。
已安装 NICE 的环境应另录部署结果。要回放历史夹具须使用原始环境。
原采集路径、文件描述符号、程序参数、归档工具查找次数均用于复核本轮记录。
现场发生变化时须重新核验，不能直接沿用本轮执行清单。以下为本轮调用顺序，`d`、`pair` 和 `peers` 均为绝对路径。
前者指向恢复原名的测试快照和本地跟踪器，`pair` 指向同级
`native-live-proof-20261228/pair7`，`peers` 指向 `serve-live-20261123`。
过期凭据需要新的独立 TLS 资格。不要在生产目录执行测试或将其作为启动条件。

```bash
umask 077
local_dir=.q4t-work/native-runtime-audit-20261228
bash "$d/capture.sh" work1 python3 -IB "$local_dir/workers.py" "$pair" "$local_dir/work1/report.json"
bash "$d/capture.sh" media2 python3 -IB "$local_dir/media.py" "$pair" "$peers" "$d/media2/report.json"
bash "$d/build-codec.sh" 1
bash "$d/check-codec.sh" 1 1
bash "$d/check-tls.sh" 1
python3 -IB "$d/collect.py"
python3 -IB "$d/origin.py"
```

前一轮生成的 `pair4`、`pair5`、`pair6` 共 120 个临时文件已归档。
在原工作区从项目根执行
`python3 -IB .q4t-work/native-live-proof-20261228/archive-pairs.py restore`
可在原路径全部为空时按需还原。现用 `pair7` 和两组实测记录不在归档中。
