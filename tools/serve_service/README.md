# 当前文本发布的受控托管

> 研发脚本按原路径从[配套工作区](../../docs/DEVELOPMENT_WORKSPACE.md)根目录运行。
> 已签发任务和设备操作使用原版工具与操作目录。临时工作区不能用于签发或登记。

入口：`service.py`。本机CPU合同及真实托管/MTP工具、systemd恢复与停止
已[限定通过](../../docs/SERVE_MANAGED_SERVICE_RESULT_2026-11-03.md)。
当前默认二进制和已接受业务范围见[STATUS](../../docs/STATUS.md)。

新准备的包在每次后端启动或允许恢复前检查主端口和已启用的独立
运维端口，冲突时在模型exec前拒绝，错误指出入口和地址。检查关闭
自己的socket，不干预原占用者；它不预留端口，后续竞争仍由原生bind
判断。旧固定包保留旧行为，启用修正须重新prepare，不能修改活跃包。

从项目根目录准备独立包，不加载模型：

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py prepare \
  --model-dir /home/rm01/models/dev/llm/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream \
  --output .q4t-work/managed/text-package --port 8080
```

输出包含`package`和`manifest_sha256`，后续命令必须使用该摘要。
包包括ELF、匹配sidecar/cache、原接受记录和实际运行源码副本；模型
目录只读，只重新核对JSON元数据，没有重算全部权重shard摘要。
准备包不会把托管入口自动标为业务验收通过，摘要也不是签名认证。

新prepare还要求`q4t-release-declarations-v1`发布声明：完整实际
capabilities/config及七份schema与ELF/协议绑定，包内复制并核对摘要。
继承旧能力、错误schema引用或配置不一致在创建输出前拒绝；包的后续
校验使用包内副本，不依赖工作区文档和原声明目录。旧封存v1..v6包
没有扩展时仍按旧合同校验；不能用旧sidecar新建缺资料的包。资料记录
实现声明，不扩张业务验收范围，详见
[SRV-19合同](../../docs/SERVE_RELEASE_DECLARATIONS_2026-11-04.md)及
[元数据交付结果](../../docs/SERVE_RELEASE_DECLARATIONS_RESULT_2026-11-04.md)。

实际运行应使用身份与配置匹配的托管证据；本次已验包和绑定manifest
SHA的伴随接受记录见上述结果页。prepare本身的未验声明不被改写，
不能把新准备的其他配置自动视为本次接受。启动新代次示例：

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py run \
  --package .q4t-work/managed/text-package \
  --manifest-sha256 PREPARE返回的摘要 \
  --output .q4t-work/managed/run-001
```

它转入包内代码，以前台方式持有仓库共享GPU锁和监控。每个运行目录
只能使用一次；失败、停止、残留记录都不能通过重跑旧命令覆盖。
新代次要用新目录。锁竞争、未清恢复标记、监控异常拒绝执行，不修改
外部服务；锁文件永不删除。锁描述符贯穿控制器、worker及后端，两个
父子边界设置跨exec的parent-death信号。控制器死亡时后端退出前锁
仍保持；这不保证内核不可中断任务能够退出，也不证明物理RAM硬上限。

默认严格策略下，运行中NVML查询失败会触发ENV_ABORT并清理后端。
新包可在prepare时显式增加`--nvml-policy degrade`选择v9监控与辅助依赖隔离策略，
要求`--restart-limit 0`。启动前仍须完整观测无竞争，运行期临时查询
故障允许健康业务继续，共享锁、已知竞争及原业务保护保持。
同时选择host资源隔离时，新包为v10；运行期资源监督直接核对原
cgroup目录身份、监督器身份/成员关系、有效限额和关键事件，不再
调用systemctl/D-Bus。初始化、后端加入和最终清理确认仍严格检查
服务管理器；NOT_QUERIED不代表管理器健康或恢复。普通资源统计缺失
以null和statistics_errors表示，statistics_gap_samples保留历史；
OOM/任务超限、身份/限额漂移、关键事件缺失仍停止自有后端。
v10同样不自动重启模型，详见[资源控制面隔离](../../docs/SERVE_RESOURCE_CONTROL_ISOLATION_2026-11-07.md)。

外部超时、NVML超时/资源暂不可用分别等待5/10/20/40/60秒后最多重试
5次；配置或未知NVML错误直接暂停。Python/协议错误暂停采集器；明确设备故障
停止自有服务，不自动重启模型或重置设备。重试耗尽或worker未回收
停止新增查询。此时业务可继续，但不能观察
未被/proc规则覆盖的外部GPU负载；未知PID不会显示为空闲或沿用旧值。
`status`的`gpu_monitor`与业务`state`分开，记录最近成功及缺口；
原始查询保存在`lease/nvml-queries.jsonl`。正常停止若曾有监控缺口，
guard记`COMPLETED_WITH_MONITOR_GAPS`，服务仍可STOPPED并确认自有进程
清理；末次NVML观测不能证明停止后的GPU上下文已清空，单独标NOT_QUERIED。
未回收查询worker仍导致退出清理失败。旧包/未选择策略保持下述严格行为。

