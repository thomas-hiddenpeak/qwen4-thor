# 原生服务持续运行验收

> 研发脚本按原路径从[配套工作区](../../docs/DEVELOPMENT_WORKSPACE.md)根目录运行。
> 已签发任务和设备操作使用原版工具与操作目录。临时工作区不能用于签发或登记。

已登记设备请使用[长稳交接中的固定入口](../../docs/DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。
它绑定对应服务包、操作脚本和检查点。以下说明用于开发和准备新计划。

## v29 原生管理器

rev798 使用 `managed_stage.py` 驱动真实 `bin/q4t service managed-run`。Python 与
Shell 只在外部验收端使用。在线控制通过独立状态和私有回环网络完成。先核对原生
主备、只读核准、生产停机、版本周期及前代音频见证。开发人员可按[实机记录](../../docs/evidence/native-soak-20261228/README.md)
准备绑定提交的独立工作区。不要把自建计划当作已登记的交接入口。

控制器按正常方式执行一次内部自检。驱动重读操作端指标，核对一条成功请求、空闲槽与
工作进程回收，再发送业务。全阶段独占 GPU，检查同一 NVML 工作进程的逐次回复和退出。
运行中断保留现场，不能清理后在原目录重跑。已准备的 day 仅由用户启动。

## v28 历史入口

`native_stage.py` 直接使用精确原生服务包和 outer/Guardian，
不创建systemd unit，不使用nginx。14项CPU已通过；实际short接受状态
以[STATUS](../../docs/STATUS.md)为准。24小时由用户显式执行，agent只
运行short。完整合同见[原生交接计划](../../docs/SERVE_NATIVE_SOAK_2026-11-16.md)。

在干净且已提交的工作区，为当前包准备两个不同目录；prepare/check
不启动模型，不改变实际默认及生产服务状态：

```bash
python3 -B tools/serve_soak/native_stage.py prepare --profile short \
  --package build/service --output .q4t-work/operator-native-soak/short-01
python3 -B tools/serve_soak/native_stage.py prepare --profile day \
  --package build/service --output .q4t-work/operator-native-soak/day-01
python3 -B tools/serve_soak/native_stage.py check \
  --plan .q4t-work/operator-native-soak/day-01/plan.json
```

如果发行包复用先前构建的原生程序，在 `prepare` 时可传入 `--native-source-commit <完整提交哈希>`。该提交须为当前源码的祖先。准备和后续检查会逐一核对该提交中的原生文件，控制代码与当前服务包仍逐文件核对。同一参数也适用于 `tools/serve_recovery/cold_acceptance.py prepare`。

冷启动和长稳准备都会先核对本次工具要读取的项目文档、源码和封包。输入缺失时，补齐后可重用同一输出路径。初始化或写入计划发生异常时，程序会尝试把本次现场保存在同级 `<输出目录>.failed-*` 目录，并在异常信息中记录结果。长稳交接文件先于可执行计划落盘。已成功的计划使用原路径继续检查。

选择新的目录保留每次计划；来源/包/默认变化会拒绝旧plan，不删掉旧
execution重试。已接受short且你准备好长时间占用GPU后，显式执行：

```bash
python3 -B tools/serve_soak/native_stage.py run \
  --plan .q4t-work/operator-native-soak/day-01/plan.json
python3 -B tools/serve_soak/native_report.py \
  --output .q4t-work/operator-native-soak/day-01
```

run自己启动严格GPU guard并把原锁交给原生服务，不额外套另一把锁。
它前台运行；不自动重放请求或工具。day为24小时，每60秒一组JSON、
SSE、schema、真实文档工具和SSE续答，共1440组/7200业务生成加1自检；
保持当前alpha配额。第1小时60组/300请求只写独立检查点，不宣称day
通过。short为60秒/3组/15业务生成加1自检，最多600秒/1模型/0探测。

发行包包含 TTS 和 ASR 时，准备命令可加 `--audio`。首轮和每个整小时
将实际合成的录音送回 ASR。含请求级采样器的包交替使用已验收的中文快读、
慢读 WAV，较早包使用原英文 MP3。音频 day 首小时 304 次、全天 7,250 次
业务请求，另有一次自检。音频 short 用 19 次业务请求和一次自检。
具体命令见[音频交接](../../docs/SERVE_NATIVE_SOAK_2026-11-16.md#音频交接)。

progress.json只作进度，不能证明进程仍活着。计划目录handoff.json
包含绑定原包/原私有状态的确切status和stop命令；终端丢失时执行其中
的stop，再核对status。只操作这个验证服务，不能按旧PID批量kill。
驱动/证据/外层监控失败保留原始记录，ENV_ABORT不等于核心模型故障；
不要清空锁或recovery标记。正常结束需原生STOPPED、整树/端口/锁清理，
并通过原始wire和工具来源、连续监控日志、计数/资源及密封文件复核。

report只读，不启动模型。内存增长只描述原模型进程，RSS与RssAnon
相互重叠；不声称统一DRAM硬上限。短验也不声称24小时或无限期无泄漏。

### 核对每轮业务和运行时间

新版入口在申请设备前按所选模型重建四份固定请求。报告逐轮从原始工具响应
和计划中的项目文档摘要重建第五份续答请求。只有驱动生成的请求 ID 和
取消令牌可以逐次变化，两者都必须唯一。请求记录来自 HTTP 发送前保存的
正文，响应来自实际返回的 JSON 或 SSE。发送端没有另行做网络抓包。

语音轮次同时核对合成请求、音频摘要、发送给转写端的完整表单及转写结果。
转写沿用原来的文本判分，另核对 token 类型、输入分项和总数。复核会拒绝
重复 JSON 字段及非有限数。它不评价声音相似度或听感。

每轮排空指标后应有同一代模型的就绪采样。核对租约、进程与进度记录、
首小时和最终检查点，并按驱动实际保留的最后 32 条非控制事件核对顺序。
记录没有精确的起跑时间，检查会求出同时满足上述约束的起跑时间区间。
个别轮次可以跨过原定间隔。采样无法排除两次观察之间的短暂中断。

已冻结的目录继续用原入口运行和签出报告。原报告成功后，在新版源码根目录
对原目录做一次只读复核。以下两个变量分别为原输出目录和运行前登记的
计划 SHA-256。请从独立的交接清单取得摘要。

```sh
python3 -IB tools/serve_soak/native_report.py \
  --output "$SOAK_OUTPUT" --audit-business-plan-sha256 "$PLAN_SHA256"
```

复核 Chat 时按原请求检查候选数、用量、结构化答案和工具选择。
即使总词元数平衡，未请求的预测计数或思考预算也会使复核失败。
工具响应通过后才读取已保存的回填记录，不重新执行工具。

停止回执应来自本次就绪的监护进程。它可以先于持久化和清理返回。
启动器最终须确认停止已持久化且进程树清理完成。持久账本中的模型代次
须与就绪时相同，控制器、网关和模型均须明确为空。状态记录和停止回执
都要对应计划中的服务标识。若缺少记录或核对失败，保留原始目录。

补充复核会比较原封存清单、重新计算的结果和原报告，不改写原件，不重签
长稳结论，也不启动模型。原入口负责核对当时的源码和发行包。封存清单
用于检查文件一致性，本身不能证明来源可信。原来的 `--audit-chat-plan-sha256`
仍可单独复核 Chat。上述业务复核已包含它。当前设备的命令见
[长稳交接](../../docs/DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。

## 历史systemd入口和证据

以下仅为2026-11-03原包的历史命令/证据，不能用它们验收当前原生包。

用户专门负责长时间验证；agent只做开发和short验证。默认profile为
short，所有命令都需要显式执行，没有timer、开机项或恢复脚本。
范围与限额见[冻结合同](../../docs/SERVE_SOAK_2026-11-03.md)。

2026-11-03已完成CPU11及short 8周期/40成功、8次真实工具回填，
详见[短验结果](../../docs/SERVE_SOAK_RESULT_2026-11-03.md)。下面的CPU和
两个prepare已执行，现有计划可直接check；不要重复准备或覆盖原件。
day尚未启动；其第1小时与24小时稳定性结论须等你的实际运行结果。

准备工作在工作区干净且来源已提交时运行，不加载模型：

```bash
python3 -B tools/serve_soak/stage.py cpu
python3 -B tools/serve_soak/stage.py prepare --profile short
python3 -B tools/serve_soak/stage.py prepare --profile day
```

这些目录只能创建一次；已有CPU/plan/execution时拒绝覆盖，不删除
旧目录重试。`check`只核对来源、包和默认身份。真实执行使用包内
生产GPU guard贯穿整轮；不要额外套第二把锁，否则自身会竞争。

用户长稳开始前，在项目根目录运行：

```bash
python3 -B tools/serve_soak/stage.py check --profile day
python3 -B tools/serve_soak/stage.py run --profile day
```

`run`前台保持，GPU不足/占用/恢复标记不会被自动清除。Ctrl-C会保留
失败/中断证据并停止本轮临时unit，不重放请求。若操作终端丢失，可
在新终端显式停止本轮：

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py stop \
  --run .q4t-work/serve-soak-20261103/day/execution/managed-run
/usr/bin/python3 -I -B tools/serve_service/service.py inspect \
  --run .q4t-work/serve-soak-20261103/day/execution/managed-run
```

查看`.q4t-work/serve-soak-20261103/day/execution/progress.json`获取当前
周期/请求数与PID；文件本身不能证明进程仍活着，配合上述inspect和
systemd实际状态。第一小时到达240周期/1200成功请求并满3600秒后写
`first-hour.json`，它不会宣称day已通过。最终`result.json`、`soak.json`、
`capture/capture.json`和`guard-archive.json`共同判定；不只看进度或PASS
字样。完整wire、quiescent样本、连续资源与轮转日志副本均留在execution。

正常结束后运行只读复核，重新解析完整响应、工具引用及清理证据，
不会启动模型或发送HTTP：

```bash
python3 -B tools/serve_soak/report.py check --profile day
```

若driver被强杀，临时unit最多运行到计划的RuntimeMaxSec，不能假定
已自动清理；不要按旧PID批量kill。用manifest中的unit名核对身份后
停止，保留原GPU锁inode与原始失败记录。正常完成会删除临时unit并
释放GPU/锁，SOAR恢复服务保持masked。此入口不修改默认ELF/sidecar。
