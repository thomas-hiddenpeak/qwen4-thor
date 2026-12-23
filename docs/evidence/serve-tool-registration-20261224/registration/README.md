# rev796 停止态登记和业务交接

[#1465](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1465) 从 [rev794](../../serve-combined-delivery-20261217/issued.json) 升级。登记后在原部署将 [STOPPED 回执](publication.json)与[签封清单](packages.json)、[版本选择、容量策略、旧包及实际默认程序](installed-selection.json)核对。复核当时未运行服务。13 份客户和恢复记录保持原内容，运行目录未增加。旧数据、旧包和原资格保留。

## 版本标签与发行范围

`q4t-serve-rev796` 是本机内部交接用的 Git 标签，锚定含本次回执的主线合入点。实际编译和签封来源分列如下。主、备原生引擎分别为 `fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74` 和 `434920f5b8c9fdde82fdd6c692267a634a6afc29ba8458a88eeb6ca584fa7cd8`，共享同版管理器和客户端。

[原生构建计划](../../serve-tool-delivery-20261223/native-plan.json)的导出基线为 `a418e88a3`。从 rev794 两条父链独立导出，回退角色保留专有的三项 Evals 输入。[实际构建来源](../../serve-tool-delivery-20261223/programs.json)中的主包 `c9077343d07fe46a7b0defa6d4e09c9adda58c48` 和回退包 `5572ebfa5399cc6ae753967d34418de07154098c` 是各自独立源码库的提交，不能在本仓库直接检出。两包使用同一原生入口 `597e5c80b88819936390d10dcc9b3f87f687751f03311e2d6cf591931b52b439`。共享管理器与客户端的提交见[阶段比对](phase-source-comparison.json)。Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 与 Node SDK 6.34.0、7.47.0 的读取器摘要见[回放矩阵](project-stream-sdks.json)。

本次向仓库交付源码和可复核记录，设备部署为内部签封交付。未发布公开 GitHub Release、设备镜像、客户配置或模型权重。仅检出源码不能重建本机私有数据与运行环境。

## 使用与回退

| 角色 | 清单摘要前缀 | 工具协议前缀 | 资格记录 |
|---|---|---|---|
| 默认主包 | `a067ba62d031` | `6d3997e3` | v231 |
| 同批回退 | `2dc70533945e` | `8b9766fe` | v230 |

通过 [服务入口](../../../SERVE_ACCESS.md)选择并核对实际部署。主备清单和默认引擎摘要见[发行回执](../issued.json)，两份完整的工具协议与回退引擎摘要见[签封清单](packages.json)。主备均有文件创建查回、已存 Chat 条件操作、多代理、压缩历史和工具结果修正。发生断线时按[操作和客户端版本](../../../SDK_METHOD_COMPATIBILITY.md#按操作选择恢复方式)核实，禁止自动补写。保留原请求、项目、选择器、键和已核验位置。

仅在本批等能力包之间回退。只读项目任务须[逐条显式迁移](../../../../tools/project_tasks/README.md)。从旧主、旧备分别到两个新角色，以及新角色互转，共[六个方向](installed-task-transitions.json)。没有新增向 rev794 逆向迁移的许可。旧环境继续按原始格式隔离运行，不能把未知结果的工具调用再执行一次。

[两套随包客户端](client-channels.json)各 18 个文件，含独立包 `0d81da1c825a` 的七个代码及类型文件。工具续答包和项目标题包分别另需 3 份与 5 份文件，应取完整独立包。后续 [#1485](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1485) 处理原始用户标识及风格错配。依赖该核对的应用在使用回包前自行检查。

## 验收依据

| 组别 | 可核对的范围 |
|---|---|
| 生产源码和阶段检查 | [原生导出基线](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1480) `a418e88a3`、[管理程序](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1481) `919c59fe1`、客户端 `24ea9c873`。[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51365498900) 在 `f6718ba14` 通过 65 项 CTest，主机合同组 4,617 项通过，0 失败、0 跳过。[188 条源码路径](phase-source-comparison.json)及[两包各 208 份交付文件](distribution-plan.json)均核对。每个角色相对各自父包有 24 条变化。合入记录及末次独立评审的同账号 COMMENT 见[五个 PR](reviews.json)，不计 GitHub 批准。 |
| 资格与真实用户请求 | [四种容量与角色](../../serve-tool-delivery-20261223/README.md)共 52 条 TLS 请求、14 次生成。[项目接续](../../serve-tool-summary-continuity-20261223/README.md)共 5 次启动、12 条 TLS Chat、6 次资料读取，无重复读取。54 项迁移合同通过。两包[双向压缩与会话](../../serve-signed-summary-20261223/README.md)核对 248 次 HTTPS，保留真实拒答。 |
| 应用与恢复 | [签封实测](../../serve-signed-service-20261224/README.md)含多代理、上传与取消查回、重开旧数据、工具、压力、媒体和 72 次 beta SDK 调用。托管回退包与主包在隔离目录各启动一次，8 次 HTTP、4 次生成，均查到 `docs/MODEL.md` 实际记录。账户隔离、进程退出和 20 份保护文件已核对。录制的[项目工具流](managed.http.tar.gz)另用[六版 SDK 离线回放](project-stream-sdks.json)，20 次派发、20 次完整读取、20 次恢复、100 次错误拒绝。 |
| 来源、部署条件与分流 | [来源区间](coverage.json)截至主线 `61d2b5269`，较 `9d895dd79` 新增 454 份回执。95 份 L2 中有 34 份在部署组之外，含上次发行 3 份、完整源码示例 22 份、被替代候选 6 份与本轮补证 3 份。356 份输入中 8 份无同级引用，含 7 份 L1 工具及文档、监督器诊断测试。后者只改了孤儿进程检查，随包测试主体不变，既有 25 项通过记录和[诊断用例](../../serve-orphan-boundaries-20261222/README.md)分别保留。未将文件引用当作整组业务通过。 |
| 设备交接 | [原清单](queue-before.json)与[主备实际身份和证据](condition-match.json)核对 37 项条件、65 份不同来源回执、36 个来源 Issue。[文件交接](file-handoff.json)用资格记录的摘要复核。旧代次、版本和意图各[移存一条](retired.json)，删除文件数为零。实际登记[事务回执](stopped-transaction.json)绑定 631 个输入、[独占租约](lease.json)和[采样](registration-samples.jsonl.gz)，2831 次查询均未看到计算进程。短于采样间隔的干扰无法排除。 |
| 资源和启动条件 | [资源检查](installed-resource.json)针对两份登记包，只准备不执行的配置，验证空资源域已清除，未改变业务配置。序列化准备和[五项向量合同](vector-host.log)不能证明整服务的物理上限。长稳[原操作入口](operator-readback.json)只执行 `check`。当次观察可用 13,010,288,640 字节，门槛 12 GiB。实际运行前再[核对磁盘和登记](../../../DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。 |

[登记后的首次本地复核](installed-task-transitions-sparse.json)在稀疏检出中找不到已提交的 `records.tar.gz`。六个方向全部返回 `missing_archive`。从同一主线提交恢复缺失的文件并与完整工作区比对后，只重新执行本机任务核对，结果与签封时的预检一致。没有重复登记或重跑实机任务。

## 耗时与未决事项

[登记租约](../issued.json) 48.0 分钟。[相邻回执](registration-intervals.json)显示发布计划写出到发布命令返回 24.4 分钟，随后准备、登记和核对 8.3 分钟，含校验与等待。阶段 CI 作业 38.8 分钟。从最终四组容量验收开始到登记释放租约，实际经过 175.1 分钟。各组有重叠，不能相加计时。本阶段至实际登记与交接为止，余项留待后续安排。

[前序开销、失败与修订](../../../HISTORY_DELIVERY_QUEUE_2026-12-24.md#当前有限队列)保留。首轮内存不足导致拒绝启动，浏览器默认采样未完成回答，后续独立成功不覆盖原失败。监督器首次超时 [#1314](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) 与整服务物理内存上限 [#865](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/865) 仍开放。231 个方法中 219 个声明了目标成功码，其中两个 Evals 查回还可返回 200。其余 12 项等待媒体后端或内容来源服务。R07 未实跑，未重启宿主，未改动宿主过滤。用户安排 24 小时长稳，当前 0 小时。保留真实供应商和语音试听待验项。

## 离线核对

在含本次回执的仓库根目录执行。检查已提交的原始记录和跨组引用，不连接服务或启动模型。

```sh
python3 -IB docs/evidence/serve-tool-registration-20261224/registration/verify.py
```

[设备证据](change-validation.json)按检查器支持的 L2 格式记录，关联 PR 按 L3 标明完整发行。离线核对不替代实际设备的停止态检查或现场测试。
