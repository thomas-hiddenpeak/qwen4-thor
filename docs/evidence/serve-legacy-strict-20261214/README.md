# 旧版函数的严格参数与真实回填

旧版 Chat 可在 `functions[i]` 指定 `strict`。设为 `true` 时，生成约束和最终参数检查与现代函数共用实现。省略、空值或 `false` 不启用严格校验，单调用约束仍有效。错误返回原始字段路径。JSON 和 SSE 均使用单个 `function_call`，没有调用 ID，回复应使用 `role=function` 并带回同一名称。

这是 q4t 对旧式对象的扩展。冻结版官方 schema 允许额外字段，没有明确规定这个字段的语义。本次没有调用外部服务。两份 rev782 的已发声明和源码均没有这个入口，需要在该版本使用 `tools[].function.strict`。要求旧式严格声明的预构建部署随下次综合发行升级。

## 观测结果

| 检查 | 结果 |
|---|---|
| [原生测试](final-tests.log)与[补充终态检查](extra-tests.log) | 14 项通过。越界枚举、第二个调用、被截断的函数和未完成的 JSON 均不得成功 |
| [上轮被拒的 50 组声明](../serve-chat-tool-presence-20261214/first-legacy.json.gz) | 44 组放行。另 6 组继续按实际错误字段拒绝，包括并行开关、空消息、空模型及回填名称错误 |
| [本地声明与规划](observed.json.gz)及[新增反例](negative.json) | 共 42 项旧合同用例。另有上表 50 组。Chat、视觉和 OpenAPI 声明对同一组请求逐条对照。开放对象可通过形状检查，严格语义检查在 `parameters.additionalProperties` 拒绝 |
| [Thor 原生 TLS](device.json)与[原始回包及监控](http.json.gz) | 同一进程 5 个业务请求。严格单调用 JSON 和 SSE 均得到预期参数。流式终态及 EOF 后读取 [MODEL.md](../../MODEL.md) 总览，旧式回填后回答 2560 |
| 保留旧式消息，下一轮显式改用现代工具 | 一次返回两个独立调用，客户端按 ID 回填两份文档的前 8 行。模型准确列出 MODEL.md 和 ARCHITECTURE.md |
| 客户端回放 | Python 与 Node SDK [6.34.0](sdk-6.json)、[7.47.0](sdk-7.json) 均复核五份成功回包。Node 使用内存传输，无额外模型请求 |

`functions` 配合显式 `parallel_tool_calls=true` 仍返回字段冲突。迁移回合显式使用 `tools` 和 `tool_choice`，没有更改旧回包的含义，也没有丢弃第二条调用。旧接口与冻结声明的这一差异继续跟踪。

## 证据边界

- [上次编译](../serve-chat-tool-presence-20261214/source.json)的 1,152 项原生输入仅旧函数适配文件有变，重编它和七个读取协议摘要的文件，其余对象核对身份后复用。初次配置遗漏[模板测试目录](missing-template.log)，补上原目录后[构建通过](build.log)。[候选与已登记程序](native-build.json)不同，设备登记、持久任务迁移许可和长稳入口保持原样。
- 旧合同表将停止词、JSON 输出和参数字符串为数组文本的历史判为非法。[旧程序对照](prior.json.gz)与当前程序规划完全一致。停止词和 JSON 组合要求完整可见输出。历史仅引用原文本供纠错。实际数组、非法格式、非字符串停止词仍拒绝。没有放宽工具执行条件。
- [第一次中断](first-failure.log)在读文档时错误地解包了总览和视觉两个同名字段。[第二次中断](second-failure.log)因脚本局部变量遮蔽，重复了前五个请求。两次租约均为 COMMAND_FAILED，保留原始 [第一组](first-http.json.gz)和[第二组](second-http.json.gz)供诊断。三条 HTTP 400 的路径只作离线复核。未将任何一次中断记成通过。
- 修正后按章节唯一定位，缺少或重复字段均报错。[离线驱动检查](driver-check.py)先限定五个新请求。成功轮加入显式串行和停止词。三轮合计启动 3 次、15 个业务 HTTP 请求，租约合计约 125 秒。其中[通过的租约](lease.json)为 48.8 秒。每轮均核对进程退出、端口、13 份受保护文件和监控回收。采样无法排除采样间隔内的短暂竞争。本次是定向 L2，不含性能、全量质量或发行资格。

在该提交根目录执行 `python3 -IB docs/evidence/serve-legacy-strict-20261214/verify.py` 可离线复核。对照脚本使用[上轮规划探针](../serve-chat-tool-presence-20261214/plan.cpp)和生产库，[版本及输入摘要](planner.json)已固定。实际来源与测试绑定见[验收清单](change-validation.json)。
