> **项目资料查询与回归选择里程碑** · 以下为 2026-12-20 主线 `c1ad5a6e561da70824148e92884f2fc6549e8c95` 的状态原文。
> 本页用于查找当时的证据、客户端搭配和回退限制。继续开发请读[当前状态](STATUS.md)和[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)。

# 当前状态（2026-12-20）

## 当前实际默认

rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包均支持写入结果查回、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。下一次综合发行未排期。

本机已登记 **默认 rev794**。登记时服务意图为 `STOPPED`，模型启动 0 次，13 份客户与恢复状态通过复核。[rev794 发行回执](evidence/serve-combined-delivery-20261217/issued.json)

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `6ae09ff54976425320b7d548e0f9e789d5fa75fd1d7a6a247a00fdb6c4b81c44` |
| 回退服务包清单 | `126c029f02a181abd8d443ad0fffb69697caa62cb2ee9d817d8fbe8cf572577f` |
| 默认引擎 | `55c2a6a996bfcf4d0cab171b529e46a6cc88d0a566023452c189b997a9d9ddba` |

发行包对 231 个方法中的 219 个声明了参考成功码，其中 217 个完全一致。另两项 Evals 在按原键查回时还会返回 200。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。真实 24 小时运行由用户安排。

## 全部任务进展与剩余缺口

详细内容与原始证据以[任务表](serve-master-goals-v2.json)为准。

| 范围 | 当前状态 |
|---|---|
| G00 | 用户范围决定已落实；完整推理/应用服务必做，平台管理API不纳入 |
| A02—A06 | 消息模板语义、采样、工具控制、结构化输出及 Completions/Models 已交付 |
| A08 | Chat/Responses 持久对象和会话已交付，Agent 等应用资源仍在推进 |
| A01/A07/A09—A12 | 已有大量实际业务交付；剩余字段/媒体/内建后端、Live及完整客户端组合继续 |
| N01—N07 | 原生接入、TLS/CORS/Key/配额、HTTP、运维和发行已交付；nginx/systemd为可选集成 |
| R01 | 诊断日志读端退出、停读、写入失败与描述符耗尽已隔离；rev592 完成同一模型 Chat、主轻容量及托管恢复短验。 |
| R02—R06/R10 | 既有降级、自监护与恢复流程已交付，新增能力的恢复组合继续。 |
| R07—R09 | 冷准入、物理DRAM边界及压力/宿主组合仍需完成；未获维护交接不干预其他服务 |
| Q01 | 项目资料查询真实闭环已交付，新增后端/客户端/故障组合继续 |
| Q02/Q03 | 已登记的发行和回退包见上表。Q03 记录对应的长稳计划和运行状态。 |

辅助依赖失能不能连带停止健康核心业务；监控恢复不自动重启模型，
真正设备故障仍保留保护。真实云账户验证依赖部署方配置，不能把
本地合同测试写成真实账户验收。长稳工具/交接仍属本任务，实际长跑
由用户开展。

## 接续与本轮选择

先核对[当前有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)、[登记和限制](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制)与在途操作。
[交接命令](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)按提交读取。设备现状、未提交修改和客户实际使用的包另查。

