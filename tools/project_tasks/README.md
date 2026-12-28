# 持久项目查询任务

> 研发脚本按原路径从[配套工作区](../../docs/DEVELOPMENT_WORKSPACE.md)根目录运行。
> 已签发任务和设备操作使用原版工具与操作目录。临时工作区不能用于签发或登记。

[文件来源检查与任务升级](../../docs/evidence/serve-chat-file-sources-20261217/README.md)覆盖 #768 和 #769 共用的 18 个运行文件。独立客户端不自动升级任务，旧账本可继续固定原源码。

[已存音频检查与任务升级](../../docs/evidence/serve-stored-audio-headers-20261217/README.md)覆盖 #764 至 #767 共用的 18 个运行文件。独立包不含任务管理器，旧账本仍可固定原源码。

[断流核对客户端与旧任务迁移](../../docs/evidence/serve-chat-prefix-recovery-20261217/README.md)覆盖 #761 至 #763 共同的 18 个运行文件。独立包不含任务管理器。旧账本可保留原版，升级须先备份并显式规划。

[按键找回 Chat 与升级记录](../../docs/evidence/serve-chat-receipt-client-20261217/README.md)覆盖 #740 至 #760 的相同 18 文件运行代码。升级前先备份，按原状态显式规划。未知任务保持未知，旧账本可留在原版本。

[本次独立客户端和升级记录](../../docs/evidence/serve-chat-answer-lookup-20261216/README.md)覆盖 #733 至 #739 共用的运行时。旧任务可保持原版。需要升级时先备份，核对来源后显式规划和应用。

[当前传输与直接升级](../../docs/evidence/serve-http-framing-20261216/README.md)覆盖 #730、#731、#732。三种来源均可通过一次显式规划和应用直达本版。先核验备份，无需按提交顺序重复迁移。

[两版来源的迁移与传输验收](../../docs/evidence/serve-task-reply-integrity-20261216/README.md)覆盖 #730 和 #731。旧任务升级前先备份，按下文使用 `plan-migration` 和 `apply-migration`。若预检响应截断，先排查代理和连接后再显式续跑。若生成回包不完整，保留 `REQUEST_UNKNOWN` 并核对远端实际结果。独立客户端包不包含此任务管理器。

