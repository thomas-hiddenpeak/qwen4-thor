# #1655 原生主备服务候选与双容量业务

2026-12-28，Jetson AGX Thor，L2。[两份候选清单](candidates.json)已实际生成。
在机登记仍为 rev796，意图 STOPPED。未签发托管业务验收、自动接管许可或设备登记。
本地私有目录含客户策略，不可公开上传。保留 rev796、rev794、原状态和原始采样。

| 服务包 | 清单 SHA-256 | 来源 |
|---|---|---|
| 主 | `f307ba676956428ccf77cd95e2c433341d732084c4d164140f50a562cc137414` | `f09a55ad7a` |
| 备 | `3b33dd378f9e95e2c261817a768cac458798f58e559537b68bdaec3cd47531b0` | `b006a0f3ab` |

来源为[独立构建快照](../native-release-pair-20261228/source.json)，
试验驱动基于主线 `1d853c2b1`。程序继承[先前审核](../native-release-pair-20261228/README.md)。
外置封包工具单独构建，使用原控制构建七份已审核的程序摘要。
不更换引擎、控制或 Live 程序。重新核验旧包四份历史资格和全部业务结构。

## 实机对照

[审核表](review.json)保留两组独占租约的摘要、各次进程和文件身份。
每组以主常规、备常规、主轻量、备轻量顺序运行，每次等连续四个一秒采样，
沿用原 120 秒、2 GiB 服务余量和 512 MiB 预检余量。每次检查实际准入、
模型身份、设备意图、进程回收、监听端口和 CUDA 分配清算。物理内存硬限仍待 R08。

| 受影响业务 | 模型启动 | NVML | 结果 |
|---|---:|---:|---|
| 原生 TLS 与 WebRTC | 4 | 162/162 | Node SDK 7.47.0 四次 201，实际 OPUS 协商、会话开始和关闭，Chat 四次回答 42。两个轻量档分别恢复常规档会话，异租户 404 |
| [应用](lease.json) | 4 | 190/190 | 20 次 TLS 业务请求均为 200。严格 JSON 返回 42，真实文档工具续答均为 2265eb26d4cb，32 维向量通过范数检查，未标注视频首红尾蓝 |

四份 Live 各从同一留存中断对象开始，Beta Responses 由修订 5 变 6。
完整输出与原有事件前缀保持不变，异租户 404。只追加一次 `response.failed`，
错误码 `server_error`，错误类型 `background_execution_interrupted`。
录制选项仅核对生效，未评估录音听感。外置驱动提供本机鉴权、使用量恢复和接入决策。
尚未在正式监护器下做故障切换。

上一轮 [容量](../native-capacity-proof-20261228/README.md)试验沿用旧启动参数，
其中三个 Live 程序摘要来自 rev796。该轮未调用它们。保留其 SDK、Shell 和实际容量
证据。新业务准备先按全部参数相等检查并拒绝。独立核对两套新旧文件后，
只允许 `--live-worker-sha256` 从已核准旧值变为实际新值。应用轮逐一核对真实进程参数，
仅归一化引擎路径、试验端口和私有状态、策略路径。Live 轮另显式打开录制。

## 资格和复核

每档由 16 项保留内容、7 项本次应用内容、1 项本次 Live 内容组成。
旧包身份和每档源文件摘要保留在记录中。保留项逐字段与旧包比对，包含语音、
转写和实时语音历史。双工存档按原格式解包后使用原业务校验器。
相关既有[对齐](../native-wordbreak-20261224/README.md)、
[FLAC](../native-flac-20261227/README.md)和[通话音频](../native-sip-audio-20261227/README.md)
各有独立证据。没有把历史语音或三方线路记作本轮实测。

首次封包遇到进程参数数组与状态字符串上限。按数组及原 128 KiB 文档合同处理，
不改通用元数据上限。第一次形成的双包可通过读取器，独立业务检查发现
`prompt-voice-capacity.json` 缺失，拒绝采用。修正后逐档核对旧摘要与音色内容，
明确复用该摘要，其他 Live 记录取自新试验。两次重建 40 份文件逐件一致。
两个包均通过自身的 `service verify-profiles`。48 个拒绝用例见[清单](candidates.json)。
独立评审发现请求与结果的对应关系缺少核对。旧工具错误接受修改严格模式并重新计算摘要的输入。
修正后用[固定请求](../../../tools/serve_recovery/profile_requests.py)和原始视频核对请求，
从首轮助手消息、工具结果和原请求重建续答，校验请求策略、顺序和内容。
仅重跑封包侧检查。此次重建与修正前两包的 40 份文件一致。
另有[旧合同复核](host.json)和[启动库清单](startup.json)。22 个 ELF 的直接依赖
与原件一致。系统动态加载器在空环境下解析到 39 个不同库。此清单不包括按需加载、
插件和短时子进程。运行隔离和后续托管资格仍需单独核实。

## 复现范围

公共复核使用 `python3 -IB docs/evidence/native-live-proof-20261228/verify.py`。
私有实物复核按[封包说明](../../SERVE_ACCESS.md#生成隔离的原生主备服务候选)执行。
重用旧控制构建时，在[旧链接命令](../native-capacity-proof-20261228/README.md)
的容量对象后加入同一版本的 `native_business_pack.cpp.o` 和 `native_service_pack.cpp.o`。
审核输入必须通过包外渠道独立取得。留存工作区以 `.q4t-work/native-live-proof-20261228`
为根，`trial-1` 对应 Live，`trial-2` 对应应用，`pair7` 对应最终候选。
相同清单的旧重建副本可按需从原始审核输入重建。

`live.py.txt`、`flight.py.txt`、`business.py.txt` 和 `review.py.txt` 是实测驱动快照。
需原始夹具、历史对象和 SDK 环境。仅供开发复核，不能用它们启动生产服务。
新测量必须使用新目录、独占 GPU 驱动及新审核，禁止覆盖原始回执。
实物核对还可以使用

```bash
python3 -IB tests/managed_generation/native_service_pair.py \
  "$control_pack" "$capacity_evidence" "$live_dir" "$application_dir" \
  "$primary_images" "$fallback_images" "$previous_primary" "$previous_fallback" \
  "$new_pair" "$out/service-pair-check.json"
```

回退时继续使用原登记。封包失败时保留私有半成品，后续使用全新路径。