* [#1013 查询回归](ENGINEERING_GOVERNANCE.md#项目资料查询的回归选择) 共享实现改动会追加 Node 两轮查询。两种阶段命令已在本机核对，完整工作流等综合发行。
* [#1011 Chat 发行查询](evidence/serve-chat-release-schema-20261220/README.md) 可选 `structured=True`，两次退出后查回同一 JSON 与 794。后续身份和数值修订已离线复核。保留同版源码和格式。
* [#1009 独立包 8758cc57df03](evidence/serve-response-tools-echo-20261220/README.md) 读取 Responses 时核对函数和自定义工具的公开声明。回退至 `547eb39869f8` 时另查工具目录，项目示例同步回退。
* [#1007 跨客户端项目查询](evidence/serve-project-async-20261220/README.md) 异步 Python 和 Node 可交接。普通与 beta 均找回 794。用静态密钥，不在默认头覆盖身份。Node 需同版 Python 工具。
* [#1005 结构化项目查询](evidence/serve-project-typed-20261220/README.md) 同步 Python 可选 `structured=True`。rev794 私有实例换入口后找回 794，只读一次。取完整源码，保留任务原格式和目录。
* [#1003 独立包 547eb39869f8](evidence/serve-response-action-refusal-20261220/README.md) 交付工具前核对主助手的拒答和明确终答。回退至 `49cd3d552bcc` 后应用自行检查。查询示例另用完整源码。
* [#1001 独立包 49cd3d552bcc](evidence/serve-response-resume-input-20261220/README.md) 续读 Responses 前核对原输入和生成选项。在途任务固定签发端的读取器版本。回退到 `5bad7f73ba83` 后由应用核对。
* [#999 独立包 5bad7f73ba83](evidence/serve-chat-stored-presence-20261220/README.md) 查回 Chat 工具前拒绝原始消息丢失必填正文。回退至 `2f7e96524458` 时应用先行核对。整轮读取仍依赖新版服务。
* [#997 长稳证据盘](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口) 可单独检查实时空间。rev794 登记正常，12 月 20 日下午现场余量不足。安排用户长稳前补足并重查。
* [#995 Chat 拒答检查](evidence/serve-chat-lookup-refusal-20261220/README.md) 发行号与拒答同时返回时，项目查询保留未决。升级前保存的凭据需用原回答核对拒答。
* [#993 Chat 查询回答](evidence/serve-chat-answer-proof-20261220/README.md)用完整源码配合 rev794。客户端中断两次后查回 794，资料只读一次。
* [#991 独立包 2f7e96524458](evidence/serve-implicit-targets-20261220/README.md) 核对同页先后多项函数结果的目标、父程序和重复键。回退 `cc4162a9b158` 时应用自行核对。
* [#989 跨轮检查](evidence/serve-call-history-20261220/README.md) 绑定查询前的历史及审批原件，拒绝可见历史中的重复调用键或本地命令别名。
* [#986、#987 终态检查](evidence/serve-structured-dispatch-20261220/README.md) 同步待办不能与结构化最终答复同时交出，首帧归属和压缩阶段均须匹配。
* [#982、#984 工具压缩](evidence/serve-compact-replay-20261220/README.md) 阻止 Node 把旧存档的内部状态发到下一轮，计数和生成使用的提示一致。
* [#981、#975 网页与命令](evidence/serve-node-compact-history-20261220/README.md)支持图片查回及旧式命令。回退至 `4dd3b90b4dec` 时另查网页记录。
* [#979 Python 压缩窗口](evidence/serve-python-compact-wire-20261220/README.md)在续接前核验原始响应，使用同一提交的四个文件。四版 SDK 已按新会话图重验。
* [#976 自定义工具压缩](evidence/serve-compact-retained-20261220/README.md)标准及 beta 续答均读出 794，失败、取消和截断后的异步调用状态已核对。服务和 Python 读取器需同取新源码。两次摘要生成失败已保留。
* [#971 Evals 独立包 98b73b2c1d2d](evidence/serve-eval-wire-20261220/README.md)查回遇到 401 只发一次，分页即使缺少最终 URL 仍检查原游标。
* [#968 独立包](evidence/serve-sse-wire-20261220/README.md)逐事件核验 Responses 恢复流，拒绝隐藏的重复序号，损坏事件不推进游标。
* [#967 写入助手](evidence/serve-batch-wire-20261220/README.md)独立校验 Batch 查回、取消和向量活动的原始回包。
* [#964 独立包](evidence/serve-response-wire-20261220/README.md)校验 Responses 的编码、响应头和 JSON 原文，已复核 [#961 的写后读取](evidence/serve-read-after-loss-20261220/README.md)。
* [随包核对](DELIVERY_QUEUE_2026-12-12.md#随包差异的核对)包含 19 条待发行记录，仍须按部署场景验包。
* rev794 的写请求同时关闭自动重试和 HTTP 跳转，见[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)。
* [独立客户端](DELIVERY_QUEUE_2026-12-12.md#已核验的源码与独立客户端)与设备内置文件有版本差异。两轮项目查询的 [beta 示例](evidence/serve-project-beta-20261220/README.md)需要同版源码。最新[语音历史引用](evidence/serve-audio-refusal-citations-20261220/README.md)修复尚未随设备包交付。
* [#865 整服务物理内存硬上限](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/865)等待可强制覆盖导入、服务器和驱动的机制。R07 与 35B-A3B 暂缓。用户负责[长稳实跑](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)，运行前须重新检查空间。
* [部署和外部资源条件](DELIVERY_QUEUE_2026-12-12.md#外部条件和保留事项)按场景单独处理。下一次综合发行未排期。

## 查找交付差异与历史

[上一轮接续记录](HISTORY_STATUS_2026-12-20.md) · [交付和验收快照](HISTORY_DELIVERY_QUEUE_2026-12-20.md) · [更早状态](HISTORY_STATUS_2026-12-19.md) · [日志](log/README.md)
