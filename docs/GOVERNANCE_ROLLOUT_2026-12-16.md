# 工程治理首版实施与复核

[治理规则](ENGINEERING_GOVERNANCE.md) · [项目状态](STATUS.md) · [当日日志](log/2026-12-16.md)

## 本轮目标

让 Agent 能从一个确定的提交恢复工作、判断优先级、找到登记和待交付差异。
让使用者、开发者和负责人各自能定位可用范围与依据。用现有的 Serve 记录做首轮验证。
项目规则持续适用于每次相关变更和发行，首版交付有明确终点。

## 实施清单

| 阶段 | 责任与依赖 | 完成条件 |
|---|---|---|
| 1 · 原则与决策 | 项目维护者和执行 Agent，依据用户已确认的决定 | 入口可达，能用实际案例区分自主决策、授权、主观体验和重大路线取舍 |
| 2 · 目标与接续 | 执行 Agent，复用任务表、Git 和原任务记录 | 只读核对目标、当前基线、未交付项和等待条件。模拟暂停、切换提交和副作用结果不明，防止盲目重放 |
| 3 · 验收与交付 | 验证及发行执行者，复用现有分级检查 | 用真实回执重现历史版本误读，核对登记与主备身份，冲突时阻止错误结论。保持验收级别和独占边界 |
| 4 · 文档与资产 | 改动作者，依据实际渠道和证据 | 人类和 Agent 入口可查，当前摘要可从来源复核，历史记录保持原身份，开发构建和发行隔离 |
| 5 · 自动回归与复核 | 执行 Agent，依赖第 2 至 4 阶段 | 相关变化触发有界回归。记录试行结果、失效处置、下一触发点和撤回办法，按授权提交工作分支 |

## 决策试行

| 场景 | 本轮处理 | 何时重开 |
|---|---|---|
| [G00 范围](evidence/serve-scope-decision-20261120/README.md) | 沿用 11 月 20 日对推理与应用服务的承诺，平台管理不纳入 | 用户变更范围 |
| 分级验收 | 沿用 12 月 12 日决定。按风险选择，独立验收和源码工作可并行 | 发现遗漏合同或实际误判时由 Agent 修正 |
| R07 及独立模型适配 | 以[有限队列](DELIVERY_QUEUE_2026-12-12.md)中的暂缓决定为准，版本升级不重问 | 用户解除对应暂缓，仍需满足真实维护条件 |
| R08 整服务上限 | 先以[现有反例](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)筛选候选。工具内的局部限制不能证明整服务达标 | 新机制能处理未覆盖的分配路径，再做针对性验证 |
| 可选工程改进 | 仓库已有发行回执，字段能直接裁决版本读取错误，自主修复和补回归 | 下次交接或来源格式变化时复核 |
| 假设两条架构路线均需数周 | 均满足目标、现有指标无法选优且设计方向互斥时提交推荐供用户选择 | 若最小实验已能分出优先级则由 Agent 决定 |

## 在长任务中保留接续点

