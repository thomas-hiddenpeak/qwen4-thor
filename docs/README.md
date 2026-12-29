# Qwen4-Thor 文档索引

## 现行入口

| 读者 | 第一步 | 进一步核对 |
|---|---|---|
| 初次了解 | [项目用途与平台](../README.md) | [模型结构](MODEL.md) · [架构](ARCHITECTURE.md) · [外部参考](REFERENCE.md) |
| 应用使用者 | [离线核对客户端](../README.md#离线核对客户端) | [客户端选择](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端) · [API 示例](SERVE_API_GUIDE.md) · [音频与实时会话](SERVE_AUDIO.md) |
| 部署与运维 | [实际登记](STATUS.md#当前实际默认) · [主备与入口](SERVE_ACCESS.md) | [运维手册](SERVE_OPERATIONS.md) · [任务迁移](../tools/project_tasks/README.md#双包切换前检查) · [发行工具](../tools/release/README.md) |
| 开发者 | [独立研发工作区](DEVELOPMENT_WORKSPACE.md) · [构建](../README.md#构建) · [启动和参数](SERVE_USAGE.md) | [工程约定](../AGENTS.md) · [评估](EVALUATION.md) · [应用服务矩阵](APPLICATION_SERVICE.md#api-兼容矩阵) |
| 接续 Agent | [开始前必读](../AGENTS.md) · [当前状态](STATUS.md) | [有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列) · [任务表](serve-master-goals-v2.json) · [接续核对](GOVERNANCE_ROLLOUT_2026-12-16.md#在长任务中保留接续点) |
| 研究者 | [评测与取舍](PERFORMANCE_DECISION_PROTOCOL.md) · [SSD 卸载合同](SSD_OFFLOAD_CONTRACT.md) | [阶段计划](PHASES.md) · [专题与实验记录](HISTORY_INDEX_2026-12-17.md) |
| 项目负责人 | [贡献与评审](../CONTRIBUTING.md) · [工程治理](ENGINEERING_GOVERNANCE.md) · [总计划](SERVE_MASTER_PLAN_2026-11-08.md#实施任务及验收出口) | [剩余缺口](STATUS.md#全部任务进展与剩余缺口) · [治理复核](GOVERNANCE_ROLLOUT_2026-12-16.md) |

### 按使用场景查找

- **适配 Qwen4-35B-A3B**　查[原生 NVFP4 文本路径、内存预算与分级验收](QWEN4_35B_NVFP4.md)。

- **下载独立发行版**　查 [v0.1.0 二进制、源码与校验](releases/v0.1.0.md)。设备登记包另见[实际默认](STATUS.md#当前实际默认)。
- **确认能力范围**　对照[发行 OpenAPI](serve-openapi-bundle-v1.json)、[实测方法](SDK_METHOD_COMPATIBILITY.md)与[流式组合](SDK_STREAM_COMPATIBILITY.md)。接口声明只能证明已声明的行为。
- **配置推理**　查[草稿 head](SERVE_USAGE.md#独立草稿-head-与启动校验)、[会话缓存](SERVE_USAGE.md#完整会话缓存)、[Chat 断点](SERVE_API_GUIDE.md#chat-提示缓存)及[多槽接入](AGENT_CACHE_INTEGRATION.md)。
- **核实交付**　区分源码、独立客户端、已登记的主备包和运行现场。查[交付队列](DELIVERY_QUEUE_2026-12-12.md)与[长稳入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。

## 历史专题与验收证据

[历史索引](HISTORY_INDEX_2026-12-17.md) · [状态快照](HISTORY_STATUS_2026-12-20.md) · [交付队列快照](HISTORY_DELIVERY_QUEUE_2026-12-20.md) · [按日期查日志](log/README.md) · [已完成事项](DONE.md)

[文档审计](DOCUMENTATION_AUDIT_2026-12-16.md) · [查找旧链接](evidence/documentation-audit-20261216/README.md) · [文档维护规则](DOCUMENTATION.md)