v8/v9/v10暂停后可显式请求重新观测：

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py resume-monitor \
  --run .q4t-work/managed/run-001
```

至少冷却60秒、本controller代次最多2次，每次只补一次5秒查询及
至多1秒回收；确认旧worker回收才执行，失败再次暂停，成功恢复常规
观察。成功不返还恢复预算、不清除历史缺口。请求绑定监控代次/暂停
序号，由controller再次检查；CLI提交成功不代表恢复成功。通过status
检查`gpu_monitor.last_resume_request`及`last_resume`。过早或过期请求
不延后自动执行，需要再次显式提交；停止后不执行恢复。此命令不调用
模型启动、重启或请求重放。旧v7包没有该入口，不能就地启用。

v9运行期普通日志/观测快照写失败不停止后端；日志管道继续排空，
固定通道每60秒最多重新尝试一次，`auxiliary_io`保留失败次数和未确认
写入的输入字节（`dropped_bytes`包含部分写入的不确定范围）。快照恢复
不会清除历史缺口；磁盘持续不可写时故障台账仅保存在本代次内存中，
不能承诺控制器意外退出后的完整持久记录。`status`把超过30秒或时间
异常的快照标记未知，不把旧READY/旧GPU PID当成当前观测。
首次身份快照、GPU租约与恢复授权保持严格持久化；v9恢复授权写失败
消耗本代次一次预算但不查询，不自动重试授权。v9健康监督独立读取
livez/readyz和配置身份，不采集metrics；指标由独立运维入口读取。
本项隔离已返回的I/O错误，不解决内核不可中断的文件I/O等待。

该策略不适用于性能验收；CLI guard无降级开关。v9范围及结果见
[辅助依赖隔离](../../docs/SERVE_AUXILIARY_ISOLATION_2026-11-07.md)；v8的
[CPU结果](../../docs/SERVE_NVML_RECOVERY_2026-11-07.md)与既有v7的
[限定业务验收](../../docs/SERVE_NVML_DEGRADATION_2026-11-07.md)不能替代v9接受。
源码支持不自动扩大旧托管/网关/任务包的接受范围，应使用身份匹配的新包。

独立前台controller SIGKILL已[实际限定验证](../../docs/SERVE_CONTROLLER_DEATH_RESULT_2026-11-03.md)：
活跃输出与准备完成的grammar排队请求均完整server_shutdown，4个
grammar回收，无辅助清理信号，10秒无重启。验收额外保留同一flock
副本并独立监控到结束；原controller终态缺失保持，不伪造其清理确认。

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py status \
  --run .q4t-work/managed/run-001
/usr/bin/python3 -I -B tools/serve_service/service.py stop \
  --run .q4t-work/managed/run-001
```

`stop`先持久记录意图，按boot ID/start ticks/pidfd通知当前自有worker。
返回`STOP_REQUESTED`仅代表请求停止；之后`status`的终态与
`cleanup_confirmed`才说明控制器观察到清理完成。`OWNER_ABSENT`不等于
GPU已清理，应查单元/cgroup与NVML，不按旧PID或进程名kill。
同样，控制器被SIGKILL后锁文件可能保留历史held；真实占用以flock、
进程身份和GPU观测为准，不能为消除旧文本而删除锁文件。
运行目录留下terminal，不提供自动复活或恢复旧请求的入口。

失联后的现场核验使用当前入口（旧包可从工作区入口核验）：

```bash
/usr/bin/python3 -I -B tools/serve_service/service.py inspect \
  --run .q4t-work/managed/run-001
```

它分别输出历史`history`、实际进程/监听/GPU/flock与恢复标记；
`cleanup_observed`只代表本次完整观察下无残留，不改历史
`cleanup_confirmed`。完整观察exit0（包含BUSY），缺证/变化exit2。
当前v3包记录UID和命名空间范围；旧运行缺该信息时保持UNKNOWN，
但仍列出各资源的现场结果。空闲锁会在查询期间临时持有，结束释放；
不写记录、不发送信号、不连HTTP。详见[核验合同](../../docs/SERVE_INSPECTION_2026-11-03.md)。
当前v3已[实际限定接受](../../docs/SERVE_INSPECTION_RESULT_2026-11-03.md)：
51项CPU、1启动/3成功真实业务；live/stopped完整观察和旧记录保留通过。

