# Qwen4-Thor 文档索引

## 现行入口

| 要解决的问题 | 首选文档 |
|---|---|
| 如何构建、运行和接入服务 | [构建](../README.md#构建) · [直接启动与默认参数](../README.md#使用) · [托管入口](../README.md#原生服务入口与可选前置) |
| 设备登记了什么，哪些问题尚未解决 | [当前状态](STATUS.md) · [交付队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列) · [长稳入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口) |
| 哪些接口和 SDK 组合可用 | [应用服务矩阵](APPLICATION_SERVICE.md#api-兼容矩阵) · [随包与独立客户端](SDK_METHOD_COMPATIBILITY.md) · [流式兼容](SDK_STREAM_COMPATIBILITY.md) · [发行 OpenAPI](serve-openapi-bundle-v1.json) |
| 日常运维与交接 | [诊断与监控](SERVE_OPERATIONS.md) · [任务迁移](../tools/project_tasks/README.md#双包切换前检查) · [发布检查](../tools/release/README.md) |
| 推理、缓存、服务和恢复如何工作 | [架构](ARCHITECTURE.md) · [目标模型](MODEL.md) · [SSD 卸载约定](SSD_OFFLOAD_CONTRACT.md) |
| 开发时如何验收 | [项目约定](../AGENTS.md) · [评估规范](EVALUATION.md) · [性能决策](PERFORMANCE_DECISION_PROTOCOL.md) |
| 总目标、任务和阶段如何对应 | [总计划](SERVE_MASTER_PLAN_2026-11-08.md#实施任务及验收出口) · [任务表](serve-master-goals-v2.json) · [阶段计划](PHASES.md) |
| 如何追溯结论 | [文档审计](DOCUMENTATION_AUDIT_2026-12-16.md) · [开发日志](log/README.md) · [完成归档](DONE.md) · [外部参考](REFERENCE.md) |

源码、已登记的服务包和独立发布的客户端可以处于不同版本。部署前核对
[设备身份](STATUS.md#当前实际默认)与目标功能的实测记录。下列记录保留成文时的版本和待办。

## 历史专题与验收证据

| 读者 | 从这里开始 |
|---|---|
| 初次了解 | [项目用途与平台](../README.md) |
| 使用与部署 | [运行说明](SERVE_OPERATIONS.md) · [可用范围与待发行项](DELIVERY_QUEUE_2026-12-12.md) |
| 开发与验证 | [架构](ARCHITECTURE.md) · [验收](EVALUATION.md) |
| 任务接续 | [Agent 约定](../AGENTS.md) · [当前登记](STATUS.md#当前实际默认) · [任务表](serve-master-goals-v2.json) |
| 项目决策 | [工程治理](ENGINEERING_GOVERNANCE.md) · [实施与复核](GOVERNANCE_ROLLOUT_2026-12-16.md) |

- [Realtime MCP参数流与执行交接CPU](evidence/serve-realtime-mcp-output-cpu-20261120/README.md)

- [Realtime MCP异步目录与历史隔离CPU](evidence/serve-realtime-mcp-imports-cpu-20261120/README.md)

- [双向音频及凭据更正PR #55合入主线](evidence/serve-pr55-merged-20261120/README.md)

- [双向输入预留与上下文冻结CPU](evidence/serve-realtime-duplex-capture-cpu-20261120/README.md)
- [双向输入生命周期组合CPU](evidence/serve-realtime-duplex-owner-cpu-20261120/README.md)

- [原生 Realtime Chat CPU](evidence/serve-realtime-native-chat-cpu-20261119/README.md)

- [共享 Realtime 消息泵 CPU](evidence/serve-realtime-shared-pump-cpu-20261119/README.md)

- [Realtime会话CPU与空值合同](evidence/serve-realtime-conversation-session-cpu-20261119/README.md)

- [语义VAD与恢复PR #51合入主线](evidence/serve-semantic-vad-main-20261119/README.md)

- [Realtime响应增量CPU验证](evidence/serve-realtime-output-cpu-20261119/README.md)

- [语义验收脚本入口修复](evidence/serve-semantic-vad-ci-entry-20261119/README.md)

- [Realtime统一schema与有界历史基础](evidence/serve-realtime-conversation-foundation-20261119/README.md)

[原生Realtime与Live实施](SERVE_REALTIME_2026-11-19.md)：有界WebSocket、采样时钟、真实双向模型与恢复持续推进。

[原生语音输出与历史实施](SERVE_NATIVE_TTS_2026-11-18.md)：固定TTS模型/codec、实际合成及标准接口持续推进。

[Chat音频输入与执行计划](SERVE_CHAT_AUDIO_2026-11-18.md)：复用原生ASR，协议/计费/状态与真实业务持续接线。

[原生音频后端与标准接口实施](SERVE_NATIVE_AUDIO_2026-11-17.md)；ASR资产、配置、tokenizer和实际计算分组推进，A10继续。
- [原生网页发行组合接受](evidence/serve-web-search-composition-20261117/README.md)：真实搜索、主轻和保留服务隔离，原失败及独立复核分列。

- [原生视频文件输入闭环](SERVE_NATIVE_VIDEO_INPUT_2026-11-16.md)
- [原生连接器提供方适配](SERVE_MCP_PROVIDERS_2026-11-16.md)
- [原生MCP反向隧道、broker与私网agent](SERVE_MCP_TUNNEL_2026-11-16.md)

- [MCP隧道公开wire schema](serve-mcp-tunnel-v1.schema.json)

- [原生MCP传输、审批与执行连续实施](SERVE_MCP_2026-11-15.md)

- [原生工具发现与有序加载连续实施](SERVE_TOOL_DISCOVERY_2026-11-13.md)

- [原生异步工具与高级调用连续计划](SERVE_ASYNC_TOOLS_2026-11-13.md)

- [工具身份与结果合同真实业务验收](evidence/serve-tool-identity-business-20261112/README.md)

- [工具身份与结果合同CPU候选](evidence/serve-tool-identity-cpu-20261112/README.md)

- [Legacy文档x86系统调用修复](evidence/serve-codec-syscall-20261112/README.md)

- [CI存储夹具及编解码退出定位](evidence/serve-host-storage-codec-20261112/README.md)

[CI可信localtime资源与Guardian exec握手续修](evidence/serve-host-localtime-exec-20261112/README.md)

[A07模型拒绝信号、约束与JSON/SSE完整生命周期](SERVE_REFUSAL_OUTPUT_2026-11-12.md)（实现准备）

[当前实际状态与全部任务入口](STATUS.md) · [2026-11-12完整历史状态快照](HISTORY_STATUS_2026-11-12.md)

[A07.7原生推敲、审核与访问执行策略](SERVE_RESPONSES_EXECUTION_POLICY_2026-11-10.md)

[N04原生密钥、动态客户端限额与用量连续性交付及操作](SERVE_ACCESS_CONTROL_2026-11-09.md)

[R01缓存文件I/O原生隔离与R03组合验收](SERVE_CACHE_IO_ISOLATION_2026-11-09.md)

[官方 Python 与 Node SDK 的逐方法兼容矩阵](SDK_METHOD_COMPATIBILITY.md)

[Chat持久对象、官方SDK及原生/可选入口](SERVE_CHAT_STORAGE_2026-11-09.md)

[Conversations原生状态、请求处理与官方SDK HTTP验证](SERVE_CONVERSATIONS_2026-11-09.md)
（已验子集随原生应用包交付，A07/A09继续开发）。

[A07 Responses原生实现与A08状态衔接](SERVE_RESPONSES_2026-11-08.md)
（已验子集进入默认；[发行原件](evidence/serve-application-delivery-20261109/README.md)，其余能力继续实施）。

[A09 Files/Uploads/Batch连续实现](SERVE_FILES_UPLOADS_BATCH_2026-11-10.md)

[A08原生对象存储及后台任务](SERVE_OBJECT_STORE_2026-11-08.md)
（开发中，存储故障与核心生成隔离）。

[原生Completions/Models及可回退交付](SERVE_COMPLETIONS_2026-11-08.md)。

- [A04 custom工具交付](SERVE_CUSTOM_TOOLS_2026-11-08.md)：text/regex/Lark、原生模型适配、真实混合调用与可回退默认。

- [A04工具选择与增量流](SERVE_TOOL_STREAM_2026-11-08.md)：allowed_tools与逐片参数已验交付。
- [Legacy functions/function_call已验交付](SERVE_LEGACY_TOOLS_2026-11-08.md)
- [Custom工具实施与验收](SERVE_CUSTOM_TOOLS_2026-11-08.md)
- [A03 prediction](SERVE_PREDICTION_2026-11-08.md)：目标验证、状态回滚、预算与usage；已完成针对性业务和可回退交付。
- [A03生成参数](SERVE_SAMPLING_2026-11-08.md)：实际采样、多choice、logprobs及验收进展；prediction与剩余总计划继续。
- [A01/A02消息输入交付](SERVE_CHAT_INPUT_2026-11-08.md)：多指令、name、refusal、schema与实际SDK工具闭环；剩余总计划继续。

- [N01/N02/N03原生TLS、内网、证书与CORS实施](SERVE_NATIVE_ACCESS_2026-11-08.md)
- [R02结构化工作进程有界回收：实施合同与针对性验证](SERVE_GRAMMAR_REAP_2026-11-08.md)
- [R01普通观察写入阻塞隔离：实现与针对性验证](SERVE_OBSERVATION_IO_2026-11-08.md)

- [Serve总目标重审：OpenAI兼容、原生接入、自恢复，全部任务完成后收口](SERVE_MASTER_PLAN_2026-11-08.md)
- [版本恢复登记的有界留存与可恢复归档](SERVE_VERSION_RETENTION_2026-11-16.md)
- [当前协议清单再审计：已交付描述修正与真实待实现合同](SERVE_SURFACE_REAUDIT_2026-11-16.md)
- [R06资格迁移与有界版本回退](SERVE_VERSION_RECOVERY_2026-11-11.md)
- [全部任务状态与完成条件](serve-master-goals-v2.json)、[源码/官方协议/旧任务映射证据](evidence/serve-goal-reaudit-20261108/README.md)
- [Serve剩余可靠性R1—R10：完成条件、依赖与针对性验证预算](SERVE_RESILIENCE_EXECUTION_PLAN_2026-11-08.md)

- [原生入口解耦实际交付：无nginx默认包、151 CPU及3启动18Chat](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)
- [原生服务入口、可选nginx前置与有界解耦计划](SERVE_NATIVE_INGRESS_PLAN_2026-11-08.md)
- [自动恢复 A/B 真实业务接受、显式服务入口与回退](SERVE_SELF_RECOVERY_RESULT_2026-11-08.md)
- [持续LLM服务、故障分类与自动恢复设计](SERVE_SELF_RECOVERY_DESIGN_2026-11-07.md)
- [Serve阶段独立PR、统一交接与研究保留](SERVE_RESILIENCE_CLOSEOUT_2026-11-07.md)
- [下一阶段目标：host exporter接入与语法worker有界回收](SERVE_RESILIENCE_NEXT_PLAN_2026-11-07.md)
- [资源控制面依赖隔离CPU阶段](SERVE_RESOURCE_CONTROL_ISOLATION_2026-11-07.md)
- [辅助依赖故障隔离CPU阶段](SERVE_AUXILIARY_ISOLATION_2026-11-07.md)
- [NVML错误分类与显式有界监控恢复](SERVE_NVML_RECOVERY_2026-11-07.md)
- [P0永久模型故障与服务健康闭合](SERVE_HEALTH_P0_2026-11-07.md)
- [NVML独立只读调研与后续CPU范围](NVML_RESILIENCE_RESEARCH_2026-11-07.md)
- [托管服务NVML降级合同与有界验证](SERVE_NVML_DEGRADATION_2026-11-07.md)
- [视觉MTP补验收尾：保留候选、等待环境](VISION_ROWMAX_COMPLETION_RESULT_2026-11-07.md)
- [视觉行最大值首轮收益、完整验收ENV_ABORT与恢复条件](VISION_ROWMAX_RESULT_2026-11-07.md)
- [视觉塔内部诊断与attention优先级](VISION_FORWARD_TIMING_RESULT_2026-11-07.md)
- [视觉分段计时与nvJPEG优先级](VISION_TIMING_RESULT_2026-11-07.md)
- [统一schema、输出预算与小型真实场景回归](VISION_CLIENT_RESULT_2026-11-07.md)

[视觉应用后续收口](VISION_CLOSEOUT_RESULT_2026-11-07.md)：同题视频方向
对照、显式schema应用入口、真实记录图片/工具与有界验收。

[视觉 v1 限定结果](VISION_PRODUCTION_RESULT_2026-11-07.md)、
[能力矩阵与运维](VISION_SERVICE_V1.md)、[原冻结计划](VISION_PRODUCTION_PLAN_2026-11-06.md)：
图片/独立数值/真实工具/治理通过；视频方向质量和硬解码仍未接受。

[QSA已有正向收益的完整纳入与默认交付](QSA_SOFTMAX_ADOPTION_RESULT_2026-11-06.md)：
三模式五档/完整状态/缓存与工具/安装健康通过；默认aa528a68，
旧NO_GO及短档负点保留，不是统计非劣或旧包迁移。

[RPM/TPM与客户端公平准入有界交付](SERVE_CLIENT_GOVERNANCE_DELIVERY_2026-11-05.md)：
原生默认c1bdb0a7/0efc2c0d，协议9c8758c4，旧托管/任务/Key/day仍固定。

[剩余Serve有界交付队列](SERVE_BOUNDED_DELIVERY_2026-11-05.md)与
[物理RAM硬上限可行性结论](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)。
[部署检查工具交付及内存退场组合NO_GO结果](SERVE_BOUNDED_DEPLOYMENT_RESULT_2026-11-05.md)。

[2026-11-05有限收尾交接：客户端、当前托管与任务迁移](SERVE_CLOSEOUT_HANDOFF_2026-11-05.md)。

[当前默认托管组合短验结果](SERVE_CURRENT_MANAGED_RESULT_2026-11-05.md)。

[SRV-08b 客户端截止与可选连接收尾结果](SERVE_CLIENT_TRANSPORT_RESULT_2026-11-05.md)。

现行规范：[统一RAM与SSD offload合同](SSD_OFFLOAD_CONTRACT.md)。
[PR #9评分优化已合入main、身份核对与分支整理](MTP_PREFILL_MAINLINE_2026-11-05.md)；
[评分优化最小提取：完整补验、限定接受与默认交付](MTP_PREFILL_COMPLETION_RESULT_2026-11-05.md)；
[此前不完整验收和失败记录](MTP_PREFILL_ADOPTION_RESULT_2026-11-05.md)；
[冻结范围和性能判定](MTP_PREFILL_ADOPTION_PLAN_2026-11-04.md)；
[已授权20分钟缺项补验](MTP_PREFILL_COMPLETION_PLAN_2026-11-05.md)。
阶段收尾：[五个参考项目成果、已吸收特性与重启条件](REFERENCE_LEARNING_CLOSEOUT_2026-10-29.md)。
实际接入：[1长主agent＋3子代理，suffix与两级缓存完整示例](AGENT_CACHE_INTEGRATION.md)。
应用服务：[能力与 OpenAI 兼容矩阵、vLLM 差距与分阶段计划](APPLICATION_SERVICE.md)。
[主线交接清单：可用能力、固定旧包与未验客户端改动](SERVE_HANDOFF_2026-11-04.md)。
[已验Serve基线的主线合入边界与后续独立交付](SERVE_MAINLINE_READINESS_2026-11-04.md)。
[当前合同复核、可选运行方式与剩余优先级](SERVE_CONTRACT_REAUDIT_2026-11-04.md)；
[旧应用矩阵逐阶段历史快照](APPLICATION_SERVICE_HISTORY_2026-11-04.md)。
[SRV-03c准备锁等待取消、23原生场景及真实工具交付](SERVE_PREPARE_LOCK_RESULT_2026-11-04.md)。
[SRV-11k的15d7ccb1启动协议任务交接限定接受](SERVE_TASK_STARTUP_PROTOCOL_RESULT_2026-11-04.md)。
[SRV-12l托管观测截止与停止优先限定交付](SERVE_SUPERVISOR_DEADLINES_RESULT_2026-11-04.md)。
[SRV-12k原生启动监听所有权合同](SERVE_STARTUP_LISTENERS_2026-11-04.md)与
[41原生/真实工具短验及默认交付结果](SERVE_STARTUP_LISTENERS_RESULT_2026-11-04.md)。
[SRV-12j托管双监听启动前冲突检查](SERVE_PORT_PREFLIGHT_2026-11-04.md)。
[SRV-12j实际冲突零启动、真实工具与182原件结果](SERVE_PORT_PREFLIGHT_RESULT_2026-11-04.md)。
[SRV-12i发布声明、独立运维与host域组合短验](SERVE_MANAGED_PROFILE_2026-11-04.md)。
[SRV-12i同锁70秒、真实工具及152原件验收结果](SERVE_MANAGED_PROFILE_RESULT_2026-11-04.md)。
[SRV-11j持久任务网络截止时间修复与有界验收](SERVE_TASK_DEADLINE_2026-11-04.md)。
[SRV-11j首轮TLS探针退出重绑失败与定向修正](SERVE_TASK_DEADLINE_REPAIR_2026-11-04.md)。
[SRV-11j全程网络期限、真实恢复与249原件验收结果](SERVE_TASK_DEADLINE_RESULT_2026-11-04.md)。
[SRV-11i当前运维协议的持久任务交接](SERVE_TASK_OPERATIONS_2026-11-04.md)。
[SRV-11i两版本真实恢复、278原件及原失败保全结果](SERVE_TASK_OPERATIONS_RESULT_2026-11-04.md)。
[SRV-19发布声明与schema冻结合同](SERVE_RELEASE_DECLARATIONS_2026-11-04.md)及
[元数据修正、62项CPU与默认sidecar交付](SERVE_RELEASE_DECLARATIONS_RESULT_2026-11-04.md)。
[Serve阶段A交付、HTTP/SSE合同与剩余边界](SERVE_STAGE_A_RESULT_2026-11-03.md)。
[Serve阶段B1角色profile交付、模板差分与真实工具闭环](SERVE_STAGE_B1_RESULT_2026-11-03.md)。
[Serve B2a推理字段/隐藏交付及真实工具历史回填](SERVE_STAGE_B2A_RESULT_2026-11-03.md)。
[SRV-07预检/有效配置交付、真实usage/槽位与完整证据](SERVE_PREFLIGHT_RESULT_2026-11-03.md)。
[SRV-08完整输入机器合同、固定JS SDK与失败恢复验收](SERVE_PROTOCOL_2026-11-03.md)。
[SRV-08交付、真实双工具/业务错误/答案流恢复及版本证据](SERVE_PROTOCOL_RESULT_2026-11-03.md)。
[SRV-03b严格输出背压、受载控制及后续资源任务冻结](SERVE_BACKPRESSURE_2026-11-03.md)。
[SRV-03b本轮未通过、取证缺口及证据](SERVE_BACKPRESSURE_RESULT_2026-11-03.md)，
[SRV-02b准入与容量适配排队开发合同](SERVE_ADMISSION_2026-11-03.md)。
[SRV-02b准入/容量FIFO交付、真实队列/工具/回退证据](SERVE_ADMISSION_RESULT_2026-11-03.md)；
[SRV-01b接收拒绝/输出失败观测合同](SERVE_OBSERVABILITY_2026-11-03.md)；
[SRV-01b交付、首次原因/固定计数/真实工具与回退证据](SERVE_OBSERVABILITY_RESULT_2026-11-03.md)。
[严格长输出先验、实际token取证及独立冻结](SERVE_STRICT_TRANSPORT_2026-11-03.md)；
[严格复制12443字节实际背压、取消/写截止与恢复结果](SERVE_STRICT_TRANSPORT_RESULT_2026-11-03.md)。
[统一内存准入合同与安全触发验证](SERVE_MEMORY_ADMISSION_2026-11-03.md)；
[统一内存准入交付、真实工具闭环、证据限制与回退](SERVE_MEMORY_ADMISSION_RESULT_2026-11-03.md)；
[同模型动态压力恢复与持续混合业务合同](SERVE_PRESSURE_2026-11-03.md)；
[同PID受压恢复、64轮混合业务与资源核算结果](SERVE_PRESSURE_RESULT_2026-11-03.md)。
[SRV-12本地运营能力与有界验收合同](SERVE_OPERATIONS_2026-11-03.md)；
[只读诊断、告警处置与日志/诊断包留存手册](SERVE_OPERATIONS.md)。
[SRV-12g独立运维监听合同](SERVE_OPERATIONS_LISTENER_2026-11-04.md)及
[慢头隔离、双Key闭环与默认交付](SERVE_OPERATIONS_LISTENER_RESULT_2026-11-04.md)。
[SRV-12h独立运维托管短验合同](SERVE_OPERATIONS_MANAGED_2026-11-04.md)及
[生产监督器、两代TLS网关与双Key闭环结果](SERVE_OPERATIONS_MANAGED_RESULT_2026-11-04.md)。
[SRV-12限定接受、实际工具/监控、owner告警修订与剩余缺口](SERVE_OPERATIONS_RESULT_2026-11-03.md)。
[SRV-12b观测连接隔离有界验收合同](SERVE_OBSERVATION_CAPACITY_2026-11-03.md)与
[实际受载、真实工具恢复和默认交付结果](SERVE_OBSERVATION_CAPACITY_RESULT_2026-11-03.md)。
[SRV-02e启动可用内存及Thor计量合同](SERVE_STARTUP_MEMORY_2026-11-03.md)及
[限定交付结果](SERVE_STARTUP_MEMORY_RESULT_2026-11-03.md)；
[SRV-02k host记账域与进程树边界合同](SERVE_HOST_ENVELOPE_2026-11-04.md)与
[内核故障/真实TLS工具短验限定结果](SERVE_HOST_ENVELOPE_RESULT_2026-11-04.md)；
[SRV-12f host资源观测与告警](SERVE_HOST_OBSERVATION_2026-11-04.md)、
[真实采集/过期恢复/终态与工具短验](SERVE_HOST_OBSERVATION_RESULT_2026-11-04.md)及
[运行与告警手册](../tools/serve_host/README.md)；
[SRV-02j1 CUDA申请额度核心合同](SERVE_CUDA_QUOTA_CORE_2026-11-04.md)、
[SRV-02j2生产额度接线合同](SERVE_CUDA_QUOTA_INTEGRATION_2026-11-04.md)及
[限定交付结果](SERVE_CUDA_QUOTA_INTEGRATION_RESULT_2026-11-04.md)、
[新默认用户长验交接](SERVE_CUDA_QUOTA_OPERATOR_2026-11-04.md)、
[使用与验证入口](../tools/serve_cuda_quota_integration/README.md)、
[短进程保管修正](SERVE_CUDA_QUOTA_CORRECTION_2026-11-04.md)及
[核心限定结果与待接线边界](SERVE_CUDA_QUOTA_CORE_RESULT_2026-11-04.md)；
[SRV-02g内部清理合同](SERVE_BACKEND_CLEANUP_2026-11-03.md)、
[预留探针纠正](SERVE_BACKEND_CLEANUP_CORRECTION_2026-11-03.md)及
[真实工具/内部故障与交付](SERVE_BACKEND_CLEANUP_RESULT_2026-11-03.md)；
[SRV-02h媒体/host失败合同](SERVE_MEDIA_FAILURE_2026-11-03.md)、
[CPU历史结果](SERVE_MEDIA_FAILURE_CPU_2026-11-03.md)及
[02i媒体资源审计](SERVE_MEDIA_RESOURCE_AUDIT_2026-11-03.md)、
[02i共享媒体预检核心](SERVE_MEDIA_PLAN_CORE_2026-11-03.md)及
[核心CPU结果](SERVE_MEDIA_PLAN_CORE_RESULT_2026-11-03.md)、
[接线合同](SERVE_MEDIA_INTEGRATION_2026-11-03.md)及
[接线CPU结果与原失败](SERVE_MEDIA_INTEGRATION_CPU_2026-11-03.md)；
[组合GPU验收范围](SERVE_MEDIA_COMPOSITE_2026-11-03.md)及
[驱动/压缩夹具CPU结果](SERVE_MEDIA_COMPOSITE_CPU_2026-11-03.md)、
[组合GPU/真实工具/媒体负例与取消交付](SERVE_MEDIA_COMPOSITE_RESULT_2026-11-03.md)；
[SRV-14当前发布的受控托管合同](SERVE_MANAGED_SERVICE_2026-11-03.md)及
[托管29/guard30 CPU结果，实际生命周期待验](SERVE_MANAGED_SERVICE_CPU_2026-11-03.md)；
[实际托管发现的结构化终态交接修复](SERVE_STRUCTURED_HANDOFF_2026-11-03.md)；
[交接修复限定交付与原失败保留](SERVE_STRUCTURED_HANDOFF_RESULT_2026-11-03.md)；
[新默认实际托管恢复/停止补验](SERVE_MANAGED_SERVICE_SUPPLEMENT_2026-11-03.md)；
[SRV-14实际托管限定通过、停止后无复起](SERVE_MANAGED_SERVICE_RESULT_2026-11-03.md)；
[SRV-15低内存退场合同](SERVE_MEMORY_STOP_2026-11-03.md)及
[实际压力/工具闭环限定通过](SERVE_MEMORY_STOP_RESULT_2026-11-03.md)；
[SRV-16独立控制器死亡合同](SERVE_CONTROLLER_DEATH_2026-11-03.md)及
[真实活跃/排队请求自然退场结果](SERVE_CONTROLLER_DEATH_RESULT_2026-11-03.md)；
[SRV-18短验与用户长稳交接](SERVE_SOAK_2026-11-03.md)及
[当前版本短验实际限定通过](SERVE_SOAK_RESULT_2026-11-03.md)；
[SRV-10a内网TLS与独立客户端网关合同](SERVE_GATEWAY_2026-11-03.md)、
[实际取消错接修复与补验](SERVE_GATEWAY_CORRECTION_2026-11-04.md)及
[本机TLS与双客户端业务限定交付](SERVE_GATEWAY_RESULT_2026-11-04.md)；
[SRV-10b网关托管、依赖身份和有界日志合同](SERVE_GATEWAY_MANAGED_2026-11-04.md)及
[真实排空/失联/崩溃/依赖退场短验](SERVE_GATEWAY_MANAGED_RESULT_2026-11-04.md)；
[SRV-10e TLS材料、证书有效期与同CA换证](SERVE_TLS_LIFECYCLE_2026-11-04.md)及
[双证书真实工具短验与交付](SERVE_TLS_LIFECYCLE_RESULT_2026-11-04.md)；
[SRV-10f TLS观测与到期告警合同](SERVE_TLS_OBSERVATION_2026-11-04.md)、
[SRV-10g 显式客户端来源边界合同](SERVE_GATEWAY_SOURCES_2026-11-04.md)及
[本机来源/双Key真实闭环限定接受](SERVE_GATEWAY_SOURCES_RESULT_2026-11-04.md)、
[本机通知与真实工具短验](SERVE_TLS_OBSERVATION_RESULT_2026-11-04.md)及
[只读观察器操作手册](../tools/serve_tls/README.md)；
[SRV-10c客户端状态隔离与请求预算开发合同](SERVE_CLIENT_ISOLATION_2026-11-04.md)、
[本机限定接受](SERVE_CLIENT_RESULT_2026-11-04.md)及
[实际默认交付与回退](SERVE_CLIENT_DELIVERED_2026-11-04.md)；
[SRV-11项目任务持久化与恢复](SERVE_PROJECT_TASKS_2026-11-04.md)、
[真实进程恢复结果](SERVE_PROJECT_TASKS_RESULT_2026-11-04.md)、
[短验冻结](SERVE_PROJECT_TASKS_SHORT_2026-11-04.md)及
[任务操作说明](../tools/project_tasks/README.md)；
[SRV-11b任务预算与逐轮预检](SERVE_PROJECT_TASK_BUDGET_2026-11-04.md)及
[双客户端真实闭环结果](SERVE_PROJECT_TASK_BUDGET_RESULT_2026-11-04.md)；
[SRV-11c任务源码/同客户端Key迁移](SERVE_TASK_MIGRATION_2026-11-04.md)、
[原失败后的有界续验](SERVE_TASK_MIGRATION_CONTINUE_2026-11-04.md)及
[真实迁移结果](SERVE_TASK_MIGRATION_RESULT_2026-11-04.md)；
[SRV-11d终态归档与永久保键](SERVE_TASK_ARCHIVE_2026-11-04.md)及
[真实文件操作中断/双客户端短验](SERVE_TASK_ARCHIVE_RESULT_2026-11-04.md)；
[SRV-11e一致性备份与单活恢复交接](SERVE_TASK_BACKUP_2026-11-04.md)、
[有界短验清单](SERVE_TASK_BACKUP_SHORT_2026-11-04.md)及
[真实工具结果跨库续完/未知保持](SERVE_TASK_BACKUP_RESULT_2026-11-04.md)；
[SRV-11f管理命令错误合同](SERVE_TASK_ERRORS_2026-11-04.md)与
[错误JSON Schema](project-task-errors-v1.schema.json)、
[原驱动失败后的离线续验](SERVE_TASK_ERRORS_FINISH_2026-11-04.md)与
[真实短验限定结果](SERVE_TASK_ERRORS_RESULT_2026-11-04.md)；
[SRV-11g任务CA迁移与连接材料绑定](SERVE_TASK_TRUST_2026-11-04.md)及
[双CA真实恢复与永久键限定验收](SERVE_TASK_TRUST_RESULT_2026-11-04.md)；
[SRV-11h已审核协议迁移合同](SERVE_TASK_PROTOCOL_2026-11-04.md)及
[真实两版本交接与永久键限定验收](SERVE_TASK_PROTOCOL_RESULT_2026-11-04.md)；
[工具与结构化输入错误路径](SERVE_ERROR_PARAMS_2026-11-04.md)及
[真实双Key短验与默认交付](SERVE_ERROR_PARAMS_RESULT_2026-11-04.md)；
[SRV-12e跨运行目录准入与私有留存](SERVE_RETENTION_2026-11-04.md)、
[本机短验结果](SERVE_RETENTION_RESULT_2026-11-04.md)及
[运行/留存说明](../tools/serve_retention/README.md)；
[SRV-10d客户端策略托管闭环与长验交接](SERVE_CLIENT_MANAGED_2026-11-04.md)、
[本机短验结果](SERVE_CLIENT_MANAGED_RESULT_2026-11-04.md)及
[用户长验入口](../tools/serve_clients/README.md)；
[SRV-12c通知链路开发合同](SERVE_NOTIFY_2026-11-04.md)、
[真实通知/恢复冻结矩阵](SERVE_NOTIFY_GPU_2026-11-04.md)及
[本机接收/真实服务恢复限定结果](SERVE_NOTIFY_RESULT_2026-11-04.md)；
[SRV-12d独立接收端心跳合同](SERVE_NOTIFY_WATCHDOG_2026-11-04.md)、
[真实静默/恢复短验矩阵](SERVE_NOTIFY_WATCHDOG_GPU_2026-11-04.md)及
[本机限定接受结果](SERVE_NOTIFY_WATCHDOG_RESULT_2026-11-04.md)；
[SRV-17失联后的只读核验合同](SERVE_INSPECTION_2026-11-03.md)及
[真实托管/工具/只读状态结果](SERVE_INSPECTION_RESULT_2026-11-03.md)；
[SRV-02f设备资源故障合同](SERVE_DEVICE_MEMORY_2026-11-03.md)、
[SSE取证纠正](SERVE_DEVICE_MEMORY_CORRECTION_2026-11-03.md)及
[实际工具/缓存/故障验收与交付](SERVE_DEVICE_MEMORY_RESULT_2026-11-03.md)；
[SRV-13发布身份、小时段及退出/重启/回退合同](SERVE_LIFECYCLE_2026-11-03.md)；
[原停机失败、定向修复与实际回退/安装结果](SERVE_LIFECYCLE_RESULT_2026-11-03.md)。
[SRV-06文本停止交付、跨块/MTP/工具终态、失败与回退](SERVE_TEXT_STOP_RESULT_2026-11-03.md)。
[SRV-05b真实预算交付、质量修复、MTP/缓存及完整证据](SERVE_THINKING_HTTP_RESULT_2026-11-03.md)；
[先前开发和未完成HTTP记录](SERVE_THINKING_BUDGET_RESULT_2026-11-03.md)保留。
[2026-11-02 Serve 阶段队列、依赖与验收出口](PHASES.md#队列与依赖)。
[serve 全链路审计、具体遗漏与防漏检查](SERVE_COMPLETENESS_AUDIT_2026-11-02.md)。
[输入合同 A 组修复、真实 JSON/SSE 工具闭环与默认交付](SERVE_INPUT_CONTRACT_2026-11-02.md)。
[观测与资源首组](SERVE_RESOURCE_BOUNDARIES_2026-11-02.md)、
[编译/匹配隔离交付、超时/地址空间限制与回退](SERVE_GRAMMAR_ISOLATION_2026-11-02.md)。
[工具选择 / 结构化输出实现合同](STRUCTURED_OUTPUT_DEVELOPMENT_2026-11-02.md)、
[有界验收与交付结果](STRUCTURED_OUTPUT_RESULT_2026-11-02.md)。
[32项 vLLM 服务遗漏盘点](VLLM_SERVICE_GAPS_2026-11-02.md)；
[首批交付、真实 SDK/资料查询、275份证据与回退](APPLICATION_SERVICE_RESULT_2026-11-02.md)。

聊天接入：[messages客户端、流式重组与只读工具往返](AGENT_TOOL_CLIENT_2026-11-02.md)；
[服务端工具/推理输出协议](RESPONSE_PARSING_2026-11-02.md)。
[带ID工具历史关联与后续开发准备](CHAT_TOOL_HISTORY_2026-11-02.md)。
[能力声明、统一有界验收入口与失败恢复](CHAT_INTEGRATION_PREP_2026-11-02.md)
有界业务验收通过：158项CPU/模板、8真实故障、23生成/10负例HTTP；
见[验收结果与证据](CHAT_BUSINESS_ACCEPTANCE_2026-11-02.md)。
聊天接入 830694ce、应用服务 c3772d11 的后续默认为结构化输出
957211c7 / 9eba5472，再更新输入合同 ea678009 / 90372798；当前为
停机修复c597adc3 / a350c978；直接上一版观测隔离3cd3994d / bb620240
及更早内存准入84d16983 / c5203331保留完整回退链。
外部 vLLM 已按授权停止，当前交付后 GPU 释放；
原[正式交付、98份证据与回退](CHAT_DELIVERY_2026-11-02.md)保留。
[完整工具往返、真实中断与日志崩溃场景准备](CHAT_ACCEPTANCE_SCENARIOS_2026-11-02.md)。
最新专项：[main复审四项修复交付、证据与回退](MAIN_REAUDIT_FIX_RESULT_2026-10-31.md)；
[修复范围与冻结预算](MAIN_REAUDIT_FIX_PLAN_2026-10-31.md)；
[main修复后复审：4项P2既有遗漏与回归检查](MAIN_REAUDIT_2026-10-31.md)；
[审计8项P2主线合入与分支清理](AUDIT_P2_RESULT_2026-10-31.md#主线合入2026-10-31)；
[全部交付、证据与回退](AUDIT_P2_RESULT_2026-10-31.md)；
[权重/SSD驻留修复结果](AUDIT_P2_STAGE1_RESULT_2026-10-31.md)；
[容量/监督修复结果](AUDIT_P2_STAGE2_RESULT_2026-10-31.md)；
[三阶段修复范围与第一阶段合同](AUDIT_P2_FIX_PLAN_2026-10-31.md)；
[项目全面审计：8项P2、复现与覆盖边界](PROJECT_AUDIT_2026-10-31.md)；
[Serve两项审计收尾主线合入与分支清理](SERVE_CLOSEOUT_RESULT_2026-10-31.md#主线合入2026-10-31)；
[Serve两项审计收尾结果与默认交付](SERVE_CLOSEOUT_RESULT_2026-10-31.md)；
[Serve响应头与有效私有缓存负向验收冻结范围](SERVE_CLOSEOUT_2026-10-31.md)；
[Serve可靠性主线合入与分支收尾](SERVE_RELIABILITY_2026-10-30.md#主线合入2026-10-31)；
[Serve可靠性结果、指标与回退](SERVE_RELIABILITY_2026-10-30.md)；
[Serve冻结范围与预算](SERVE_RELIABILITY_PLAN_2026-10-30.md)；
[私有会话增量保存独立交付、收益与回退](SESSION_INCREMENTAL_DELIVERED_2026-10-29.md)；
[独立交付冻结合同](SESSION_INCREMENTAL_DELIVERY_PLAN_2026-10-29.md)；
[原增量研究结果与限制](SESSION_INCREMENTAL_RESULT_2026-10-29.md)；
[会话缓存与prefix主线合入、接受及收尾](SESSION_PREFIX_MAIN_MERGE_2026-10-29.md)；
[显式公共种子验收及交付](PREFIX_SEED_RESULT_2026-10-28.md)；
[显式种子冻结方案](PREFIX_SEED_PLAN_2026-10-28.md)；
[跨会话prefix共享结果及NO_GO](PREFIX_CACHE_RESULT_2026-10-28.md)；
[可配置检查点与事前状态合同](PREFIX_CACHE_PLAN_2026-10-28.md)；
[完整会话缓存验收、交付与回退](SESSION_CACHE_RESULT_2026-10-27.md)；
[完整状态合同与有界方案](SESSION_CACHE_PLAN_2026-10-27.md)；
[会话缓存阶段过程](SESSION_CACHE_PROGRESS_2026-10-27.md)；
[suffix与长短agent主线合入/分支收尾](MTP_SUFFIX_MAIN_MERGE_2026-10-27.md)；
[长短agent已交付与使用/回退](MTP_SUFFIX_AGENT_DELIVERED_2026-10-27.md)；
[用户本项接受与健康预算](MTP_SUFFIX_AGENT_ACCEPTANCE_2026-10-27.md)；
[长短agent完整补测与原门槛判定](MTP_SUFFIX_AGENT_CONFIRM_RESULT_2026-10-27.md)；
[补齐事前方案](MTP_SUFFIX_AGENT_CONFIRM_PLAN_2026-10-27.md)；
[长短agent前轮NO_GO归档](MTP_SUFFIX_AGENT_RESULTS_2026-10-27.md)；
[长短agent事前方案](MTP_SUFFIX_AGENT_PLAN_2026-10-27.md)；
[固定k3 suffix正式交付](MTP_SUFFIX_DELIVERED_2026-10-27.md)；
[按需分类B验收及保护原值](MTP_SUFFIX_LAZY_ACCEPTANCE_2026-10-26.md)；
[因果A结果](MTP_SUFFIX_CAUSAL_RESULTS_2026-10-26.md)；
[因果消融与修复方案（已执行）](MTP_SUFFIX_CAUSAL_PLAN_2026-10-26.md)；
[200K/8K GPU对照与最终不交付决定](MTP_SUFFIX_FINAL_OBSERVATION_2026-10-26.md)；
[超限材料核对与ON复用](MTP_SUFFIX_LOG_REUSE_2026-10-26.md)；
[200K筛选采集与分析期限](MTP_SUFFIX_PROJECTED_200K_2026-10-26.md)；
[精确确认行筛选CPU核对](MTP_SUFFIX_ACK_PROJECTION_2026-10-26.md)；
[阻塞客户端观察与日志量定位](MTP_SUFFIX_CLIENT_OBSERVER_2026-10-26.md)；
[8K GPU区间与200K容量边界](MTP_SUFFIX_GPU_OBSERVATION_2026-10-26.md)；
[目标优先退出](MTP_SUFFIX_TARGET_FIRST_2026-10-26.md)；
[日志流CPU修复](MTP_SUFFIX_LOGSTREAM_2026-10-26.md)；
[流式GPU补测停止](MTP_SUFFIX_STREAM_PAIRS_2026-10-26.md)；
[GPU对照有界停止](MTP_SUFFIX_GPU_PAIRS_2026-10-26.md)；
[实际8K参数机制](MTP_SUFFIX_MODEL_LEDGER_2026-10-26.md)；
[回调身份与固定机制对照](MTP_SUFFIX_CALLBACK_PAIRING_2026-10-26.md)；
[生产链接依赖修复](MTP_SUFFIX_MEMSET_LINK_2026-10-26.md)；
[固定GEMM参数诊断](MTP_SUFFIX_MEMSET_PARAMETER_2026-10-26.md)；
[报告绑定修复与有限证据](MTP_SUFFIX_REPORT_BINDING_2026-10-26.md)；
[同步收尾验证](MTP_SUFFIX_SYNCHRONOUS_2026-10-26.md)；
[API自动收尾验证](MTP_SUFFIX_AUTOMATIC_2026-10-26.md)；
[新采集工具资格](MTP_SUFFIX_NSYS_265_2026-10-26.md)；
[采集合同与固定依赖候选](MTP_SUFFIX_COLLECTOR_DEPENDENCY_2026-10-26.md)；
[固定k3 suffix交付目标](MTP_SUFFIX_DELIVERY_2026-10-26.md)；
[fixture退出监控修复与Nsight补测](MTP_SUFFIX_NSYS_RERUN_2026-10-24.md)；
[Nsight收尾诊断](MTP_SUFFIX_NSYS_2026-10-24.md)；
[修复客户端监控后执行观测](MTP_SUFFIX_EXECUTION_RERUN_2026-10-24.md)；
[suffix执行区间观测](MTP_SUFFIX_EXECUTION_2026-10-24.md)；
前轮专项：[suffix修复监控后再验证](MTP_SUFFIX_ZERO_HIT_RERUN_2026-10-24.md)；
[suffix零命中成本诊断](MTP_SUFFIX_ZERO_HIT_2026-10-24.md)；
前轮结果：[suffix长匹配准入改进](MTP_SUFFIX_ADMISSION_2026-10-24.md)；
前轮结果：[数字格式suffix准入改进](MTP_SUFFIX_NUMERIC_GATE_2026-10-23.md)；
机制诊断见[8K回退离线取证](MTP_SUFFIX_8K_DIAGNOSIS_2026-10-23.md)；
原决定见[固定k3 suffix有界验收与NO_GO归档](MTP_SUFFIX_K3_2026-10-23.md)。
启动参数与三种解码配置见[根README使用说明](../README.md#使用)；
当前待办见[任务与缺口](STATUS.md#全部任务进展与剩余缺口)。

本目录包含当前入口与按日期冻结的历史报告。先读[STATUS](STATUS.md)和
[EVALUATION](EVALUATION.md)；下表专题的“进行中/下一步/当前”仅代表成文
时的状态，不是当前任务队列或发布承诺。实现以src/代码为准。

| 文档 | 职责 | 更新时机 |
|---|---|---|
| [五个参考项目阶段收尾](REFERENCE_LEARNING_CLOSEOUT_2026-10-29.md) | 固定源码、已吸收能力、未移植项与需求触发条件 | 本轮完成；新证据成立后另立任务 |
| [显式公共种子交付](PREFIX_SEED_RESULT_2026-10-28.md) | 可配置公共边界、每请求单种子、子代理默认只读，1长＋3短两head收益 | 279HTTP/19服务/2fixture；6f37/5fdc交付，8K与32K冻结目标全部达成，统计非劣未建立 |
| [跨会话prefix共享结果](PREFIX_CACHE_RESULT_2026-10-28.md) | 完整状态共享、可配置检查点、两head净收益与写入成本 | 104HTTP/6服务/3fixture；功能合同通过，目标未全满足，NO_GO保持09fe |
| [完整会话缓存交付](SESSION_CACHE_RESULT_2026-10-27.md) | 同进程完整目标/draft状态SSD快照、跨槽恢复、两head净收益和五档原值 | 233HTTP/14服务/2状态fixture；09fe/5027交付，显式启用，总体非劣未建立 |
| [suffix阶段主线合入](MTP_SUFFIX_MAIN_MERGE_2026-10-27.md) | 58提交快进合入、160源码核验、旧tip/main保留锚点及分支清理 | main已推送，已交付程序与验收范围不变，工作区和证据保留 |
| [长短agent交付](MTP_SUFFIX_AGENT_DELIVERED_2026-10-27.md) | f2a6程序/发布元数据、1长＋3短用法、回退包与健康 | 用户接受实测收益/负点，2实际启动3HTTP通过；原优化FAIL保留，无常驻服务 |
| [长短agent本项接受](MTP_SUFFIX_AGENT_ACCEPTANCE_2026-10-27.md) | 用户原话、范围、原值、健康预算及失败出口 | 特定身份工程接受，不扩展通用容差或追认3%优化目标 |
| [长短agent完整判定](MTP_SUFFIX_AGENT_CONFIRM_RESULT_2026-10-27.md) | 补93HTTP累计320，19组保护输出全一致，4252监控全flush | 保留原门槛下优化/交付拒绝；其后用户接受及部署见新交付记录 |
| [长短agent并发结果](MTP_SUFFIX_AGENT_RESULTS_2026-10-27.md) | 227HTTP、两head长短重复对照、容量/分块prefill/32短请求准入 | subset未达3%decode目标；单流保护缺93请求、期限届满，NO_GO归档，90f保持 |
| [长短agent事前方案](MTP_SUFFIX_AGENT_PLAN_2026-10-27.md) | 208896+3×65536、prefill4096、两head有界矩阵 | 冻结记录；阶段已结束，不自动重启或扩样 |
| [固定k3 suffix交付](MTP_SUFFIX_DELIVERED_2026-10-27.md) | 显式启用90f、回退包、2启动3HTTP健康 | 有限工程接受并交付，统计非劣未建立，full默认不变 |
| [按需分类B验收](MTP_SUFFIX_LAZY_ACCEPTANCE_2026-10-26.md) | 226HTTP、两head重复收益与完整五档/普通decode | 四收益目标满足；保护原值及剩余风险公开，不扩样 |
| [因果A结果](MTP_SUFFIX_CAUSAL_RESULTS_2026-10-26.md) | 60HTTP、同路径/处理前负控、唯一B选择 | 删除全词表启动Decode；旧200K因果未确认 |
| [GPU对照有界停止](MTP_SUFFIX_GPU_PAIRS_2026-10-26.md) | 真实8K/200K四臂有限GPU比较 | CPU37通过；首8K日志超限ENV_ABORT，0有效capture，保护NO_GO保持 |
| [实际8K参数机制](MTP_SUFFIX_MODEL_LEDGER_2026-10-26.md) | 独立CUPTI参数观察及单次真实HTTP | CPU28/固定控制/实际8K通过；6381实参0，7902非零活动全覆盖，非性能验收 |
| [回调身份与固定机制对照](MTP_SUFFIX_CALLBACK_PAIRING_2026-10-26.md) | 共享回调ID/线程口径、原日志复用及条件Nsight | CPU23、原日志参数及单次Nsight局部机制有效；warning/全模型边界保留，0模型HTTP |
| [生产链接依赖修复](MTP_SUFFIX_MEMSET_LINK_2026-10-26.md) | 原HC对象及固定参数binary身份 | 唯一构建通过，CUPTI正常退出但原解析INVALID，后续只复用原日志修复 |
| [固定GEMM参数诊断](MTP_SUFFIX_MEMSET_PARAMETER_2026-10-26.md) | 独立CUPTI参数/条件Nsight与不可变日志前缀 | CPU55通过；两次构建后漏生产对象停止，0GPU/模型/HTTP；最小依赖修正待后续 |
| [报告绑定修复](MTP_SUFFIX_REPORT_BINDING_2026-10-26.md) | 同步屏障后唯一owned报告/SHA绑定 | CPU32及两真实控制绑定通过；warning门未过、早期日志收据审计FAIL并局部核对，0模型HTTP |
| [同步收尾验证](MTP_SUFFIX_SYNCHRONOUS_2026-10-26.md) | repeat:1:sync与目标成功返回收据 | CPU62；Generated文字门超时ENV_ABORT，具体修复见报告绑定阶段 |
| [API自动收尾验证](MTP_SUFFIX_AUTOMATIC_2026-10-26.md) | 自动API stop与回调完成确认 | CPU46通过；报告已生成但回调未闭合，ENV_ABORT/0HTTP，不交付 |
| [新采集工具资格](MTP_SUFFIX_NSYS_265_2026-10-26.md) | 固定2026.5.1.161、两控制及条件6HTTP | 首控制仍拒绝stop；ENV_ABORT，0模型HTTP，审计与负向归档 |
| [采集合同与固定依赖候选](MTP_SUFFIX_COLLECTOR_DEPENDENCY_2026-10-26.md) | 完整目标矩阵、官方合同因果修正、单一2026.5.1包 | 包身份准备证据；资格另见新阶段 |
| [固定k3 suffix交付目标](MTP_SUFFIX_DELIVERY_2026-10-26.md) | interactive采集工具与条件200K/8K GPU对照 | CPU32通过；首控制仍拒绝stop，ENV_ABORT，0模型HTTP，负向归档不交付 |
| [fixture退出监控修复与Nsight补测](MTP_SUFFIX_NSYS_RERUN_2026-10-24.md) | PF_EXITING有界pending、四收尾控制 | CPU97/原生64通过；11/11采样，第三组控制生命周期错误ENV_ABORT，0模型请求 |
| [Nsight收尾诊断](MTP_SUFFIX_NSYS_2026-10-24.md) | 已知工作、负控、memory coverage | 首fixture退出监控ENV_ABORT；目标warning未定，保持交付版 |
| [修复客户端监控后执行观测](MTP_SUFFIX_EXECUTION_RERUN_2026-10-24.md) | 正常/CPU/profile分阶段观测 | 37正常+6CPU局部有效；首profile完整性门拒绝，GPU矩阵未完成 |
| [suffix执行区间观测](MTP_SUFFIX_EXECUTION_2026-10-24.md) | prefill/神经草稿CPU双钟与NVTX | 4响应后监控ENV_ABORT；CPU/GPU定位未执行，保持交付版 |
| [suffix修复监控后再验证](MTP_SUFFIX_ZERO_HIT_RERUN_2026-10-24.md) | 正常收益/首long干预/分层计时 | 56HTTP/12启动有效；重复收益复现，根因未定，保持交付版 |
| [suffix零命中成本](MTP_SUFFIX_ZERO_HIT_2026-10-24.md) | TTFT前段/解码归因、同身份控制、只读遥测 | 冻结26HTTP诊断；候选需机制支持，全任务有界 |
| [suffix长匹配准入](MTP_SUFFIX_ADMISSION_2026-10-24.md) | 45K/8K步序原因、固定32-token门、两head重复保护 | 250HTTP完成；旧8K/45K额外工作消除、两head重复获益，耗时保护未闭合，NO_GO封存 |
| [数字格式suffix准入](MTP_SUFFIX_NUMERIC_GATE_2026-10-23.md) | 确定性过滤、两head配对块、新旧材料分离 | 238HTTP完成；重复收益保留，旧8K工作门与45K保护失败，NO_GO封存 |
| [8K suffix回退诊断](MTP_SUFFIX_8K_DIAGNOSIS_2026-10-23.md) | 数字短匹配重放、额外目标工作、注意力阈值边界 | 离线研究完成，0新增GPU/HTTP，NO_GO保持 |
| [固定k3 suffix草稿](MTP_SUFFIX_K3_2026-10-23.md) | 请求局部索引、独立状态合同、两head五档及成本 | NO_GO：4K/8K保护回退，默认保持 |
| [独立草稿head与SHA2主线合入](MTP_SUBSET_MAIN_MERGE_2026-10-23.md) | main身份、两级回退包、证据复用与分支整理 | 合入并推送，原工作区及证据保留 |
| [SHA2启动校验优化](SHA2_STARTUP_2026-10-23.md) | 完整hash硬件加速、两模式五档及回退 | 有界接受，启动中位减少25.276秒 |
| [独立BF16草稿head修正版验收](MTP_SUBSET_RESUME_2026-10-23.md) | 唯一65536行子集、直接合同、两模式五档及成本 | 有界接受，显式启用 |
| [GDS最小实验与C128历史数据](GDS_MINIMAL_EXPERIMENT_2026-10-21.md) | 严格/兼容实际路径、字节校验、库缓冲限制及历史prefill/decode | 实机诊断完成，未接受原生GDS或性能优化 |
| [SSD offload合同](SSD_OFFLOAD_CONTRACT.md) | SSD唯一容量后备、DRAM缓存/中转和逻辑/物理I/O定义 | 用户明确原则，当前规范 |
| [NVIDIA SSD直读评估](SSD_DIRECT_IO_EVALUATION_2026-10-21.md) | GDS平台资格、本机只读盘点、权重布局与工程优先级 | 原生GDS暂不接入，SSD主线继续 |
| [SSD offload前提对齐审计](SSD_OFFLOAD_ALIGNMENT_AUDIT_2026-10-21.md) | 近期代码/缓存条件与SSD目标对齐、后续优先级 | 只读审计完成，先核验SSD资源与读取约束 |
| [启动资源计划正式交付](STARTUP_DELIVERY_2026-10-21.md) | 正式运行时、实际默认与有界验收/部署 | 已交付默认5a456351，回退与证据封存 |
| [启动资源计划的临时锁页准备](STARTUP_CACHE_PREPARATION_2026-10-21.md) | 实际预热归属、默认MTP/重启/容量边界与回收 | 有界可靠性通过，默认保持 |
| [配置推导启动资源计划](STARTUP_RESOURCE_PLAN_2026-10-20.md) | 配置/形状、MTP启动资源与所有权合同 | 实现与早期失败历史；验收见续项 |
| [完整热启动设备预留原型](DEVICE_RESERVE_STARTUP_2026-10-20.md) | 真实启动清单预留、失败回收及完整热启动验证 | 固定配置两次通过，独立原型收尾、默认不变 |
| [完整热缓存物理回收时间轴](WARM_RECLAIM_TIMELINE_2026-10-20.md) | order9规整定位、唯一前置规整失败及原始证据 | 有界诊断完成，热启动未修复 |
| [首分叉局部重放](UPSTREAM_LOCAL_REPLAY_2026-10-20.md) | GEMV精确FP32、GDN前缀状态和单a干预通过；cuBLAS解释待闭合 | 调查进行中 |
| [上游首分叉捕获](UPSTREAM_FIRST_FORK_CAPTURE_2026-10-19.md) | layer0 a[43]同输入差异与精确点积，根因待闭合 | 调查进行中 |
| [真实文本MoE捕获与重放](MOE_REPLAY_REAL_INPUT_RESULT_2026-10-19.md) | 完整token身份、真实层输入、同形状逐位与T1/T4分项报告 | 诊断合同通过 |
| [主干MoE固定IDs诊断](MOE_REPLAY_A1_2026-10-19.md) | 独立入口、固定夹具、同形状逐位/当前分数语义及正常路径保护 | A1诊断交付 |
| [B1a默认入口部署](MTP_POSITION_B1A_DEPLOY_2026-10-18.md) | 已验证B部署、身份修正、A回退；服务保持停止 | 当前部署 |
| [B1a主线交付](MTP_POSITION_B1A_MERGE_2026-10-18.md) | 有限工程接受、主线合入、回退与部署边界 | 当前交付 |
| [B1a最终交付审查](MTP_POSITION_B1A_FINAL_REVIEW_2026-10-18.md) | 零采样最终审查、风险与有限工程接受依据 | 已采纳 |
| [简化改动规则草案](EVALUATION_SIMPLIFICATION_DRAFT_2026-10-18.md) | 原提案保留；已纳入EVALUATION | 已采纳 |
| [B1a条件判定补验卡](MTP_POSITION_B1A_DECISION_PLAN_2026-10-18.md) | 300请求及0.2%门禁已撤回；保留未执行历史 | 已撤回 |
| [B1a同期补验结果](MTP_POSITION_B1A_AB60_RESULT_2026-10-18.md) | 60请求通过、两模式五档同期实测与剩余判定工作 | 当前交付 |
| [B1a同期对照冻结卡](MTP_POSITION_B1A_AB60_PLAN_2026-10-18.md) | 60请求描述对照、证据增量、停止与未决归档；已执行 | 冻结依据 |
| [B1a基线后复审](MTP_POSITION_B1A_AFTER_BASELINE_2026-10-18.md) | 新基线的增量证据、剩余缺口与有界出口 | 当前审查 |
| [no-MTP基线实测](NO_MTP_BASELINE_RESULT_2026-10-18.md) | 41请求描述基线、两次启动差异与原始证据 | 当前交付 |
| [no-MTP有界基线设计](NO_MTP_BASELINE_BOUNDED_2026-10-18.md) | 41请求冻结设计；已执行，结果单独归档 | 本阶段 |
| [描述与代码核对](DESCRIPTION_AUDIT_2026-10-17.md) | README/CLI/架构差异与构建身份 | 描述变化时 |
| [工具与规则收敛](MAIN_CONVERGENCE_2026-10-17.md) | 主线交付边界、证据复用与阶段 | 当前交付 |
| [研究归档](ARCHIVED_RESEARCH.md) | 固定历史、失败证据及恢复入口 | 归档变化时 |
| [MTP数值收口](MTP_NUMERICAL_CLOSURE_2026-10-16.md) | 独立前缀合同、PLE上传修复与新运行时验收 | 当前阶段 |
| [MTP归并候选结果](MTP_MAINLINE_READY_2026-10-16.md) | 原冻结binary验收、五项历史失败与回退 | PLE修复前历史 |
| [MTP归并边界决策](MTP_MERGE_BOUNDARY_2026-10-15.md) | 两套MTP实现归并边界、策略A裁决与逐文件归并计划 | 2026-10-16恢复与共用合同补正 |
| [MTP基础修复交付](MTP_FOUNDATION_2026-10-08.md) | 基础修复、原跨模式失败与证据复用边界 | 2026-10-08历史交付 |
| [MTP主线交付结果](MTP_MAINLINE_RESULT_2026-10-09.md) | 已合入main的有限能力、验证归属、成本与回退点 | 2026-10-09交付完成 |
| [MTP主线交付条件](MTP_MAINLINE_READINESS_2026-10-09.md) | 入口与集成阻碍清单、修复及实际合入 | 2026-10-09交付完成 |
| [MTP sequential有限正确性验收](MTP_STRICT_RESULT_2026-10-09.md) | 独立正确性证据、原失败与五档成本 | 2026-10-09历史阶段 |
| [MTP严格greedy基线](MTP_STRICT_BASELINE_2026-10-09.md) | 显式sequential target接口、状态与验收边界 | 2026-10-09历史阶段 |
| [MTP阶段性转正计划](MTP_RELEASE_PLAN_2026-10-08.md) | 基础修复PR、有限支持准入与冻结验收清单 | 2026-10-09历史阶段 |
| [MTP数值准入设计](MTP_NUMERICAL_ADMISSION_DESIGN_2026-10-08.md) | 快速T4与严格普通greedy合同、状态所有权和代价 | 合同明确时 |
| [主线存储准备](STORAGE_READY_2026-10-07.md) | 可再生成缓存清理、原始证据保护与可用容量 | 本轮整理 |
| [主线收尾与分支交接](MAIN_WRAPUP_2026-10-07.md) | 精选研究工具、公共 I/O/预算修复、历史 NO_GO 索引与验证边界 | 本轮收尾 |
| [OFFLOAD_AUTONOMOUS_2026-10-03.md](OFFLOAD_AUTONOMOUS_2026-10-03.md) | 十小时自主队列、在线候选与冻结HTTP决定门槛 | 历史队列；不作为当前活动目标 |
| [OFFLOAD_REPLAY_2026-10-02.md](OFFLOAD_REPLAY_2026-10-02.md) | 实际分块/驻留离线回放与候选收益边界 | Goal完成：重排减少约6%–7% GPU补载，未接受性能 |
| [OFFLOAD_RAM_PROTOCOL_2026-10-02.md](OFFLOAD_RAM_PROTOCOL_2026-10-02.md) | RAM预算修复、缓存/实际IO协议与有界对照 | Goal完成；完整物理RAM及受限cg IO归属仍未闭合 |
| [MOE_OFFLOAD_REPAIR_2026-10-02.md](MOE_OFFLOAD_REPAIR_2026-10-02.md) | offload 基础修复 Goal 范围、身份与验证出口 | 修复与有界验证完成；总物理峰值未知 |
| [MOE_OFFLOAD_DIAGNOSIS_2026-10-02.md](MOE_OFFLOAD_DIAGNOSIS_2026-10-02.md) | offload 分支、代码缺陷、内存/验收/离线方法审查及推进建议 | 诊断快照；后续修复见修复阶段 |
| [GDN_VECTOR_LOAD_2026-09-21.md](GDN_VECTOR_LOAD_2026-09-21.md) | GDN 连续读取、完整 E2E 与状态等价证据 | 本轮验证更新 |
| [2026-09-21 状态历史](HISTORY_STATUS_2026-09-21.md) | 完整保留 fcb5925 时的阶段记录，当前状态已精简 | 历史快照 |
| [GRFrame read/write](GRFRAME_READWRITE_2026-09-21.md) | 提前 inject、frame 所有权与阶段验收 | 验收进行中 |
| [GRFRAME_NORMED_REUSE_2026-09-21.md](GRFRAME_NORMED_REUSE_2026-09-21.md) | normed 区域复用候选、容量边界与 E2E 门禁 |
| [DECODER_WORKSPACE_LAYOUT_2026-09-21.md](DECODER_WORKSPACE_LAYOUT_2026-09-21.md) | decoder 容量与偏移单源化候选及布局对照 |
| [NORMED_MOE_ALIAS_2026-09-21.md](NORMED_MOE_ALIAS_2026-09-21.md) | normed 借用 MoE 区域的别名、生命周期与容量验收 |
| [GRREAD_SCRATCH_2026-09-21.md](GRREAD_SCRATCH_2026-09-21.md) | GRRead down/up 接受，分配各 554→362/步，性能持平 |
| [GRFRAME_GATE_2026-09-21.md](GRFRAME_GATE_2026-09-21.md) | gate 工作区已接受，分配各 362→266/步，新增 64 KiB |
| [DECODER_RESOURCE_CONTRACT_2026-09-21.md](DECODER_RESOURCE_CONTRACT_2026-09-21.md) | 资源合同已接受，布局与错误合同检查通过，性能持平 |
| [PREFILL_CHUNK_SEQUENCE_2026-09-21.md](PREFILL_CHUNK_SEQUENCE_2026-09-21.md) | 文本分块 prefill 序列接口候选 | 状态边界演进时 |
| [SERVE_READBACK_COMMIT_2026-09-21.md](SERVE_READBACK_COMMIT_2026-09-21.md) | serve GPU 结果发布边界候选与验收范围 | 跟踪结果提交时 |
| [LINEAR_SCRATCH_OWNER_2026-09-21.md](LINEAR_SCRATCH_OWNER_2026-09-21.md) | 线性 scratch 所有权复核通过，时间线运行中 |
| [GRREAD_PAIR_MIX_2026-09-21.md](GRREAD_PAIR_MIX_2026-09-21.md) | GRRead 成对读取已接受，TTFT 改善、decode 持平 |
| [GRWRITE_READ_FUSION_2026-09-21.md](GRWRITE_READ_FUSION_2026-09-21.md) | 首版未接受；向量读取第二版完整验收通过，TTFT 改善 |
| [短路径 top-k](SHORT_TOPK_2026-09-21.md) | 精确选择、完整 E2E 与局部时间线 | 本轮验收完成 |
| [短上下文索引打分](INDEXER_DECODE_2026-09-21.md) | CTA 映射、逐位分数与配对 HTTP | 本轮验收完成 |
| [Decode 多级 top-k](DECODE_TOPK_2026-09-21.md) | 寄存器网络、完整 E2E 与逐位证据 | 本轮验收完成 |
| [QSA 输出列分片](QSA_DECODE_SPLIT_2026-09-21.md) | 单 token 四分输出、完整 E2E 与逐位证据 | 本轮验收完成 |
| [MoE 设备执行](MOE_DEVICE_DECODE_2026-09-21.md) | 单 token GPU 专家执行、五档 E2E 与同步计数 | 本轮验收完成 |
| [TOPK_REGISTER_NETWORK_2026-09-21.md](TOPK_REGISTER_NETWORK_2026-09-21.md) | 流式 top-k 网络寄存器化候选与验收 | 本轮验证更新 |
| [HC_GATE_FUSION_2026-09-21.md](HC_GATE_FUSION_2026-09-21.md) | HC 投影与 gate 融合候选和验收 | 本轮验证更新 |
| [GEMV_STAGING_2026-09-21.md](GEMV_STAGING_2026-09-21.md) | BF16 GEMV 输入搬运候选与验收 | 本轮验证更新 |
| [HC_INJECT_GEMV_2026-09-21.md](HC_INJECT_GEMV_2026-09-21.md) | HC 四输出 decode 投影形状分析与验收 | 本轮验证更新 |
| [LINEAR_WORKSPACE_2026-09-21.md](LINEAR_WORKSPACE_2026-09-21.md) | 线性注意力临时缓冲生命周期及合并分配验收 | 本轮验证更新 |
| [MOE_ROUTING_ALLOC_2026-09-21.md](MOE_ROUTING_ALLOC_2026-09-21.md) | MoE 分配隔离实验与合并分配验收 | 本轮验证更新 |
| [MOE_WORKSPACE_2026-09-21.md](MOE_WORKSPACE_2026-09-21.md) | MoE 路由元数据生命周期与 E2E 验收 | 本轮验证更新 |
| [SPARSE_LAYOUT_2026-09-21.md](SPARSE_LAYOUT_2026-09-21.md) | 稀疏注意力 shared 行布局、E2E 与逐位数值验证 | 本轮验证更新 |
| [TOPK_WARP_2026-09-20.md](TOPK_WARP_2026-09-20.md) | 流式 top-k warp 交换、失败候选与 E2E 验收 | 本轮验证更新 |
| [OUTPUT_LIMIT_2026-09-20.md](OUTPUT_LIMIT_2026-09-20.md) | 输出上限后的无用前向修复、边界与五档 E2E | 本轮验证更新 |
| [HTTP_TIMELINE_2026-09-20.md](HTTP_TIMELINE_2026-09-20.md) | 已验收版本的五档 HTTP 时间线、阶段边界与优化优先级 | 新诊断更新 |
| [POSITION_METADATA_2026-09-20.md](POSITION_METADATA_2026-09-20.md) | 主模型位置回读消除与 E2E 验收 | 本轮验证更新 |
| [INDEXER_CLEANUP_2026-09-20.md](INDEXER_CLEANUP_2026-09-20.md) | 索引键无用计算清理与等价性/性能验收 | 本轮验证更新 |
| [ACCURACY_AUDIT_2026-09-20.md](ACCURACY_AUDIT_2026-09-20.md) | QSA 数学错误定位、分步质量 E2E 与性能验收 | 本轮验证更新 |
| [BASELINE_2026-09-20.md](BASELINE_2026-09-20.md) | 五档普通 decode 初始 E2E 结果、证据与限制 | 新测量单独成文，不覆盖历史结果 |
| [REPRODUCIBILITY_2026-09-20.md](REPRODUCIBILITY_2026-09-20.md) | 稀疏注意力输出非确定性定位与 E2E 证据 | 后续验证更新 |
| [DISCONNECT_FIX_2026-09-20.md](DISCONNECT_FIX_2026-09-20.md) | SIGPIPE 修复、断连 E2E 与输出复现阻塞 | 新验证追加记录 |
| [EVALUATION.md](EVALUATION.md) | E2E 优先规则、五档矩阵、证据与接受条件 | 用户规则或评估口径变化时 |
| [验收监控收尾](EVAL_MONITOR_CLOSEOUT_2026-11-06.md) | 公共阶段入口、join后失败复核与只读分析门禁 | 仅工具交付，历史ENV_ABORT不追认通过 |
| [STATUS.md](STATUS.md) | 当前状态快照: 当前焦点、进行中、卡在哪、下一步 | 每次有意义的改动后 |
| [DONE.md](DONE.md) | 已完成 / 已解决归档 (从 STATUS 分离) | 条目完成时追加 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 整体架构设计: 模块划分、数据流、关键设计决策 | 架构变化时 |
| [PHASES.md](PHASES.md) | 分阶段计划: 每阶段范围、完成标准 | 阶段推进时 |
| [log/](log/README.md) | 开发日志 (按日期分文件, 时间倒序, 不可变) | 每次有意义的改动后 (追加到当天文件, 不改历史) |
| [MODEL.md](MODEL.md) | 目标模型架构笔记: qwen4_exp 各组件的理解 | 理解深入时 |
| [REFERENCE.md](REFERENCE.md) | 参考项目说明: 每个项目取什么、怎么用 | 参考策略变化时 |
| [REFERENCE_MTP.md](REFERENCE_MTP.md) | MTP / 投机解码参考调研 | MTP 相关时 |
| [MTP_BATCHING.md](MTP_BATCHING.md) | MTP 批处理设计与阶段 | MTP 批处理推进时 |
| [DATAFLOW_OPTIMIZATION.md](DATAFLOW_OPTIMIZATION.md) | 当前数据流预算、假设与决策边界 | 数据流优化推进时 |
| [MOE_DISTRIBUTION_2026-09-28.md](MOE_DISTRIBUTION_2026-09-28.md) | 历史轨迹专家ID分布、阶段/层/场景差异和稳定性 | 统计完成，与缓存命中分开 |
| [MOE_SHADOW_2026-09-28.md](MOE_SHADOW_2026-09-28.md) | 有界请求完成边界影子观察、完整长度验证与资源成本 | 功能通过，严格持平未通过 |
| [MOE_CACHE_REPLAY_2026-09-28.md](MOE_CACHE_REPLAY_2026-09-28.md) | 固定容量静态/LRU回放、预算与影子阶段决策 | 本轮离线交付 |
| [MOE_LAYER_TOPN_2026-09-28.md](MOE_LAYER_TOPN_2026-09-28.md) | 每层Top-N完整曲线与覆盖/整组目标的最小名单 | 同样本描述性，非运行时最优 |
| [MOE_HYBRID_2026-09-28.md](MOE_HYBRID_2026-09-28.md) | 固定热点与动态LRU混合容量离线比较 | 离线探索，不认定统一最优比例 |
| [MOE_EVALSCOPE_SCENARIOS_2026-09-28.md](MOE_EVALSCOPE_SCENARIOS_2026-09-28.md) | 24条多场景采样、32/64槽影子统计与128/256离线容量 | 采样完成，非生产代表性 |
| [MOE_ROUTING_TRACE.md](MOE_ROUTING_TRACE.md) | MoE受控采集边界、首轮证据与下一阶段离线缓存回放 | 设计或实现进展变化时 |
| [MOE_RESIDENCY_PLAN_2026-09-30.md](MOE_RESIDENCY_PLAN_2026-09-30.md) | 分层专家驻留与按需加载实现计划、冻结轮与用户决策记录 | 历史计划与冻结轮记录 |
| [MOE_RESIDENCY_ACCEPTANCE_2026-09-30.md](MOE_RESIDENCY_ACCEPTANCE_2026-09-30.md) | 分层驻留验收报告（第一轮矩阵实测已填） | 历史第一轮报告；非当前待跑清单 |
| [MOE_RESIDENCY_L2_PREDICTION_2026-10-01.md](MOE_RESIDENCY_L2_PREDICTION_2026-10-01.md) | L2 命中率离线预测与 C 容量扫描（第二轮预判/第三轮决策输入） | 已完成（离线分析） |
| [MOE_RESIDENCY_MEMORY_LEDGER_2026-10-01.md](MOE_RESIDENCY_MEMORY_LEDGER_2026-10-01.md) | 262144容量完整内存账（预算侧+实测侧） | 历史内存账与当时缺项 |

- [serve 编译/匹配隔离与资源合同](SERVE_GRAMMAR_ISOLATION_2026-11-02.md)

## 2026-10-17 阶段入口与历史快照

先读 [STATUS.md](STATUS.md) 与 [EVALUATION.md](EVALUATION.md)。
常规改动的测量、统计与工程决策分工见
[性能决策协议](PERFORMANCE_DECISION_PROTOCOL.md)。
当时主线工具与规则交付见[收敛记录](MAIN_CONVERGENCE_2026-10-17.md)，
默认MTP与PLE修复验收见[数值收口](MTP_NUMERICAL_CLOSURE_2026-10-16.md)。
[Offload 分支收尾](MAIN_WRAPUP_2026-10-07.md)是此前阶段历史。
运行时部署与旧基线保留[首版私有文本版本](RELEASE_TEXT_V1_2026-09-28.md)
及[基线交接](BASELINE_HANDOFF_2026-09-28.md)的历史记录；源码合并不等于
覆盖原开发目录的默认二进制。
[收敛清单](CONVERGENCE_2026-09-28.md)已完成；上表专题中的
“候选”“进行中”是当时记录，不能作为当前待办或发布结论。

性能优化第一项测试仍为evalscope HTTP E2E；Bug修复可先做直接
回归。不使用bench。先冻结范围、成组修改、统一验收，只有具体
失败才做定位/消融；未改动且身份一致的证据复用。

[历史状态快照](HISTORY_STATUS_2026-09-20.md) 与
[历史数据流分析](HISTORY_DATAFLOW_2026-09-20.md) 保存旧内容，不作为现行结论。
[历史 AGENTS 状态段](HISTORY_AGENT_ENTRY_2026-09-20.md) 也已归档，入口不重复维护状态。
日志原文保持不变，后续更正以新条目说明。

## 写作原则

- **记录事实与决策, 不写空话**。每条记录应能让未参与的 agent 据此
  继续工作。
- **决策要写理由**。"做了什么" + "为什么" + "排除了什么替代方案"。
- **代码是最高事实来源**。文档描述的是"设计意图", 实现细节以代码为准。
- **日志只追加**。开发日志按日期分文件于 [log/](log/README.md); 历史条目
  不修改, 发现错误时追加更正条目; 新条目追加到当天 `log/<日期>.md` 顶部
  并在 log 索引登记。
- **STATUS.md 是快照**。始终反映"现在"; 已完成条目移入 [DONE.md](DONE.md),
  历史时间线由 [log/](log/README.md) 承载。

## 历史专题续表

- [固定 k3 suffix 同步收尾合同](MTP_SUFFIX_SYNCHRONOUS_2026-10-26.md)

- [固定 k3 suffix 报告路径绑定修复](MTP_SUFFIX_REPORT_BINDING_2026-10-26.md)

- [Serve工业化持续目标与验收账](SERVE_INDUSTRIAL_PLAN_2026-11-03.md)
- [Serve B2推理协议与控制](SERVE_STAGE_B2_2026-11-03.md)

- [当前原生服务观测与保护留存](SERVE_NATIVE_OBSERVATION_2026-11-09.md)
- [原生密钥、客户端策略与配额连续性](SERVE_ACCESS_CONTROL_2026-11-09.md)

- 当前 Thor 的 24 小时长稳预检、运行命令和第一小时检查点随设备登记更新。 [当前设备的长稳入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)

- [rev196引用默认交付](evidence/serve-chat-annotations-delivery-20261117/README.md)：真实整根回退/再前进、预算保持和CI依赖修复。

- [Chat原生输入/输出审核](SERVE_CHAT_MODERATION_2026-11-17.md)：真实分类、流和存储发布门控、同一配额与Batch。

- [rev204审核默认交付](evidence/serve-chat-moderation-delivery-20261117/README.md)：真实分类/SSE/存储与整根回退，预算和原失败保持。

- [rev214媒体缓存与视觉分块交付](evidence/serve-media-state-cache-delivery-20261117/README.md)：完整位置/内容身份、数值修复与真实整根回退，原失败保留。

- [Stop与约束/缓存组合](SERVE_STOP_COMBINATIONS_2026-11-17.md)：可见输出终态校验、停止后状态恢复及有界验收。

- [rev224 Stop/约束/缓存交付](evidence/serve-stop-combinations-delivery-20261117/README.md)：可见终态和prompt-only恢复、真实业务及整根回退，原失败保留。

- [rev234原生网页交付](evidence/serve-web-search-delivery-20261117/README.md)：可选搜索策略、真实业务与故障隔离、预算保持及实际整根回退。

- [rev244仿射与视频细节交付](evidence/serve-video-affine-delivery-20261117/README.md)：原生像素变换、显式细节和实际保留包业务，可回退发布。

- [齐次与透视视频实施合同](SERVE_VIDEO_PROJECTIVE_2026-11-17.md)：原生精确变换、有限画布、冻结重放及针对性验收。

- [rev254有限透视视频交付](evidence/serve-video-projective-delivery-20261117/README.md)：原生精确像素变换、v5冻结重放及可回退发行。

- [SDK桥接与持久响应回执](SERVE_CLIENT_RECEIPTS_2026-11-17.md)：审核元数据、logprobs和被拦截终态的针对性修复。

- [发布意图可恢复保留管理](SERVE_PUBLICATION_INTENT_RETENTION_2026-11-17.md)：容量满后的受保护归档、恢复和发布续做。
- [正式服务包的原生保留管理](SERVE_NATIVE_MAINTENANCE_2026-11-17.md)：三类容量、受保护记录和维护CLI的实现/验证/交付。
- [rev266原生保留管理实际交付](evidence/serve-native-maintenance-delivery-20261117/README.md)：旧计划原样恢复、整根回退与再前进、预算保持。

- [rev260客户端回执可回退交付](evidence/serve-client-receipts-delivery-20261117/README.md)：审核信息/恢复终态及发布意图容量的实际修复。

- [rev276原生ASR交付](evidence/serve-asr-delivery-20261117/README.md)：真实转录、独立资源和可回退服务恢复。

- [rev286对齐/VAD交付](evidence/serve-audio-auxiliary-delivery-20261118/README.md)：实际时间戳、字幕、分段统计与可回退原生服务。

- [rev296说话人交付](evidence/serve-speaker-delivery-20261118/README.md)：真实分人/参考/JSON/SSE与可回退原生服务。

- [原生重叠语音实施](SERVE_NATIVE_OVERLAP_2026-11-18.md)：真实两路分离/转录及恢复，当前资产CPU已验、业务继续实现。

- [说话人PR46主线交付](evidence/serve-speaker-main-20261118/README.md)；[真实分离组件](evidence/serve-separator-compute-20261118/README.md)，实际接口与服务恢复继续实现。

- [rev306Chat音频交付](evidence/serve-chat-audio-delivery-20261118/README.md)：真实Chat音频/JSON/SSE/工具与可回退原生服务。

- [rev316语音输入输出交付](evidence/serve-tts-delivery-20261118/README.md)：真实Speech/Chat与重叠分离、可回退原生服务。

- [rev326注册音色可回退交付](evidence/serve-voice-delivery-20261119/README.md)：持久音色、原生恢复、配额保持及STOPPED回退。

- [Base-only已有音色消费CPU](evidence/serve-voice-consumer-cpu-20261119/README.md)：注册/消费依赖分离、真实保存状态与完整音频见证。

- [Base-only真实消费与可选封装](evidence/serve-voice-consumer-business-20261119/README.md)：完整音频、无注册后端、原客户授权与两档资格。

- [PR49会话恢复夹具修复](evidence/serve-conversation-recovery-fixture-20261119/README.md)：8项针对CPU，原预演失败保留。

- [ICL编码器合同与预算](evidence/serve-tts-icl-metadata-20261119/README.md)：14项CPU；实际编码、服务和交付继续。

- [注册音色实际合入主线](evidence/serve-voice-mainline-20261119/README.md)：PR49双CI通过、42a42846。
- [ICL编码器末层修复与量化边界](evidence/serve-tts-icl-encoder-20261119/README.md)：原全码一致FAIL保留，独立诊断和验收决定待续。

- [ICL全部码组提示与预算](evidence/serve-tts-icl-prompt-cpu-20261119/README.md)：17 CPU通过，神经合成、解码上下文及持久接线继续。

- [ICL参考解码上下文和精确裁剪](evidence/serve-tts-icl-decode-cpu-20261119/README.md)：10 CPU通过，实际合成待验。

- [Realtime持续输入与对话衔接计划](SERVE_REALTIME_STREAMING_2026-11-19.md)：有界前缀、真实流式ASR、delay/语义断句、对话与交付。

- [ICL/Realtime实际Guardian恢复](evidence/serve-icl-realtime-managed-recovery-20261119/README.md)：TLS中断结算、整包恢复、持久参考与显式新会话。

- [rev336参考ICL/Realtime可回退交付](evidence/serve-icl-realtime-delivery-20261119/README.md)：原生实时转录、持久参考、预算保持与整包回退。

- [语义VAD实际恢复](evidence/serve-semantic-vad-managed-recovery-20261119/README.md)：真实分类、计量、入口与整包恢复。
- [rev346语义VAD可回退交付](evidence/serve-semantic-vad-delivery-20261119/README.md)：保留配额、参考音色和恢复预算。

- [rev356原生Realtime文本/工具交付](evidence/serve-realtime-chat-delivery-20261120/README.md)：实际根回退、配额/恢复预算保持及原质量失败分开记录。

- [Realtime Prompt注册表CPU](evidence/serve-realtime-prompt-registry-cpu-20261120/README.md)：固定版本快照与类型定义；实际会话接线继续。

- [Realtime Prompt设置CPU](evidence/serve-realtime-prompt-settings-cpu-20261120/README.md)：覆盖与不可变选择事务；实际会话继续。

- [原生Realtime文本/工具主线合入](evidence/serve-realtime-chat-main-20261120/README.md)：PR #52双CI通过，rev356交付进main；后续master继续。

- [Realtime Prompt会话CPU](evidence/serve-realtime-prompt-session-cpu-20261120/README.md)：实际owner/对象worker/计划接线；文件与真实业务继续。

- [Realtime Prompt文件CPU](evidence/serve-realtime-prompt-files-cpu-20261120/README.md)：实际文件准备；模型步骤/配额交接与业务继续。

- [Realtime Prompt运行时CPU](evidence/serve-realtime-prompt-runtime-cpu-20261120/README.md)：请求、配额、完整计划及失败用量交接；真实业务继续。

- [Realtime Prompt业务驱动CPU](evidence/serve-realtime-prompt-driver-cpu-20261120/README.md)：候选已构建，真实文件/模板/SDK业务待验。

- [Realtime Prompt定义修正](evidence/serve-realtime-prompt-definition-fix-20261120/README.md)：原注册失败保留，真实模板原生CPU校验。

- [Prompt实际业务原失败与续验](evidence/serve-realtime-prompt-business-review-20261120/README.md)：原错误答案、输入复核和固定剩余范围。

- [Prompt剩余场景短验](evidence/serve-realtime-prompt-followup-20261120/README.md)：取消/隔离/配额通过，原质量FAIL保持。

- [Prompt资格与迁移CPU](evidence/serve-realtime-prompt-profile-cpu-20261120/README.md)：25项合同、显式升级和自动回退能力保持。

- [Prompt构建与证据复用边界](evidence/serve-realtime-prompt-build-review-20261120/README.md)：确切源身份和待执行的针对性资格范围。

- [Prompt证据来源CPU](evidence/serve-realtime-prompt-reuse-cpu-20261120/README.md)：原记录绑定、复用边界及原夹具失败保留。

- [Prompt受影响消费者主轻复核](evidence/serve-refusal-reviewed-profiles-20261120/README.md)：确切新输出、原后端来源与全部失败保留。
- [Prompt原生恢复](evidence/serve-prompt-native-recovery-20261120/README.md)：持久模板/工具、网关中断、冷控制器与整包回退。
- [rev366原生Realtime Prompt交付](evidence/serve-realtime-prompt-delivery-20261120/README.md)：19项STOPPED检查、可回退默认与实际客户预算保持。

- [Realtime原生音频输出与打断计划](SERVE_REALTIME_AUDIO_OUTPUT_2026-11-20.md)：连续编码、实际TTS、会话历史、双向输入与同能力恢复。

- [Realtime连续语音编码CPU](evidence/serve-realtime-speech-encoder-cpu-20261120/README.md)：PCM全值、G.711相位/尾长与失败终态；实际音频接线继续。

- [Realtime音频事件与历史CPU](evidence/serve-realtime-speech-output-cpu-20261120/README.md)：真实夹具字节、标准事件、截断与失败归属；会话/模型接线继续。

- [Realtime双向输入计划](SERVE_REALTIME_DUPLEX_2026-11-20.md)：同一conversation、实际ASR/VAD、手动与自动轮次及有界交付。
- [双向输入设置CPU](evidence/serve-realtime-duplex-settings-cpu-20261120/README.md)：独立控制、公开转写开关、空闲边界与原重复字段失败。
- [统一音频输入历史CPU](evidence/serve-realtime-duplex-history-cpu-20261120/README.md)：原生票据、失败隔离、隐私、删除与执行快照。

- [转写处理器配置事务CPU](evidence/serve-realtime-duplex-configure-cpu-20261120/README.md)：唯一会话确认、借用保护和既有转写路径。
- [PR #54实际合main](evidence/serve-pr54-merged-20261120/README.md)：精确head两份CI通过与主线祖先确认。

- [2026-11-20状态历史原件](HISTORY_STATUS_2026-11-20.md)：整理前逐字保留；当前事实以STATUS为准。

- [同一会话输入事件组合CPU](evidence/serve-realtime-duplex-composition-cpu-20261120/README.md)：GA事件、转写隐私、真实音频检索/删除、上下文冻结及原失败；实际入口继续。

- [实际Realtime会话输入与轮次CPU](evidence/serve-realtime-duplex-session-cpu-20261120/README.md)：待ASR回答、设置冻结、VAD与准入交接、借用故障隔离及严格引用入口修复。

- [原生Realtime输入后端构建与CPU](evidence/serve-realtime-duplex-backend-cpu-20261120/README.md)：共享ASR/VAD、私有来源和组合预算，实际q4t已构建；真实业务继续。

- [双向音频原生恢复](evidence/serve-realtime-duplex-managed-recovery-20261120/README.md)：入口/控制器/整包，错误回答独立保留。
- [双向音频rev386交付](evidence/serve-realtime-duplex-delivery-20261120/README.md)：STOPPED升级、回退、预算保持与可逆归档。
- [初始凭据重新签发与rev396交付](evidence/serve-realtime-duplex-credential-reissue-20261120/README.md)：公共证据更正、候选/回退凭据替换和来源复用。
- [Realtime原生追踪实现与验证](SERVE_REALTIME_TRACING_2026-11-20.md)：独立采集/存储、删除与故障隔离，rev426已可回退交付。
- [Realtime MCP实现计划](SERVE_REALTIME_MCP_2026-11-20.md)：会话定义、目录、审批执行及恢复交付。
- [PR #56已合入main](evidence/serve-pr56-merged-20261120/README.md)：两条检查通过，默认rev416保持。
- [Realtime MCP容量修复交付](evidence/serve-realtime-mcp-binding-delivery-20261120/README.md)：确切主轻资格、rev416整根回退与状态保持。
- [Realtime MCP实际目录CPU](evidence/serve-realtime-mcp-catalog-cpu-20261120/README.md)：原生网络导入、私有授权与公开SDK投影。

- [Live原生应用服务计划](SERVE_LIVE_2026-11-21.md)：合同、主WSS、委派、旁路/存储和媒体传输持续推进。
- [Live合同与正式构建CPU](evidence/serve-live-contract-cpu-20261121/README.md)：SDK独立正反例、来源重建和原失败，尚不宣称业务完成。

- [PR #57已合main](evidence/serve-pr57-merged-20261121/README.md)：追踪最终检查通过与22669a162祖先核实。
- [Live配置与16k PCM CPU](evidence/serve-live-configuration-pcm-cpu-20261121/README.md)：21项针对性边界，实际路由与模型绑定继续。