长等待、交接或可能已生效的外部动作需要对账时使用。简短修改复用已有记录。
从实际引擎根目录执行。先[准备并核对配套工作区](DEVELOPMENT_WORKSPACE.md#核对身份与交接)。
记录器按自身路径上两级定位仓库。用独立的临时目录运行已核对的单文件记录器，
以便检查真实分支、未提交修改和原检查点。以下示例只保存接续说明。

```sh
checkpoint_dir=$(mktemp -d .q4t-work/checkpoint-tool.XXXXXXXX) &&
  cp .q4t-work/qa/tools/ci/work_checkpoint.py "$checkpoint_dir/" &&
  git -C .q4t-work/qa show HEAD:tools/ci/work_checkpoint.py | cmp - "$checkpoint_dir/work_checkpoint.py" &&
  python3 -IB "$checkpoint_dir/work_checkpoint.py" save client-review-01 \
  --base origin/main --verified '客户端字段回归已通过，见本次验证日志' \
  --pending '核对上一轮推送在远端是否已生效' --next '准备独立回放'
python3 -IB "$checkpoint_dir/work_checkpoint.py" review client-review-01
```

记录写入本工作区忽略目录 `.q4t-work/checkpoints/`，同名不能覆盖。每次确认后用新名称。
选填的 `--base` 使用本地已有引用，工具不联网。真正核对推送结果时必须另查远端实际 tip。
`--pending` 可重复填写。只有已收到明确的暂停决定才记录 `--paused`。

| review 返回 | 含义和下一步 |
|---|---|
| 0 · unchanged | 已记录的 Git 事实一致。先查最新用户决定、外部回执和进程，继续有授权的下一步 |
| 1 · review | 分支、提交、基线、工作区有变化，存在未提交内容或有在途动作。核对前后状态，先推进无关工作 |
| 2 · 输入或读取失败 | 从任务、提交和原始回执重建上下文，保留旧记录 |
| 3 · paused | 保持对应任务暂停，除非用户已经解除 |

记录只作接续提示，不运行其中的文字。不会保存文件副本、检查忽略目录里的业务实物或自动唤醒执行器。
不要写入凭据或对话正文。跨设备接续须将可公开的结论和证据路径写入已有任务或日志。

## 核对交付状态

在已核对的[独立工作区](DEVELOPMENT_WORKSPACE.md)根执行。命令读取指定提交，忽略未提交内容。日常读取不需要连接 GitHub、模型或设备。

```sh
python3 -IB tools/ci/serve_handoff.py --ref HEAD^ --check
python3 -IB tools/ci/serve_handoff.py --ref HEAD^ --json
python3 -IB tools/ci/serve_handoff.py --json
python3 -IB tools/ci/serve_handoff.py --ref origin/main --as-of "$(date -Iseconds)"
```

* 第一条和第二条固定实际引擎提交 `HEAD^`，省略 `--ref` 时检查组合后的临时 HEAD。从任务表定位发行回执，核对 Q02、主备清单、引擎、条件性部署记录和长稳归属。
  分开列出仍有剩余工作的总项、可独立工作、待随包验证和外部依赖。存在源码回执不等于已经交付。
* 分离后的实际引擎提交中 `standalone_client` 为 `null`，另外两包的 `matches_tree` 为 `false`。
  第三条从配套工作区临时 HEAD 复核三套旧客户端来源。核对结果须分别记录真实引擎和工具仓的完整提交。
  临时提交只用于本地复核，不能充当公开或登记版本。
* Chat 和 Responses 独立包在终端和 PR 摘要中分别显示当前、回退摘要的前 12 位。终端另列说明路径。
  JSON 的 `standalone_client.current` 与 `previous` 各含 `sha256` 和 `guide`。
  两版分别检查清单、说明和回执，当前版本还比对该提交的八份源码和指向前版的记录。
  早于独立验包工具的提交返回 `standalone_client: null`。
  即使加 `--installed`，`archives_checked` 也为 `false`。收到文件还需按[同版提交验包](SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)。
* [工具续答包](SDK_METHOD_COMPATIBILITY.md#工具续答独立包)另列 `tool_followup_client`。旧提交无记录时为 null。
  `matches_tree` 比对所选提交十个文件的内容和执行位。`source_commit` 指向固定的源码版本，构建时按需使用。
  `archives_checked` 仍为 false，核实收到的归档须显式使用 `--tool-followup --check`。
* [项目标题与引用包](SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题)另列 `project_title_client`。
  同样检查所选提交与来源版本，覆盖十六个文件。旧提交无记录时为 null。
  收到的归档用 `--project-title --check` 单独核验。已有两种包的选择方式不变。
* 终端与 GitHub 检查摘要分别列出部署条件的包状态和来源映射。JSON 的 `deployment_counts.by_status`
  按包状态计数，`other` 汇总旧版未知状态。已在登记双包观察到的行为可能是限制。
  `deployment_counts.source_mapping` 中的 `conditions` 和 `other_conditions` 加起来等于
  `deployment_counts.total`。`issues` 逐个统计待随包验证的来源 Issue，`receipts` 只对映射中的回执路径去重。
  未记录映射的旧版为 `null`。按 `deployment_conditions` 逐项核对部署和回退，保留没有来源映射的条件。
* [版本 2](evidence/serve-agent-deployment-20261223/README.md) 核对 L2 工作项的正整数 `issue` 和布尔值 `installed`。
  对尚未随包安装的工作，原生与随包改动用下述待发行状态。独立交付的应用示例和读取器保留
  `accepted_` 开头的验收状态，分别填写 `delivery_channel` 为 `source_example` 或 `standalone_readers`。
  同一工作项不能同时使用独立渠道和待发行状态。L1 客户端仍按实际包登记。
* 新增 `source_verified_pending_integrated_release` 记录时，在适用的部署条件的 `source_cases` 中
  用 Issue 编号指向同一份 `evidence/` 下的 L2 回执。每项只归一组，共用回执的 Issue 逐项列出。
  交接、来源清单和[默认双包核对](DELIVERY_QUEUE_2026-12-12.md#随包差异的核对)一起检查映射及回执正文的级别。
  启用新版文件交接时，[业务记录](DELIVERY_QUEUE_2026-12-12.md#绑定文件交接业务记录)须与资格摘要对应。来源报告中的 `pending` 仍待验。
  比对时把工作区固定在同一提交。带 `source_condition_version` 的队列使用这项检查，历史快照保留原范围。
  刷新同版摘要保留源码状态。版本或任一包改变时需重新核对，刷新不会自动确认安装。
* 服务端行为或随包入口发生变化时，独立工作记录之外还要核对部署条件。
  [按发行基线发现回执](DELIVERY_QUEUE_2026-12-12.md#验收依赖与排期)后从 `impact.ungrouped_l2_receipts`
  查漏。逐件区分随包差异、独立交付与前次发行。此列表只覆盖选定区间中新增或修改的 L2 回执，
  不判定业务资格，也不替代无回执路径的源码核对。未启用发现和影响报告时没有此字段。
* 用 `--ref <提交>` 读取具有同版结构的历史快照。旧版摘要冲突时报告警告和回执身份。
  `--check` 遇到冲突返回失败，预防 Realtime 和 Live 的既有文本读取器拿错版本。
  仅在已部署工作区显式加 `--installed build` 时，才按原交接工具只读复核停止态登记。
  这项检查不执行启动、切换或模型推理，也不证明长期运行。
* 需要安排用户长稳时，在 `--installed build` 后加 [`--soak-space`](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。
  命令核对 Q03、原计划摘要、主包和输出目录，按该目录所在文件系统报告当下余量。
  观测时间独立于 `--as-of`。常规交接和 CI 不读取本机长稳计划，也不受实时余量影响。
* `--as-of` 指定带时区的观察时刻。对当前仍列出的待随包条件，按指定提交的第一父历史，
  逐份计算其源码验收回执最后一次变更到观察点的时间。先核对本地引用是否新鲜。
  浅历史显示未知。回执更新时间不代表用户首次需要、整组就绪或首次可用的时间。
  查看最早的记录，核实有没有用户被阻塞，再决定是否合批。按需运行，普通 CI 不遍历历史。
* [变更选择器](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/check_change.py)在状态页、总表、发行回执、摘要生成器、核对工具及其 CI 入口变化时运行这项 L1 检查。
  两种包的源码及登记版本的说明、`readback.json` 或 `change-validation.json` 单独变化时也会执行。
  保留当前登记、任务概览和历史记录的次序。发生冲突先对照确切版本、主备身份和来源，
  禁止只改历史文字来通过。若读取协议升级，先用旧反例验证新入口再撤销旧匹配检查。

## 主线生效复核

查看 PR 的 `Change verification` → `host-contracts`，核对拟合入的两个父提交和执行日志中的
`serve_handoff.py --check`。成功时作业摘要列出登记版本、仍有剩余工作的任务数、条件性部署记录数
和下次发行单列条件数。两类条件可能重叠，按适用场景阅读，不相加推算工作量或完成率。
合入后核对主线包含已验提交并读取交接。下一次相关 PR 复核实际触发及误报。

在 [#740](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/740) 的快照 `30f3ac6d5`，
历史文字使读者取到 rev572，而[回执](evidence/serve-storage-guard-release-20261216/issued.json)登记 rev792。
用 `python3 -IB tools/ci/serve_handoff.py --ref 30f3ac6d5 --check` 复现，预期退出 2。
集成提交 `316ac84f9` 核对到 rev792，包含本机停止态比对。常规随包列表为空时仍应读到
下次发行中程序状态迁移与工具选择的两项条件。按需验证主备与回退，沿用原发行窗口。

## 首轮试行结果

起点为主线 [#685](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/685)，
工作分支随后纳入 [#686](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/686)。
以下按当时提交复核。后续发行查当前回执。

| 验收对象 | 已核对的结果 | 持续复核 |
|---|---|---|
| 决策与授权 | 版本来源和重复交付可按证据判断。R07 暂缓、长稳由用户安排，授权无变化 | 同一问题再次提请前检查决定是否失效 |
| 接续 | 真实工作分支保存“推送结果未确认”，返回 1。用远端 tip 核对 `904bb237a` 后另存，干净工作区返回 0，无重复推送。临时仓库覆盖暂停、切分支、并发写入保护、未提交内容和损坏记录 | 外部动作必须另行对账。下一次中断分别记录环境恢复和恢复执行时刻 |
| 登记与文档 | 主线 `2d5038de3`、审计提交 `b3c0b0eda` 的旧匹配均先取到历史 rev572。按[原回执](evidence/serve-responses-group-20261215/issued.json)生成的摘要让 Python 和 Node 读取到 rev790。只读复核本机停止态成功 | 下轮发行按新回执核对。旧读取器仍依赖约定短语，所有消费者改读结构化来源后才可撤销兼容约束 |
| 渠道 | 集成提交 `9342f4b03` 生成并复核独立包的 8 个文件，SHA-256 为 `df0053004b4987318e8033da3db3a12a6e3b8815a93ebfb2fb092507c1e0bf6f`。未更新设备主备包 | 依赖内置更新或 Eval 采样保护的用户仍等待下一次适用综合发行 |
| 检查成本 | `e565a0fc2` 本机单独运行登记检查 5 次，中位 199 毫秒，包含启动 Python。只做有界观察 | 同类变化检查误报与漏报。若出现不相关阻塞，细化触发与来源规则，保留旧反例 |

**时间与优先级。** 对主线 `2d5038de3` 取北京时间 04:29 的观察点。两项条件性部署需求关联六份源码回执。
客户端各份回执最近变更距观察点 11 至 118 分钟，Eval 约 32 分钟。独立包已有可用路径，
继续在下一次综合发行核对两包的客户端及 Eval 保护。若用户实际被阻塞且无替代，按治理规则重新安排。
本次没有拿回执时间推算总工期或宣布节省了这些时间。

**历史反例。** 按首次合入各版发行回执的主线提交回放 rev770 至 rev790 共 11 个版本，
另加文档审计提交。未执行历史代码或修改原记录。

| 结果 | 对应提交 |
|---|---|
| 旧表未按版本保存有限队列，不能证明当前交接 | rev770 `29b9ccf67d` |
| 结构化记录可核对，首个文本版本仍是历史 rev572 | rev772 `22e72b9d84`、774 `d1af6ab44c`、776 `f77e5d5da6`、782 `0d8afadd24`、784 `76a9b9162f`、786 `bc5c7caff8`、788 `1e3bb919cd`、790 `955c9b5013` 及审计提交 `b3c0b0eda` |
| Q03 已更新但队列长稳指针仍在 rev776，拒绝当作当前交接 | rev778 `9acfff525e`、780 `422ab418d5` |

初次回放发现 rev774 队列没有重复存储计划摘要。现在交叉核对 Q03 和原始计划摘要，
队列另存摘要时也必须相符。旧指针冲突保留失败，未将历史长稳时长转给新版本。

**复现。** 完整历史中可运行以下命令。前两条读历史，第三条需要当前工作区真实文件。
第二条检查预期失败。六个套件共 73 项通过，覆盖变化选择、交付核对、接续和原有发行交接。

```sh
python3 -IB tools/ci/serve_handoff.py --ref 2d5038de3 --as-of 2026-12-16T04:29:00+08:00
python3 -IB tools/ci/serve_handoff.py --ref 9acfff525e --check
python3 -B -m unittest tools.ci.test_serve_handoff tools.ci.test_work_checkpoint \
  tools.ci.test_check_change tools.serve_audit.test_refresh_release_handoff \
  tools.serve_audit.test_operator_handoff tools.serve_audit.test_release_handoff
```

**回退。** 首版只涉及文档、离线接续与检查工具。回退时在工作分支按依赖逆序撤销
新增选择器和工具，保留用户决定、交付证据和追加日志。若摘要协议要回退，先保证
同一反例仍被拦住，保留独立构建目录和原发行检查。无需更换模型或操作已登记的包。

## 复核范围

按与本轮相同的验收案例核对后续改动，不用 PR 数或台账长度判断成效。
保留发布失败、客户状态、回退能力和证据来源。首版验收不包括改动运行中的 Serve、
替用户做长稳、获取私有账户、改变设备意图或增加平台常驻服务。这些事项沿用原任务分工。