[#708 之后的来源核验](../../docs/evidence/serve-reader-formats-20261216/README.md)覆盖字符串格式更新。迁移必须精确匹配 18 个旧文件，复核时保留未决状态和已保存结果。安装独立客户端包不会迁移旧任务。

Python 读取器更新会改变任务源码摘要。使用 [#700 来源的四状态复核](../../docs/evidence/serve-chat-argument-budgets-20261216/README.md)核对旧任务。旧任务可继续使用旧源码，升级前先保存备份，按下文显式规划并应用。客户身份、协议和预算不随本次源码升级改变，未知结果仍需人工核实。

Chat 读取器的用量核对改变了任务运行时的源码身份。[兼容登记与四状态迁移](../../docs/evidence/serve-chat-detail-20261215/README.md)已覆盖主线 80a1ea9e6 的旧写入端。升级任务时使用完整源码和下文的显式迁移流程。独立客户端归档仅供普通应用导入。

每轮只授权一个现代工具调用。单次返回多个调用、收到旧式无 ID 调用或禁用工具后仍要求读取时，执行器在读取前记录 `response_or_business_contract`。迁移前已保存的超额计划不能继续读取。若其结果未知，保留 `TOOL_UNKNOWN`，只允许放弃，不能用 `repeat-read` 重试。既有任务按下文的源码升级流程显式迁移。[旧函数迁移和任务恢复](../../docs/evidence/serve-legacy-migration-20261214/README.md)

这是受控本地应用入口，使用 TLS 网关和一个客户端的独立 API Key。
工具仅查询本项目允许范围内的真实文档、发布和验收记录。
[合同](../../docs/SERVE_PROJECT_TASKS_2026-11-04.md) ·
[本机真实恢复验收](../../docs/SERVE_PROJECT_TASKS_RESULT_2026-11-04.md)。
[双客户端预算与恢复预检验收](../../docs/SERVE_PROJECT_TASK_BUDGET_RESULT_2026-11-04.md)。
[源码升级与同客户端Key轮换验收](../../docs/SERVE_TASK_MIGRATION_RESULT_2026-11-04.md)。
[终态归档、永久保键与中断恢复验收](../../docs/SERVE_TASK_ARCHIVE_RESULT_2026-11-04.md)。
[一致性备份与单活恢复交接验收](../../docs/SERVE_TASK_BACKUP_RESULT_2026-11-04.md)。
[管理错误合同与真实短验](../../docs/SERVE_TASK_ERRORS_RESULT_2026-11-04.md)。

先显式创建新 store，任务不会自动删除，幂等键一直保留：

```bash
python3 -B tools/project_tasks/runner.py init \
  --root .q4t-work/project-tasks --max-tasks 16
```

配置文件须位于 build/ 或 .q4t-work/，权限0600。由可信操作员填写
真实连接 IP、证书 DNS 名、CA 和私有 API Key；下面是结构示例，不是
已部署配置。协议和模板 SHA 从已经验收的发布元数据选取。

```json
{
  "client_id": "alpha",
  "base_url": "https://q4t.internal.example:8443/v1",
  "connect_host": "192.168.1.10",
  "ca_file": "/absolute/path/to/ca.pem",
  "api_key": "API_KEY_FROM_PRIVATE_CONFIGURATION",
  "model": "qwen3.8-flash-next",
  "protocol_sha256": "64 lowercase hex characters from accepted release",
  "template_sha256": "64 lowercase hex characters from accepted release"
}
```

设置 `model` 时可选能力文档中的主名或明确列出的 Chat 别名。rev780
使用主名。支持别名的服务会在预检中同时确认主名和请求名，任务从
首次批准的预检固定主名。若别名换了目标，恢复前需恢复原绑定。
新任务及正在恢复的任务都会核对协议与模板摘要。

提交一个有业务意义且稳定的幂等键。相同client/key与相同请求合同会
返回已有状态；改变问题或预算却复用同一键会拒绝。这里的client_id
是私有配置，不是可供远端调用者自行冒充身份的HTTP参数。

```bash
python3 -B tools/project_tasks/runner.py submit \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001 \
  --question '读取 docs/MODEL.md 第1到24行，回答 architectures 并引用来源。' \
  --max-requests 4 --max-tools 8 --max-tokens 512
```

任务完成会返回答案和outcome；全部读取失败是UNVERIFIED，不是已核实
的业务答案。submit/resume退出0表示任务流程完成，退出2表示需要继续或处置，退出1
表示拒绝/异常。状态和outcome都应检查，不能只看进程退出码。

管理错误遵循[错误合同](../../docs/SERVE_TASK_ERRORS_2026-11-04.md)与
[JSON Schema](../../docs/project-task-errors-v1.schema.json)：stderr单个JSON，
`profile=q4t-project-error-v1`，按`code`和`next_action`处理；不输出原始
异常/argv/HTTP正文。`error`字段为规范化类别，`automatic_retry=false`。
参数错误也退出1（原argparse退出2），键盘中断退出130。缺少、重复、
缩写或不适用参数在读取profile前拒绝；不再静默忽略`--reason`等参数。

| 常见code | 处置方向 |
|---|---|
| `invalid_arguments` / `invalid_profile` | 修正命令或私有配置 |
| `busy` | 核对持有者；退出后重新检查，不自动重放 |
| `task_capacity` / `key_capacity` / `archive_capacity` | 核对相应容量与保留政策；永久键不自动删除 |
| `plan_changed` / `plan_stale` | 核对摘要/目标及当前revision，再显式重做计划 |
| `retention_pending` / `store_retired` | 核对未完成操作或交接计划 |
| `remote_auth` / `transport_error` / `internal_error` | 先检查任务持久状态，再处理认证/连接或保留现场 |

错误码不会证明一次调用没有执行。`REQUEST_UNKNOWN`/`TOOL_UNKNOWN`
仍是有效任务状态，必须按原revision显式resolve，不能仅因异常而重试。


```bash
python3 -B tools/project_tasks/runner.py inspect \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001
python3 -B tools/project_tasks/runner.py resume \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001
```

resume复用已保存结果和响应，只执行未开始的调用。ACTIVE表示另一个
应用进程持有任务锁；REQUEST_UNKNOWN/TOOL_UNKNOWN不会被自动执行。
所有请求/工具尝试和运行次数继续消耗原预算。

`--max-tokens`只用于submit，范围1..512，默认512。按客户端策略选取，
例如beta策略上限64时显式传64；同一任务的预算在resume时不能覆盖。
每轮先以完整对话进行只读token/客户端预算预检，不接受静默缩短输出。
PREFLIGHT_REJECTED保存有界错误分类、code和param，不消耗生成/工具次数。
修正外部条件后可显式resume；PREFLIGHT_PENDING/PREFLIGHT_APPROVED也会
重新预检，旧批准不代表资源预留。新任务实现见
[预算合同](../../docs/SERVE_PROJECT_TASK_BUDGET_2026-11-04.md)。

未知结果需先inspect，核对原记录，然后携带它返回的完整revision：

```bash
python3 -B tools/project_tasks/runner.py resolve \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001 --revision EXACT_CURRENT_REVISION \
  --decision repeat-read --reason '已确认是只读资料查询，允许新的读取尝试'
```

`repeat-read`保留原未知尝试，新的读取可能观察到更新后的文件；
`discard-request`放弃该次未知模型输出，不证明它未执行或已经取消；
`abandon`明确终止任务。处置本身不发请求，之后再显式resume。
未经显式迁移的客户端绑定或执行源码变化会拒绝继续，不能编辑数据库绕过检查。

[#548 至 #551 共用的任务源码](../../docs/evidence/serve-chat-http-contract-20261214/README.md)可按下列流程升级到保存发送时请求身份的 Python 客户端。已保存的工具结果沿用原结果，未知状态不重试。

代码升级或同客户端API Key轮换，先生成私有计划并查看计划中的旧/新
源码、Key指纹、任务revision和剩余预算，再用返回的plan_sha256应用：

```bash
python3 -B tools/project_tasks/runner.py plan-migration \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha-new.json \
  --key release-question-001 --plan .q4t-work/alpha-handoff.json \
  --reason '升级至已验任务实现，保持同一客户端和任务合同'
python3 -B tools/project_tasks/runner.py apply-migration \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha-new.json \
  --key release-question-001 --plan .q4t-work/alpha-handoff.json \
  --plan-sha256 EXACT_PLAN_SHA256
```

计划父目录须私有0700，计划0600；生成后任务变化则需新计划。迁移
只追加事件，重复apply返回已应用，不执行HTTP/工具；命令退出0表示
计划/迁移操作成功，不表示业务任务完成。之后用新profile显式resume。
已知结果复用、未知状态及原预算保持；旧Key不能继续操作新绑定任务。

从 #632 合入时的源码迁移到支持 Chat 参数与答案值校验的版本，可按上面的显式迁移步骤操作。[四种状态的回放](../../docs/evidence/serve-chat-schema-values-20261215/README.md)保留未知结果的手工确认要求。

当前登记表包含早期 SRV 运行器、rev780 对应的任务源码，以及 #525、#526、
#527、#529、#531、#532、[#533](../../docs/evidence/serve-audio-history-client-20261214/README.md)、
[#534 至 #536 共用](../../docs/evidence/serve-task-media-upgrade-20261214/README.md)、
[#537](../../docs/evidence/serve-review-terminal-20261214/README.md)
和 [#538 至 #541 共用](../../docs/evidence/serve-response-result-binding-20261214/README.md)的任务源码身份。对这些版本，先按上面的命令生成计划，再
按摘要应用；已完成任务可用 `inspect` 读回答案。每个新登记来源均已对
已完成任务、已保存结果和两种未知状态做过升级与快照验证。
[确切提交和结果](../../docs/evidence/serve-task-source-upgrade-20261214/README.md)。同client Key轮换仍只
能使用原CA，不允许同时换client、TLS origin/IP、模型/协议/模板、
问题或预算。
未知源码须先审查适配。实际Key撤销仍需先准备新网关私有包、停旧
网关并确认清理、再运行新包；迁移命令不管理服务，不证明新Key的
远端client映射。原因中不要填写凭据。详见
[迁移合同](../../docs/SERVE_TASK_MIGRATION_2026-11-04.md)。

rev780 主包的 `d24cf789` 到发现候选 `0b5a80f2` 已验证主名
`qwen3.8-flash-next` 的只读任务有向升级。按下方命令使用完整摘要。
该路径只适用于登记的精确协议、客户和模板绑定。
[真实中断、续答与旧任务](../../docs/evidence/serve-model-discovery-20261214/README.md)

需要使用 WebM 源码版时，已有 `d24cf789` 或 `0b5a80f2` 的主名只读任务可
直接显式升级到 `4fc1e0e2`，无需部署中间引擎。前缀仅供查阅，实际配置用
[登记表](compatible_protocols.json)中的完整摘要。两条路径均已验证真实中断续答，
不涵盖别名、逆向迁移或下一次尚未确定的包身份。

需要函数回填源码版时，上述三个主名来源均可直接显式升级到
`152c3aab`。本次复用已验的旧协议，新增差异限于 Responses 和
Conversations。三条路径分别在 Thor 上验证迁移、恢复、身份与预算。
[定向回归与范围](../../docs/evidence/serve-response-result-binding-20261214/README.md)

主线 #546 的 18 份任务源码已归档。更新本轮 Python 客户端后，已有任务须先核对
`plan-migration` 生成的摘要并通过 `apply-migration` 显式升级。升级过程不执行工具。
已保存的结果继续使用，结果未知的任务保持待确认。 [验证记录](../../docs/evidence/serve-history-alias-projection-20261214/README.md)

### 双包切换前检查

[rev800 交接](../../docs/evidence/nvfp4-device-20261229/README.md)验证了主备的应用查询和服务恢复。
这不授予旧任务的 SQLite 迁移许可。既有任务保留原身份、数据库、读取器与凭据，
重开前核对原协议，跨批迁移须另行验证。

源码客户端已核验 [C/C++ 双包的六向接续](../../docs/evidence/native-admission-20261228/README.md)。
rev796 两个角色的主名只读任务可显式迁往 [rev798](../../docs/evidence/native-device-20261228/README.md)
的主包 `d7b932e8` 或备包 `a883e977`，本批两包也可互迁。操作前保留原客户端和账本，
核对[完整协议](../../docs/evidence/native-device-20261228/host.json)、身份与预算。
仅源码变化也需显式迁移。未授权将本批任务迁回 rev796。

rev794 两个角色的只读项目任务均可显式迁到 rev796 主包 `6d3997e3` 或回退包 `8b9766fe`。[登记后的两个角色](../../docs/evidence/serve-tool-registration-20261224/registration/installed-task-transitions.json)之间可双向显式迁移。先备份，按[本轮六向接续记录](../../docs/evidence/serve-tool-summary-continuity-20261223/README.md)核对完整摘要。新任务不能降回 rev794。未知请求和未知工具状态都不自动重试。服务切换不会替你改写任务账本。

[原候选六向许可](../../docs/evidence/serve-registered-continuity-20261223/README.md)保留。rev794 两个角色均可迁往原候选 `484fb8f4`、`f76e4115`，原候选之间可以双向迁移。原候选和本轮候选之间没有直接许可。

rev794 主包 `9a8a826e` 与回退包 `86e0c8cb` 可双向显式迁移，rev792 的两个角色均可迁往任一新包。 [六向实机记录](../../docs/evidence/serve-combined-continuity-20261217/README.md)仅覆盖主模型名下的只读项目任务。先确认完整协议摘要。保留旧任务快照和原始预算。服务自动回退不会把新任务迁回 rev792。

rev792 主包 `4d414966` 与回退包 `530352b8` 可双向显式迁移，rev790 的两个角色均可迁往任一新包。 [六向实机记录](../../docs/evidence/serve-storage-task-continuity-20261216/README.md)仅覆盖主模型名下的只读项目任务。先确认完整协议摘要。保留旧任务快照和原始预算。服务自动回退不会把新任务迁回 rev790。

rev790 主包 `8a846f54` 与回退包 `a618c9cc` 可双向显式迁移，rev788 的两个角色均可迁往任一新包。 [六向实机记录](../../docs/evidence/serve-responses-task-continuity-20261216/README.md)仅覆盖主模型名下的只读项目任务。先确认完整协议摘要。保留旧任务快照和原始预算。服务自动回退不会把新任务迁回 rev788。

主包和独立回退包可能使用不同的协议摘要。已有旧版两包与候选主包的
CMake 协议输入清单时，就能列出只读项目任务待审的方向，准备续答用例。
以下命令使用旧版的 `registration/packages.json` 和原生源码目录。

```bash
python3 -IB tools/ci/release_preflight.py preview-task-transitions \
  --previous "$previous_packages" --source-root "$source" \
  --sources "$build/generated/q4t/server/chat_protocol_sources.json" \
  > build/task-preview.json
sha256sum build/task-preview.json
```

预演假设模型与模板保持不变。增量方式核对旧包引擎绑定的源码清单，
将两包共有的变化应用到回退侧，保留原角色差异。如果更改了角色特有的
实现、增删了协议输入，或旧包没有内置清单，同时提供
`--fallback-root` 与 `--fallback-sources`，直接按两棵候选源码树核对。
两种方式均不签发迁移许可。审核后保存预演文件的摘要。

两组实包可读后执行下列检查。两个包参数分别指向旧版与候选版的
`registration/packages.json`。提供预演时加上最后一行，命令会核对旧包、
新旧模型、模板和协议，再读取当前登记及证据。未做预演时可省略最后一行。

```bash
python3 -IB tools/ci/release_preflight.py task-transitions \
  --previous "$previous_packages" --candidate "$candidate_packages" \
  --preview build/task-preview.json --preview-sha256 "$reviewed_sha256"
```

结果覆盖旧版两个角色到新版两个角色的四条路径，以及新版之间的两个
切换方向。`unchanged` 表示主模型、模板和协议相同。`reviewed` 表示
该方向有唯一登记并且本地证据摘要匹配。`needs_review` 给出缺口数量和
逐项原因。命令成功表示生成了报告，使用前仍要检查所需方向。

rev786 主包 `56b2549e` 与回退包 `3346b22b` 可双向显式迁移。rev784 的两个角色均可迁往任一新包。
[六个方向的中断与续答](../../docs/evidence/serve-reader-task-continuity-20261215/README.md)只覆盖主模型名下的只读项目任务。
先核对完整协议摘要。没有从 rev786 写回 rev784 任务的反向许可。服务自动回退不会改写任务库。

rev784 主包 `a09010de` 与回退包 `264ab3a4` 之间可双向显式迁移。两份 rev782 任务都可分别迁至任一新包。
[六次中断与续答](../../docs/evidence/serve-runtime-task-continuity-20261215/README.md)使用相同主名、租户、地址、密钥和 CA。
迁移前先核对部署的完整协议摘要。没有登记从新版回到 rev782 的反向授权。

rev782 两份主名协议 `152c3aab` 和 `23cae4dd` 可双向显式迁移。rev780 的
`d24cf789` 和 `e920d7cf` 可分别升级到上述任一路径。仅支持主名只读任务。
实际迁移按[完整协议摘要](compatible_protocols.json)独立审核，
每次重新检查客户端、地址、证书、密钥、工具结果和剩余预算。
切换服务版本不会改写 SQLite 任务。保持协议不变但任务程序来源发生
变化时，仍须按源码升级流程处理。
[实机中断与续答](../../docs/evidence/serve-task-pair-continuity-20261214/README.md)

已审核的协议升级使用独立`plan-protocol`/`apply-protocol`，参数与上面
迁移命令相同，新profile仅改变protocol_sha256。先停妥旧任务进程，
核对计划旧/新协议、版本对的审核依据、revision、来源及剩余预算，
再显式apply，之后才resume。已登记63b29f13→fc63db28，以及
fc63db28→ddfba8c0两个有向步骤；后一项23 CPU、2入口检查及两版本
真实恢复已[限定接受](../../docs/SERVE_TASK_OPERATIONS_RESULT_2026-11-04.md)。
新增ddfba8c0→15d7ccb1的独立监听生命周期审核与11j精确来源登记，
当前验收进展见`docs/STATUS.md`。不自动跳过步骤；各次明确计划/应用
均计入共享8次迁移限额。启动TCP可早于HTTP就绪，恢复仍需重新预检。
没有直接登记63b29f13→ddfba8c0，需两次明确计划/应用并分别计入原8次
迁移上限。登记不触发自动升级，
完整摘要和依据见`compatible_protocols.json`；不推导未登记方向兼容。
同client/origin/IP、CA、Key、模型/模板必须保持，普通Key或CA迁移
不能代替协议计划。活跃、终态、归档和已清正文的永久键均覆盖，
未知执行仍不重放。准备和应用均不联网，不能证明目标服务已部署；
恢复会重新发现能力并逐轮预检。参见
[协议迁移合同与当前验收边界](../../docs/SERVE_TASK_PROTOCOL_2026-11-04.md)。
[两版本真实恢复已限定接受](../../docs/SERVE_TASK_PROTOCOL_RESULT_2026-11-04.md)：
旧应用已保存的工具结果不重放，新版只续最终答案。归档协议迁移的
接受路径以CPU事务/进程中断证据为准；真实模型轮验证归档去重和反向
拒绝。已迁移账本不能用旧读者继续执行，不通过删除事件或回滚预算降级。

CA交接使用独立的显式计划，见[信任迁移合同](../../docs/SERVE_TASK_TRUST_2026-11-04.md)。
[双CA真实恢复与归档保键短验已限定接受](../../docs/SERVE_TASK_TRUST_RESULT_2026-11-04.md)。
新profile仅更换ca_file对应材料，client、origin/IP、Key、模型、
协议/模板保持；先停妥旧任务进程，核对计划旧/新CA SHA、revision、
来源及预算，再应用摘要。不能用普通apply-migration应用信任计划。

```bash
python3 -B tools/project_tasks/runner.py plan-trust \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha-new-ca.json \
  --key release-question-001 --plan .q4t-work/alpha-trust-plan.json \
  --reason '同一服务更换经运维确认的CA，保留已保存业务结果'
python3 -B tools/project_tasks/runner.py apply-trust \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha-new-ca.json \
  --key release-question-001 --plan .q4t-work/alpha-trust-plan.json \
  --plan-sha256 EXACT_PLAN_SHA256
```

信任计划不联网、不管理网关、不撤销旧CA。应用后再显式resume，
完整TLS/主机名校验、能力发现与预算预检仍会执行；未知请求/工具
保持UNKNOWN，不能借迁移重放。CA来源需由运维独立确认，计划仅
记录显式配置选择。更换Key和CA必须分开操作，不能混成一次迁移。
已完成任务保持答案，归档/已清正文的永久键只追加信任绑定事件，
不改正文或原合同摘要。重复apply/submit保持零执行，旧绑定拒绝。

profile读取至多65536字节、1至8张PEM证书并检查包含CA；拒绝
非证书附带数据。摘要与TLS上下文使用同一不可变材料快照，运行中
原文件替换不改变该进程的信任集。新进程读取新材料后仍需匹配任务
绑定。上下文不继承系统默认CA或SSLKEYLOGFILE，不关闭验证。只接受
由profile返回的已验证快照来构造内部Client。

要回收终态任务占用的活跃名额，先停妥该store的旧版任务客户端，
再显式启用留存；之后只用支持留存的版本访问，不能回退旧代码继续
使用扩展store。原store_id不变，已有任务不自动归档。默认策略是
4096永久键、1GiB归档计额和正文最少保留一天；参数只在启用时选择。
max_keys覆盖活跃及已归档任务。目录簿/回滚预留65MiB，剩余空间
还计入键与正文；最小归档配置66MiB，满额拒绝而不自动清理。

```bash
python3 -B tools/project_tasks/runner.py enable-retention \
  --root .q4t-work/project-tasks --max-keys 4096 \
  --archive-bytes 1073741824 --min-retain-seconds 86400
python3 -B tools/project_tasks/runner.py retention-status \
  --root .q4t-work/project-tasks
```

仅COMPLETED/FAILED/ABANDONED可归档。计划放在store外的私有0700
目录；检查原revision、客户端、文件身份与策略后，按返回SHA应用。
完整原账本/响应整体移动，释放活跃名额，永久键继续计入max_keys。

```bash
python3 -B tools/project_tasks/runner.py plan-archive \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001 --plan .q4t-work/private/task-archive.json \
  --reason '任务已终结，保留原件并回收活跃名额'
python3 -B tools/project_tasks/runner.py apply-archive \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001 --plan .q4t-work/private/task-archive.json \
  --plan-sha256 EXACT_PLAN_SHA256
python3 -B tools/project_tasks/runner.py inspect-archive \
  --root .q4t-work/project-tasks --profile .q4t-work/alpha.json \
  --key release-question-001
```

正文保留期到期后，用相同流程的plan-prune/apply-prune显式清理。
计划文件名另取新名，原因说明清理依据；只删除精确封存的正文文件，
不删除键。重复submit/resume返回ARCHIVED且退出2，不返回答案或
再次执行；只有inspect-archive在正文仍在时返回原答案，清理后只
返回payload_state=purged。同键修改问题/预算会拒绝。归档任务的
同client Key轮换继续使用plan-migration/apply-migration，CA交接用
plan-trust/apply-trust，已审核协议升级用plan-protocol/apply-protocol。
三类共用原8次归档绑定变更上限；只更新绑定链，不改正文，也不发送
HTTP或撤销远端Key/CA。

如操作中断，retention-status返回RETENTION_PENDING和operation_sha256。
核对操作日志后按该摘要恢复；未恢复前普通提交/查找拒绝。若事务在
提交前中断，状态仍READY且原任务未移动，可重新应用原计划。

```bash
python3 -B tools/project_tasks/runner.py finish-retention \
  --root .q4t-work/project-tasks --operation-sha256 EXACT_OPERATION_SHA256
```

finish仅保存最近一次完成回执；同计划apply按该键历史核对已执行。
这些管理命令退出0只表示管理操作成功，不表示新业务完成。正文
清理前如需备份，可用下方完整快照入口；当前不提供策略扩容命令，
不能手改store/目录簿或删键绕过准入。

完整备份会短暂锁住整个store及其任务；请先停妥旧版客户端，并选择
没有活跃任务的维护窗口。忙锁、未完成留存操作、未知文件或容量
不足时拒绝，不强行停止进程。先创建0700私有父目录，显式保存到
新快照目录；备份包本身不能当作可执行任务库。

```bash
python3 -B tools/project_tasks/backup.py backup \
  --root .q4t-work/project-tasks \
  --snapshot .q4t-work/private/task-backup-001 --max-bytes 2147483648
python3 -B tools/project_tasks/backup.py verify \
  --snapshot .q4t-work/private/task-backup-001 \
  --snapshot-sha256 EXACT_SNAPSHOT_SHA256
```

verify不依赖模型/HTTP，也不会恢复任务。输出SHA是manifest内容摘要，
逐文件原件还会全部核对；备份包含业务正文，继续按私有资料保存。
未生成seal的草稿不可使用；源保持完全一致时可再次backup继续。
源已有新写则需新快照目录，旧草稿保留，不自动删除或收编异常文件。

需要更换任务库路径时，先停写，用刚完成的快照生成交接计划。源
路径必须仍可逐项核对且完全未变；源不可达或已变化会拒绝，不能
将旧快照强制激活。目标必须不存在，禁止覆盖旧库或放在源/快照内部。

```bash
python3 -B tools/project_tasks/backup.py plan-restore \
  --root .q4t-work/project-tasks \
  --snapshot .q4t-work/private/task-backup-001 \
  --snapshot-sha256 EXACT_SNAPSHOT_SHA256 \
  --destination .q4t-work/private/project-tasks-restored \
  --plan .q4t-work/private/store-restore.json \
  --reason '维护窗口内迁移任务库，保持原业务与幂等记录'
python3 -B tools/project_tasks/backup.py apply-restore \
  --plan .q4t-work/private/store-restore.json --plan-sha256 EXACT_PLAN_SHA256
```

命令先准备不可执行的目标、更新物理身份，再持久封源并原子发布
目标。之后所有任务命令显式换用新root；原profile/key/预算不改，
源码升级仍使用原迁移合同。已知结果复用，UNKNOWN仍需原有显式
处置，恢复不表示未知调用未发生。归档键增加placement身份记录，
原事件/正文/保留期保持；已清理的正文不会从另一个旧备份补回。

若中断，重新apply相同计划和摘要；目标已发布时返回已应用，不
覆盖新任务结果。封源后只能显式继续该交接，不能删handoff.json
或改store.json来启用旧路径。未完成的初始化元数据可能需要保留
草稿并另做新计划；源已封时须保留原工作目录并继续原计划。
源/快照/交接工作记录均不自动删除。最多8次交接，新增归档身份
记录仍计入原存储额度；本机交接不等同于源盘丢失后的灾备恢复。

store、SQLite账本和wire都是私有资料；同UID是可信边界。没有自动
清理、自动任务迁移、队列服务或后台恢复，不提供多机协调或通用exactly-once。
运行本入口不启动或停止模型服务；开发HTTP验证仍需在共享GPU租约内。

CA和已审核协议迁移状态以[STATUS](../../docs/STATUS.md)为准；模型/
模板/目标地址或未登记协议迁移、正式保留/容量变更及源盘丢失灾备
仍需明确策略。
旧版本账本可离线核验，但不能自动迁移到新执行源码。已保存的本机验收证据
可以离线核对，不启动模型或HTTP：

```bash
python3 -B tools/project_tasks/report.py verify
python3 -B tools/project_tasks/budget_report.py verify
python3 -B tools/project_tasks/migration_report.py verify
python3 -B tools/project_tasks/archive_report.py verify
python3 -B tools/project_tasks/backup_report.py verify
python3 -B tools/project_tasks/protocol_report.py verify
```