默认重启次数为0；`prepare --restart-limit 1..3`显式允许恢复已ready、
被信号终止的后端。总次数不随时间重置。普通非零退出、GPU unhealthy、
身份/有效配置变化、启动失败或持续观测失效都会停服；旧进程组回收
完成后才允许替换。恢复服务不会重放HTTP请求或任何工具执行。
内存准入关闭是DEGRADED，正常忙不被当成无进度故障。v2及后续包另有
独立内存监视器：默认1GiB停止门限（prepare可用
`--critical-memory-mib`设置），启动前未知/低内存拒绝加载；运行时
每秒检查，持续低于门限2秒或观测未知5秒即通知owned后端退出并清理，
低/未知交替不能无限延长。保护性停止保留FAILED及具体原因，不自动
重启；cleanup_confirmed与失败状态分开记录。它是轮询保护，不能当作
统一物理RAM硬限额；详见[合同与验收](../../docs/SERVE_MEMORY_STOP_2026-11-03.md)。
旧v1封存包保留旧行为及旧证据，新包的实际接受范围需另查对应结果。
v2目前[已限定接受](../../docs/SERVE_MEMORY_STOP_RESULT_2026-11-03.md)：
51有效CPU合同，实际4成功请求/真实资料工具，显式30GiB门限下
2.25GiB有界压力触发停止、资源回收和禁重启。生产默认1GiB门限
未在真实OOM边缘测试，保持CPU与高门限实测的证据区分。

`unit`接收与`run`相同参数，只把unit文本写到stdout；它不安装服务。
模板使用包内固定入口、`Restart=no`和`KillMode=control-group`，没有
Install段。运行目录同样只能使用一次。systemd直接发送SIGTERM时，
原guard会保留ENV_ABORT中断记录，终态另列操作者停止意图与清理结果；
竞争/监控错误不能因此被归为正常停止。未配置开机启动、TLS、鉴权、
网关、通知或多人配额。

每代次原始backend日志2×4MiB、事件2×256KiB、guard事件与NVML各
2×4MiB；轮转总上限24.5MiB（元数据另计）。轮转会丢弃旧日志，字节
截断可切开一条记录，不能当作完整历史证据；私有状态快照另存为完整
JSON。旧包/严格策略写日志失败会停服；v9显式degrade按上述边界隔离。
不同运行目录/发布包不会自动清除，因此
该上限不等于磁盘整体上限。验收证据另行封存，不放进在线轮转日志。

开发检查（无模型、无HTTP）：

```bash
/usr/bin/python3 -B -m unittest discover -s tools/serve_service -p test_service.py -v
/usr/bin/python3 -B -m unittest discover -s tools/evalscope -p test_gpu_exclusive.py -v
```

首个配置固定为full-head MTP k3、seq1、8192上下文、2048 prefill、
inflight8/queued2、2GiB内存准入/启动余量与512MiB恢复滞回。配置与
当前已验HTTP与实际托管结果保持这一范围。
其他上下文、媒体或代理入口应另有明确配置和适用验收。


## 显式后端host资源域（v5）

`prepare`同时指定`--host-memory-high-mib`、`--host-memory-max-mib`和
`--host-tasks-max`启用host memcg/pids保护，可与`--client-policy`组合。
三个参数必须完整明确；默认不改变已有v1-v4包。实现及当前验收状态见
[SRV-02k](../../docs/SERVE_HOST_ENVELOPE_2026-11-04.md)。该配置已[通过内核与真实短验](../../docs/SERVE_HOST_ENVELOPE_RESULT_2026-11-04.md)。
16/20GiB与512任务仅是已验配置，不是所有业务的推荐容量。

依赖本机systemd user manager及memory/pids委派。包固定busctl和
systemctl身份；工具升级后需显式重新准备包。每代次创建唯一临时scope，
监督器在control、后端和子进程在payload；GPU锁控制器在该scope外。
payload禁swap、OOM按组终止，pids同时计线程；OOM/任务额度耗尽/
限额漂移/观测失效都会停服且不自动重启，即使设置了restart-limit。

运行目录`resources.json`记录配置和scope身份，`resource-backend-*.json`
记录exec前实际加入，status中`host_resources`为最近观测，
`resources-final.json`记录退出计量和payload移除，terminal另确认scope
退场；异常缺失不补造。全局MemAvailable监视器与CUDA申请额度仍有
独立作用。memcg未完整覆盖Thor CUDA或历史文件缓存，不与CUDA额度
简单相加，也不表示整个统一物理RAM有硬上限；同UID恶意迁移不在沙箱承诺内。

此入口不安装开机服务；旧包/旧day计划不会自动迁移。v5后端搭配新的
托管网关v3快照，旧网关源码不认识v5时会拒绝绑定。实际LAN监听地址、
CA/DNS和网段需另有明确配置；本次只做loopback TLS验收。


## 独立本机运维入口（SRV-12g）

新prepare显式加`--operations-port 8001`产生v6包；该值必须与业务
`--port`不同，限定1024..65535。未指定仍保持原包版本和路由。运维
监听固定127.0.0.1，8个独立handler，只接健康/观测/发现/取消。
监督器经此端口取样，仍核对主端口和运维端口的PID、ELF、监听inode
以及有效配置；只收到另一个进程的健康回答不能进入READY。inspect
同时检查两个监听，host观察器仅接受确实带host_resources的v6包。
包准备与运行支持不等于托管生命周期已实机验收，状态以
[当前阶段](../../docs/SERVE_OPERATIONS_LISTENER_2026-11-04.md)为准。
