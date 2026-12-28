# 托管服务与外部接入

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

[项目首页](../README.md) · [文档导航](README.md) · [设备登记](STATUS.md#当前实际默认) · [版本与限制](DELIVERY_QUEUE_2026-12-12.md)

命令从仓库根目录运行。示例涉及本机路径时，先检查对应的模型、密钥或发行包是否可用。
开发验证由[同一 GPU 租约](../AGENTS.md#硬性约定)覆盖整个阶段。历史回执只证明对应版本与场景。

[源码版网关](#源码版固定客户网关) · [入口配置](#原生服务入口与可选前置) · [管理程序身份](#核对实际执行的服务管理代码) ·
[可选前置](#可选-nginx-前置) · [MCP](#mcp工具与私网接入) · [Webhook](#原生-webhook-订阅) ·
[网页搜索](#原生网页搜索) · [Shell 回执](#托管-shell-读取项目回执)

## rev800 托管操作

参考设备已完成标准 NVFP4 主备登记，短验后保持 `STOPPED`。
[设备交接](evidence/nvfp4-device-20261229/README.md)列明两份清单、引擎、分发器和回退边界。
[部署记录](#托管主备的模型部署记录)绑定独立只读位置。主备包与模型内容必须同时通过核验。
本机原生包使用进程模式。把 `q4t` 指向**实际核准包**的 `bin/q4t`。
从私有交接记录读取服务 UUID、状态目录、包绝对路径、清单 SHA-256 和模型目录。
独立管理程序、直接引擎及版本周期不能混用。模型目录保持只读。
原 v28/v29 的长稳脚本只适用于相应旧包。[v1 长稳](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)须先确定候选，再核验专属计划。

1. 先用 [managed-status](#原生查询与停止登记服务) 和 [verify-versions](#源码版版本周期核验)
   核对停止或运行意图、修订号、周期 UUID 和当前有效负载。停机状态下没有业务就绪信号。
2. 确需启动时，使用[前台](#源码版托管前台运行)或[后台](#源码版托管后台运行)命令，
   携带 `--version-cycle-id`。要恢复已有运行意图时使用[续跑入口](#源码版托管续跑)。
3. 仅停机后才可[迁移或回退](#在已登记的控制根之间迁移)。
   移存、回退和回到新包均要复查当下修订和剩余位置。原核准文件、旧目录和客户账本须保留。

### rev798 托管操作

[原设备交接](evidence/native-device-20261228/README.md)保留。SSD-Stream 目录已移除，
原 v29 登记只供审计。新登记后的查询统一指向当前主包。不得对旧包覆盖模型位置、
复用旧权重资格或再次使用一次性的 `--retire-rev798`。

## 源码版固定客户网关

适用于可信本机的新服务。登记版继续按[原接入流程](#原生服务入口与可选前置)操作。
按[源码构建](../README.zh-CN.md#构建)配置，另运行
`cmake --build .q4t-work/dev-build --target q4t_ingress`。
新建受监护实例使用与引擎同一次构建的网关。初始化会核对构建时固定的二进制
摘要和 TLS 能力。保留旧程序供原状态回退。独立前置代理继续可选。
将生成的 `q4t-ingress` 安装为服务用户或 root 持有的普通可执行文件，权限 0755。
保留这个绝对路径和可信构建记录中的 SHA-256，勿经符号链接。

在状态目录之外准备两个独立的私有文件。文件由服务用户持有，权限 0600，
仅一个硬链接，路径不经符号链接。文件和证书不要放入代码仓库或日志。
以下尖括号表示需要替换的私有值。示例后端策略使用 v4，客户端顺序必须与入口一致。
`gateway_token` 用独立随机的 64 个小写十六进制字符，只给网关与引擎使用。

```json
{
  "version": 4, "revision": 1, "fair_queue": false,
  "gateway_token": "<backend-token>",
  "clients": [
    {
      "id": "alpha", "max_inflight": 1, "max_control_inflight": 1,
      "max_prompt_tokens": 1024, "max_output_tokens": 128,
      "max_body_bytes": 65536, "max_file_body_bytes": 65536,
      "requests_per_minute": 8, "tokens_per_minute": 8192
    }
  ]
}
```

入口文件的每个 API Key 独立生成，使用 32 至 128 个字母、数字、下划线或短横线。
客户通过 `Authorization` 的 Bearer 方式传入自己的密钥。以下示例要求有适用于
`localhost` 的有效证书，客户端应信任其签发者。只有回环监听可选择 `"tls": null`。
需要对外监听时同步设置绑定地址、服务域名、证书和允许的来源网段。
勿将后端或运维端口暴露给客户。

```json
{
  "version": 1,
  "binary": "/opt/q4t/bin/q4t-ingress",
  "sha256": "<trusted-binary-sha256>",
  "policy": {
    "version": 2, "listen_host": "127.0.0.1", "listen_port": 8443,
    "server_name": "localhost", "allowed_client_cidrs": ["127.0.0.1/32"],
    "upstream_port": 8000, "upstream_operations_port": 8001,
    "per_client_inflight": 2, "global_inflight": 4,
    "per_client_rps": 10, "burst": 10, "body_bytes": 65536,
    "upstream_idle_seconds": 30,
    "clients": [{"id": "alpha", "api_key": "<client-key>"}]
  },
  "tls": {
    "certificate": "/etc/q4t/server.pem", "key": "/etc/q4t/server.key",
    "ca": "", "require_client_certificate": false
  }
}
```

沿用[本机服务说明](../README.zh-CN.md#从源码运行本机监护服务)中的模型、共享租约和程序变量。
将两个文件的绝对路径分别赋给 `policy` 和 `ingress`，选择**全新的**私有状态目录。
初始化时 `--port` 须与 `upstream_port` 相同。三个端口必须互不相同。

```bash
"$q4t" service init --state "$state" --model-dir "$MODEL_DIR" --port 8000 \
  --lease "$GPU_LOCK" --client-policy-file "$policy" --ingress-config "$ingress"
"$q4t" service check --state "$state"
"$q4t" service version-status --state "$state"
```

`check` 检查文件与程序身份。实际监听、TLS 和模型绑定需要启动后核对。
使用原本机命令启停，查看 `status` 的 `business_ready`、`gateway_generation` 和
`gateway_bound_model`。允许转发前须确认已绑定当前就绪模型。
[网关的独立重启预算](../src/service/native_ledger.cpp)限制连续失败。
网关替换不会重启健康模型，模型侧分钟预算延续。入口进程自身的瞬时限流桶会重置。
入口恢复期间不要自动重发写请求。

两个原始文件继续按字节固定。移走或修改文件不会撤销已加载的密钥，还会阻止下一次校验。
原有 `q4t-local-ingress-v1` 保持固定密钥。此类服务需要立即撤销访问时先停流再停机。
保留原文件、程序、状态与用量记录，按[恢复与回退说明](evidence/native-gateway-20261224/README.md)处理。

## 源码版在线轮换和撤销

新建网关状态使用 `q4t-local-ingress-v2` 或 `q4t-local-ingress-v3`。用 `version-status` 确认 `managed_access`
为真。初始化完成后 `native-access.json` 是当前策略的持久记录。原始文件中的密钥
仅用于初始化和核验历史归属。不能删除持久记录来重置服务。旧 v1 及登记版状态各用原管理器。

沿用上文程序和状态变量。准备权限为 0700 的私有目录，`keys` 指向其中的 0600 普通文件。
`proposal` 指向私有目录内尚不存在的文件。每次都按原顺序提供所有客户。
示例只有一个客户，尖括号内替换成实际的独立随机密钥。

```json
{"version":1,"clients":[{"id":"alpha","api_keys":["<current-key>","<next-key>"]}]}
```

```bash
"$q4t" service access-status --state "$state"
"$q4t" service access-propose --state "$state" --keys "$keys" --proposal "$proposal"
"$q4t" service access-apply --state "$state" --proposal "$proposal" --wait-seconds 3
"$q4t" service access-status --state "$state" --request-id "$request_id"
```

将提案返回的 `request_id` 用于最后一步查回。`--wait-seconds` 指定提交后的轮询时长，
范围 0 至 10 秒，默认 3 秒。即使为 0 也观察一次。文件操作和单次控制请求另计，
命令总耗时可能超过该值。先发布新旧密钥，确认新密钥可用后，
在另一份提案中仅保留新密钥。每个客户最多 4 把有效密钥。用空数组撤销该客户的全部密钥。
历史指纹不能转授其他客户。限额跟随原客户。新增客户先按下节操作。

* `durable` 表示完成持久提交。只有当前入口的版本和摘要相符时 `live_applied` 才为真。
  查回旧请求时同时核对 `receipt` 和当前 `durable` 的版本。停机期间没有实时入口。
  新网关不能得到有效记录时拒绝接入，不能恢复初始密钥。
* 运行中读取失败保留最近已生效的密钥，模型不重启。写入结果未知时先查回，
  用同一提案重试，勿重置状态。紧急撤销无法确认时应立即停流并停止服务。
* 回退前确认停流和持久停止。只使用支持当前状态格式的配套程序和原网关。
  保留凭据记录、账本、原配置和使用量。切勿手动回写旧快照、降低状态版本，
  或用旧密钥另建服务。详见[轮换与故障验收](evidence/native-access-20261224/README.md)。

## 源码版在线调整客户限额

在新状态目录同时传入入口配置和 v3 或 v4 后端策略。用 `version-status` 确认
`managed_limits` 和 `managed_access` 均为真。请保留初始化的文件、位置和内容。
`native-limits.json` 保存提交后的策略，`limits-status` 提供已确认的版本和摘要。
密钥及限额各自提交，两者的版本号相互独立。

沿用上文示例的客户。将完整客户表放入私有目录中的 0600 文件 `limits`，
按原顺序列出所有已有客户。新增客户只可追加。提案路径 `limit_proposal` 必须未被占用。
下例把 alpha 的 RPM 从 8 调到 12。网关的瞬时限速、总容量及公平调度开关保持初始化设置。

```json
{
  "version": 1, "policy_version": 4,
  "clients": [
    {
      "id": "alpha", "max_inflight": 1, "max_control_inflight": 1,
      "max_prompt_tokens": 1024, "max_output_tokens": 128,
      "max_body_bytes": 65536, "max_file_body_bytes": 65536,
      "requests_per_minute": 12, "tokens_per_minute": 8192
    }
  ]
}
```

```bash
"$q4t" service limits-propose --state "$state" --limits "$limits" --proposal "$limit_proposal"
"$q4t" service limits-apply --state "$state" --proposal "$limit_proposal" --wait-seconds 5
"$q4t" service limits-status --state "$state" --request-id "$limit_request_id"
"$q4t" service usage-status --state "$state"
```

* 将提案返回的 `request_id` 赋给 `limit_request_id`。提交回执的 `durable` 只确认落盘。
  查回时确认 `receipt_known`，比对回执与持久版本，确认 `live_applied` 和当前模型代号。
  轮询预算与换钥相同。超时或结果未知时先查回，再用同一提案重试。
  各记录保留最近 128 个请求回执。运行中策略读取失败时继续执行上一版。
  紧急收紧限额无法确认时先停流。
* 在线新增客户先提交限额，核实当前模型已生效后，再用 `access-propose` 和
  `access-apply` 为同一位置的客户发放密钥。已有客户收回密钥不要求限额文件可读。
  原有客户的已用额度随更新保留。公平队列需为每个客户保留排队位置，
  各客户的并发上限合计不能超过全局上限。
* 转回 v3 时去掉 `max_file_body_bytes`，各已有客户的 `max_body_bytes`
  必须与上一版文件限额相同。需要时先单独发布对齐后的 v4，再提交 v3。
* 停机时可连续提交。下一代先安装已提交策略，再恢复用量并开放业务。
  `usage-status` 的 `same_boot_exact` 表示与同次开机的紧邻前代回执核对成功。
  `conservative_new_window` 表示新窗口，`unknown` 表示无法确认。
  在用量、限额或凭据状态不明时，切勿手改版本或重建目录。
  回退使用能读取 v3 网关状态的配套程序和最新状态。
  详见[限额与重启验收](evidence/native-limits-20261224/README.md)。

## 源码版恢复资格核验

在本机源码构建上检查已通过发行验收的 v28 原生入口服务包。
从受信任的独立发行记录取得该包的完整清单 SHA-256。不要从待验目录
自行生成信任依据。使用服务所属用户、无符号链接的规范绝对目录。
核验期间保持包和原模型目录只读。命令无需 `--state`，无需加载模型。

```sh
"$q4t" service verify-profiles --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir"
```

核对通过时退出 0，返回 `q4t-profile-bindings-v1`。每份包单独运行一次。
`primary` 与 `light` 分别表示同一包内的两个容量档。随版回退包与上一次
登记的版本分别核对。注册表摘要 `registry_sha256` 与引擎验收决定中的
`capacity_qualification` 含义不同。失败时保留原登记，核对原发行摘要、
路径、文件权限和模型清单。不要直接修改包内证据。

源码版同时为两档生成模型参数并交给当前 `serve` 解析器检查。
客户策略文件和已声明的应用策略文件须为所属用户独占的普通文件，
单链接且不超过 64 KiB。客户策略还校验人数、摘要和公平排队容量。
v3、v4 还需匹配启动快照、可变标记、修订号与策略内容摘要。
其他应用策略核对声明与文件绑定，具体内容由对应引擎读取。
外置 SIP 配置只核对路径和摘要格式，文件可用性由 SIP 运行时检查。
未提供选择目录时，预检只模拟默认对象路径，不会创建目录。
[对照结果](evidence/native-managed-command-20261225/README.md)不包含启动参数或密钥。

当前入口读取两份服务与引擎清单、引擎验收与发行记录、相关程序及两个
业务记录。普通 JSON 上限 2 MiB，每份业务记录 8 MiB。归档历史最多
256 层，参与比较的元数据最多 64 层。主模型按下面的清单规则核对，
辅助模型只检查声明和预算。历史业务以经批准的原文件摘要为依据。
本命令不执行包内程序，不改写密钥或选择账本，不复判历史业务输出，
也不授予启动权限。新程序仍须独立取得适用的业务资格，启动前仍需
核对实际资产与现场。见[三份包的核对结果](evidence/native-profiles-20261224/README.md)。

停机交接时还可选查现有切换账本。使用本次实际登记的主包、独立核准的
摘要和登记时记录的服务 UUID。状态目录使用所属用户的规范绝对路径。
不要把 UUID、路径或文件内容写入公开工单。

```sh
"$q4t" service verify-profiles --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir" \
  --selection-state "$managed_state_dir" --service-id "$registered_service_id"
```

两项新增参数须一起提供。成功时增加 `selection`，包含格式、版本、已选档、
待切换标志、拟启动档及历史和回执数量。已提交的待切换意图会保留，拟启动档
可能与已选档不同。遇到写锁占用、未完成的磁盘事务、缺失的文件或身份不符时，
命令会拒绝读取。核验前即固定状态目录身份。核验时替换为同名的另一个有效目录也会失败，见[替换与恢复检查](evidence/native-profile-io-20261225/README.md)。应由原登记版本按恢复流程处置，保留原文件，不能自行重建。
该入口只持共享锁，不执行切换、写入或启动。见[新旧版交叉核验](evidence/native-selection-20261224/README.md)。

### 核对实际登记的默认程序

源码版可把主轻档资格、选择账本与默认程序一起核对。使用登记主包的
独立核准摘要、服务 UUID 和原模型目录。以下命令只读，适用于已完成
正式登记的 v28 包。单独验证保留包时去掉 `--deployment required`，
再按上文决定是否附加选择账本。

```sh
"$q4t" service verify-profiles --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir" \
  --selection-state "$managed_state_dir" --service-id "$registered_service_id" \
  --deployment required
```

成功时 `deployment` 给出稳定状态、部署代次、部署账本修订号、发行
修订号、当前代和引擎摘要。三个计数独立增长。核验默认链接、发布
目录归属、四份文件摘要与原验收结论。此检查不重新执行历史验收，
不发放启动许可，也不执行包中程序。遇到锁冲突、准备阶段未结束、
文件被替换或摘要不符时，保留当前安装，用原管理器核查发行事务。
不要手动改写账本或默认链接。见[设备核对记录](evidence/native-deployment-20261225/README.md)。

### 原生初始化与停机发布

源码版 C++ 命令可在独立目录建立一份进程模式 v28 安装，并在停机时选择已核准的
默认代。由服务账户使用同一套源码构建的管理程序。无需运行包内脚本。
启用外层监护后仍保持 `STOPPED`，首次运行需另行执行
[托管启动](#源码版托管前台运行)。当前设备 rev800 使用版本周期和检查点，
仍由配套管理器维护。请勿对该目录执行以下写操作。

先准备两个独立、规范绝对路径的目录。状态目录必须为空、属当前账户且权限为
0700，位于已核准包记录的仓库 `build/` 或 `.q4t-work/` 下。默认目录也应为空，
位于同一仓库的构建或工作目录中，仅允许所有者写入。将服务 UUID、每项操作独立的
请求 UUID、包清单和发行说明文件的核准 SHA-256 保存到交接记录。不能从待核验文件
自身取得信任依据。以下示例中 `q4t` 指向独立构建的管理程序。

先用核准包建立登记和客户、用量、容量及恢复账本。状态文件系统须支持
`O_TMPFILE` 和原子改名。命令需要包所绑定的 GPU 租约，开发验证按仓库规则
由独占驱动持锁并传入。

```sh
"$q4t" service managed-init --state "$managed_state_dir" \
  --service-id "$registered_service_id" --request-id "$init_id" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir"
```

首次发布须能验证初始化完成记录和未切换过的初始部署。v28 兼容包需保留原有
管理入口文件，源码版仅校验其字节，不启动解释器。若发布历史丢失，禁止改换
空目录重新发布。首次发布使用同一包、原清单摘要和发行修订号 0。后续升级把 `package_dir`、
`approved_manifest_sha256` 和 `release_file` 换成拟选版本。`expected_manifest` 仍为
当前版本的核准摘要，`publication_revision` 取自[默认程序核对](#核对实际登记的默认程序)
返回的 `deployment.publication_revision`。停机查询中的核心和外层修订号各自独立。
发行元数据及其指向的原验收决定必须与目标包、服务 UUID、状态路径和引擎完全一致。

```sh
"$q4t" service managed-publish --state "$managed_state_dir" \
  --service-id "$registered_service_id" --request-id "$publish_id" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir" --root "$default_dir" \
  --expected-manifest-sha256 "$expected_manifest" \
  --expected-revision "$publication_revision" \
  --release "$release_file" --release-sha256 "$approved_release_sha256"
```

成功回执包含 `revision`、`manifest_sha256` 和 `generation_sha256`。保存每代回执。
回退时使用仍在发行历史中的目标代、原包及其核准清单摘要。更新当前版本的预期值，
使用新的回退请求 UUID。回退只改变默认代，保留最新密钥撤销、限额、用量和恢复记录。
同批 rev796 主备可双向迁移。保留的 rev794 可迁往这一批，反向会丢失能力，禁止迁移。

```sh
"$q4t" service managed-rollback --state "$managed_state_dir" \
  --service-id "$registered_service_id" --request-id "$rollback_id" \
  --package "$retained_package" --manifest-sha256 "$retained_manifest" \
  --generation-sha256 "$retained_generation" --model-dir "$model_dir" \
  --root "$default_dir" --expected-manifest-sha256 "$expected_manifest" \
  --expected-revision "$publication_revision"
```

三项操作均不发起模型启动或停机。写入前需确认已停机且进程已收空。
写入中断、超时或回执不明时，保留原目录，用同一程序和原请求的全部参数重试。
`managed-replay` 用于运行账本，不代办发布。若提示身份冲突、标记缺失或版本周期
联动要求，保留现场，按原登记记录核查。不得删除日志、重建预算或手调默认链接。
每份安装最多保留 128 份发行意图、32 个代目录，回退按最近 16 次选择记录查找。
达到上限时核对[原生容量计划](#原生修复登记和设备部署)。使用限制和隔离实机结果见
[原生停机发布回执](evidence/native-managed-publication-20261227/README.md)。

### 源码版版本周期核验

对已登记版本恢复周期的 v28 或 v29 安装，以服务账户用相应管理程序核验。
从原交接记录取得服务身份、主包目录、清单摘要和模型目录。下面的命令只读，
无需 GPU 租约，不能授予启动权限。

```sh
"$q4t" service verify-versions --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir"
```

成功时核对 `cycle_id`、版本日志 `revision` 和包选择。这个修订号独立于核心、
外层和发布修订。rev800 使用本批核准的主备对，保留的 rev796 仍使用原主备对。按所属周期校验自动回退许可、
容量资格和原业务验收。没有登记周期的独立安装不使用本命令。

| 核验结果 | 处理 |
|---|---|
| `protected=true` | 本周期已终止。保留故障和预算，使用对应管理器登记核准的修复版本与新周期后才能再次启动。 |
| `pending=true` 且未受保护 | 回退机会已消耗。`selected` 仍为 `primary`，实际只允许启动 `launch_payload=fallback`。 |
| `selected=fallback` 且未受保护 | 备包已接管，后续仍用原控制根和周期标识启动备包。 |
| `fallback_consumed=false` | 核对主包容量归属，启动主包。 |

下方启动和续跑示例已带 `--version-cycle-id "$cycle_id"`。将核准记录中的周期 UUID
与本次 `verify-versions` 的 `cycle_id` 核对一致后再使用。前台、后台和独立资源组入口使用同一约束。每次仍要核对服务身份、
主备包、容量历史、回退凭据和启动预算。没有登记周期时不传此参数。遇到周期变化、
文件缺失或资格失败时保留现场。不能去掉参数重试。

运行中用 `managed-status` 查看 `version_recovery`。`state_available=false` 时
新启动需等待写入器恢复，已经确认的健康业务继续运行。写入器持锁时，离线核验
可能返回忙。监控缺失、资源不足、普通退出、已请求的终止和设备故障不消耗版本机会。
Guardian 对三类角色的 SIGILL、SIGABRT、SIGSEGV 核对代次与进程身份，检查故障前后
内存、租约、进程回收和 CUDA 探测。符合条件后持久化切换，迁移容量记录，再按原门槛
启动备包。写入接管结果前不接流。模型或控制器意外退出不能补造用量封账，下一代进程
遵守原有保守限额窗口。备包再次发生已核实的版本故障时，当前周期进入保护。
核心隔离始终优先。连续两代模型异常退出时，核心可能先隔离，版本日志此时可以没有
`terminal_fault`。同时核对核心隔离与版本保护，保留两份记录。查询、停止和离线清理
保留原接口。

#### 在已登记的控制根之间迁移

停机并确认清理后，向上面的 `managed-publish` 或 `managed-rollback` 命令同时追加
`--version-cycle-id "$source_cycle" --target-version-cycle-id "$target_cycle"`。
当前与目标均须是已登记、已核准的不同控制根。目标周期应为该包最近一次登记。
目标必须有已绑定的检查点或由后续登记保留的上一份结果。仅有初始登记不能恢复。
从当前控制根切到备包运行无需执行此命令。

迁移会保存 `root-version-transfer.json` 及两侧检查点，恢复目标的切换意图、
接管确认和终止保护，保持 `STOPPED`。有未封账用量时，仅在核准的跨周期迁移中，
核对用量所属代次、对应故障和进程已退出后才可原样保留。启动授权早于新用量窗口。
备包在开始新窗口前发生终止故障时，即使三类角色均已换代，旧用量仍属原模型。
系统会分别核对主包故障与切换时的代次、备包终止故障与当前角色代次，并确认接管尚未完成。
仍在运行、用量所属进程未退出、代次不符或缺少对应故障证据都会拒绝迁移。
重启仍按未知用量执行保守限额。
若写入被中断，用相同请求、修订与两个周期标识重试。不得删除检查点或手动重置选择。
实机验证使用独立状态目录，
未替换正式设备的登记程序。
详见[运行与迁移回执](evidence/native-version-loop-20261227/README.md)。

#### 独立托管包

从源码构建时可单独生成管理程序。它支持下文的 `managed-*`、`verify-*` 和
`qualify-release`，不承担 `serve` 或本机实例的 `init`。引擎原有入口保留。
此构建只需 C++、CUDA 探测器工具链、CMake、构建工具和网关 TLS 依赖。
仍需 OpenSSL 3 运行库和开发头，监控仍使用 NVML。准备干净的私有工作目录后执行

```sh
umask 077
control_work="$PWD/.q4t-work/managed-control"
mkdir -p "$control_work"
cmake -S cmake/native-control -B "$control_work/build" \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14 \
  -DCMAKE_CUDA_HOST_COMPILER=g++-14 -DQ4T_CUDA_ARCHITECTURES=110a
cmake --build "$control_work/build" --parallel 12
pack="$control_work/build/tools/q4t-control-pack"
kit="$control_work/new-kit"
"$pack" pack "$control_work/build/bin" "$kit"
```

`pack` 只接收本次构建的七个程序。输出位置及同名 `.partial` 均须不存在。
请将新包放在已有封包、默认发布和登记状态目录之外。封包完成前只写暂存目录，发生中断先保留现场，复核后选新目录。
将构建侧核验程序和返回的 `manifest_sha256` 单独归档，交接时从可信记录取得
`approved_control_sha256`。在服务账户下核验，核验成功后才使用管理命令。

```sh
"$pack" verify "$approved_control_sha256" "$kit" &&
  "$kit/bin/q4t" service --help
```

设备和资源管理程序涉及管理员权限。不得从服务账户可改写的目录提权运行。
正式部署仍须使用管理员独立核准和保护的入口。这个包仅含控制程序，
不含服务配置、SDK、引擎或模型。已有登记继续使用原配套管理器。
[实机范围](evidence/native-control-kit-20261227/README.md)限于新控制包配合旧版已核准载荷。

#### 原生引擎验收目录

源码版从同一次构建提取引擎和三个通话程序，用配套的 `q4t-engine-pack` 在新私有目录生成
`q4t-live-workers-v1` 清单。清单绑定四个可执行文件的完整字节。工具只做封装和复核，
不会自动签发业务资格、迁移许可或部署授权。它与独立托管包的核验器各自匹配自己的构建。

使用已配置的单配置 Release 构建，启用原生管理、TLS 和结构化输出。
当前完整构建还需 OpenSSL 和 GStreamer 开发文件，含 WebRTC。使用服务账号，
确保输入与输出均位于自己的私有工作目录中，避开原登记和所有既有包。

```bash
build_dir="$PWD/.q4t-work/dev-build"
engine_work=$(mktemp -d "$PWD/.q4t-work/engine-kit.XXXXXXXX")
cmake --build "$build_dir" --target q4t_engine_pack --parallel
cmake --install "$build_dir" --component q4t-engine-inputs \
  --prefix "$engine_work/inputs"
pack="$build_dir/tools/q4t-engine-pack"
"$pack" pack "$engine_work/inputs" "$engine_work/candidate"
```

把可信构建输出的 `manifest_sha256` 独立留存。复查时从该记录设置
`ENGINE_STAGE_SHA256`，核对完成后才使用 `candidate/engine` 内的四个程序。

```bash
"$pack" verify "$ENGINE_STAGE_SHA256" "$engine_work/candidate"
cmake --build "$build_dir" --target q4t_strict_engine_links
```

组件导出要求目录尚不存在。中断留下的 `.partial` 目录按现场保留，重试时使用新路径。
最后一条命令覆盖引擎和全部通话程序的直接链接，同时拒绝通话程序导入动态加载器。
[当前检查](evidence/native-sip-audio-20261227/README.md)拒绝信令的 OpenSSL、
WebRTC 的 GStreamer 和 SIP 媒体加载系统 Opus 所需的加载器。
这是面向零外部依赖目标的严格检查。保留检查结果。[首个正式版](ARCHITECTURE.md#生产依赖边界)
允许经核验的第三方 C/C++ 库，仍须核查实际插件、静态代码、动态加载和外部程序，
补齐主备两侧业务与恢复资格并完成综合发行。保留原登记。

#### 托管程序组装

上面两个步骤分别核准输入后，使用同一控制构建的封包器创建私有验收目录。
使用两份可信记录中的摘要，避免从待检查的文件自行批准。目标须为绝对路径，
不得已存在或位于任一输入包中。可单独重跑 `verify-images` 复核。

```bash
control_pack="$control_work/build/tools/q4t-control-pack"
target="$engine_work/managed-images"
"$control_pack" assemble "$approved_control_sha256" "$kit" \
  "$ENGINE_STAGE_SHA256" "$engine_work/candidate" "$target" &&
  "$control_pack" verify-images "$approved_control_sha256" "$kit" \
    "$ENGINE_STAGE_SHA256" "$engine_work/candidate" "$target"
```

`bin/` 下七个程序和 `engine/` 下四个程序由 `images.json` 绑定，回执应给出同一
`images_sha256` 且 `model_actions`、`deployment_authorized` 均为 `false`。
v29/v12 和 v30/v13 单独固定分发器和 Guardian，状态变更前核对实际执行文件，
只读查询和停机保留兼容入口。此目录没有业务资格或部署批准，不能交给登记命令。
[验证记录](evidence/native-bundle-20261227/README.md)包含新旧格式的拒绝条件。
保留原 v28 安装及配套控制程序，不能靠删除脚本或改写版本号迁移。

准备主备两套程序时，为两个角色各取一份独立核准的 `images.json` SHA-256
和对应的组装目录绝对路径。使用同一外置控制封包器复核。

```bash
"$control_pack" verify-pair \
  "$PRIMARY_IMAGES_SHA256" "$PRIMARY_IMAGES_DIR" \
  "$FALLBACK_IMAGES_SHA256" "$FALLBACK_IMAGES_DIR"
```

每个目录和其中的 `bin`、`engine` 都应为服务用户私有，父目录禁止组或其他用户写。
命令核对两个清单、22 个可执行文件和两次读取间的文件身份。七个管理程序和
三个 Live 程序须分别一致，两个引擎须不同。顺序由调用者提供的主备指纹决定，
不得从待验目录现算指纹作为批准依据。核对期间不要改动目录或其父目录。
成功回执为 `q4t-managed-image-pair-v1`。它不启动程序、不授予迁移或部署资格，
也不能替代实际主备业务测试与正式登记。

#### 生成原生容量记录

在已核准的两套程序完成常规、轻量业务后，使用**与这批程序匹配的外置封包器**。
`review` 中的 `baseline.json`、`capacity.json`、`lease.json` 和
`business/executions.json` 分别使用独立审核的四个 SHA-256。使用绝对路径。
`previous_primary` 和 `previous_fallback` 指向原 v28 主备包。两个
`images` 目录为组装得到的新程序。`business` 和 `lease` 保留同一轮原始观测、
SDK 与 Shell 回执及完整监控记录。保持所有输入不变，不从输入现场自批摘要。

```bash
"$control_pack" prepare-capacity "$baseline_sha" "$capacity_sha" "$lease_sha" \
  "$review" "$primary_images" "$fallback_images" \
  "$previous_primary" "$previous_fallback" "$business" "$lease" \
  "$executions_sha" "$out/capacity-evidence.json"
```

以上命令复核原有容量证据。为新权重签发时，将子命令改为
`prepare-capacity-v30`，其余参数顺序不变。审定的基线需包含
`qualification_model`，其中记录规范目录、内容摘要、文件清单和元数据摘要。
从独立内存账取得常规、轻量所需字节数并写入 `startup_required_bytes`。
每个容量、Live 和应用实例分别保留 `qualification-model.json` 和启动参数。
封包器核对唯一的 `--model-dir`、完整内容、实际用量和门槛。基线与实测不符，
或者任何一档未达准入条件，都须停止签发。原模型的测试不能替代新模型的业务证明。

输出使用包外的新文件名，父目录须归服务用户所有，文件系统支持匿名临时文件和
同目录硬链接。结果权限 0600，已有文件不覆盖。命令失败或返回摘要不符时，
保留现场并停止使用输出。核对[实测记录与复现条件](evidence/native-capacity-proof-20261228/README.md)。
这里的 `business_qualified` 与 `deployment_authorized` 均为 `false`。
记录只用于后续签封，不可直接传给登记、发布或启动命令。

#### 生成隔离的原生主备服务候选

按控制程序选择[最初双包输入](evidence/native-live-proof-20261228/README.md)
或[重新绑定的原生候选](evidence/native-control-rebind-20261228/README.md)。
两组的控制摘要、容量输入表、业务核对表及输出清单必须分别匹配。
从独立审核渠道取得审定的业务表 SHA-256，表中固定容量文件、程序组、
旧清单来源、两次独占监控记录及实机回执。不可在现场从待验输入自行签发审核值。
使用绝对路径，私有输出父目录归服务用户所有，`new_pair` 与同名附加
`.partial` 的路径必须均不存在。旧包和所有实机输入保持只读。

```bash
"$control_pack" stage-pair-v30 "$review_sha" "$business_review" "$capacity_evidence" \
  "$live_dir" "$application_dir" "$primary_images" "$fallback_images" \
  "$previous_primary" "$previous_fallback" "$new_pair"
```

源码封包器的 `stage-pair-v30` 生成 v30/v13，完整读取原业务证据绑定的模型，
保留主备程序、容量和模型内容约束。新签发的 v2 容量记录须与 v2 业务核对表
配对，核对 `qualification_model_sha256`。包内保存内容身份，物理目录和文件身份
由管理员另行核准。复现 v29/v12 仍使用原 `stage-pair`。
两种入口都需要与业务证据匹配的原 v28 输入。缺少原件或实际更换模型时，
不能将旧证据直接转换为新模型的发行资格。

工具校验两个 GPU 租约、四组角色与容量、实机参数和语音来源，并核对双向
合同。只有通过新包读取检查后才发布候选目录名。核对退出码和包外预期的
两份清单摘要。失败保留现场，禁止使用输出。结果包含客户策略和历史业务记录，
须保存在私有目录。`managed_service_accepted`、`deployment_authorized` 和
`model_actions` 皆为 `false`。托管验收、自动回退授权与实际设备登记单独执行。

候选的[运行依赖检查](evidence/native-runtime-audit-20261228/README.md)在独立目录使用
Ubuntu arm64 的 `gstreamer1.0-nice`。托管模型启动时重新构造进程环境。
启用 WebRTC 时需要在实际托管进程可发现的位置提供核验过的 ICE 插件。
仅在 SDK 进程设置插件目录不能保证服务可用。当前设备已安装经核对的 Ubuntu arm64 包
0.1.21-2build3。[托管短验](evidence/native-pair-recovery-20261228/README.md)覆盖主备默认发现、建连与关闭。
安装计划可用 `apt-get --simulate --no-install-recommends --no-remove install gstreamer1.0-nice:arm64`
查看。缺少该插件仍应允许核心聊天独立运行。

#### 原生修复登记和设备部署

这些操作由独立构建的 C++ 管理程序执行。生产命令自行取得包绑定的租约，
开发验证使用同一驱动传入的租约。设备当前为 v29 进程模式安装。
v29、v30 写入须使用目标包绑定的分发器。
未登记恢复周期时只允许同一清单的发布，首次发布后还须核验批准的发行摘要。
切换至不同原生清单或跨格式回退必须携带对应周期。
先停机并核对 `STOPPED`、清理完成和全部身份。保留主备包、旧管理器、
服务数据和完整恢复记录。保留的 rev796 原安装及其管理器供停机回退。
正式换版须另有配套双包资格和设备交接。以下写操作仅在对应安装获准后执行。

**确认目标。** 在核准记录中取得两个包、主备清单摘要、模型目录、
服务 UUID、状态和默认目录、发行说明及其 SHA-256。原始验收决定也须可用。
rev796 保留原主备的固定摘要。原生 v29 另需管理员核准。签发恢复周期不会为任意新程序授予发行资格。
发布修订取自 `deployment.publication_revision`，版本修订和来源周期来自
`verify-versions`。每次签发先保存新的请求 UUID，它同时是新周期 ID。

**只读核验。** 从上述记录分别取得两份发行文件的原路径和摘要。在独立构建中执行下列 v29 示例。
v30 在命令末尾追加 `--model-profile-config "$models"`，提供与新位置一致的完整配置，
见[部署记录](#托管主备的模型部署记录)。

```sh
"$q4t" service qualify-release \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir" --release "$primary_release" \
  --release-sha256 "$primary_release_sha256" --fallback-package "$fallback_dir" \
  --fallback-manifest-sha256 "$fallback_manifest" \
  --fallback-release "$fallback_release" \
  --fallback-release-sha256 "$fallback_release_sha256"
```

保留完整 JSON。`forward` 以首包为主，`reverse` 以次包为主。两份证明分别绑定
对应备包的发行文件和两包容量证据。更换发行记录的路径也会改变对应证明。
`pair_sha256` 标识本次有序对。逐向比对独立核准的清单、兼容和资格摘要。
`deployment_authorized` 始终为 `false`。命令不读取安装状态或签发恢复周期，
不会运行模型。输入、资格或独立核准不符时保留当前登记，先复核原始验收。

**准备原生核准文件。** 在上述只读命令末尾追加
`--prepare-approval none`，将完整标准输出另存于私有工作目录。
仅 v29 同一物理清单与原 rev796 主备停机交接时使用 `--prepare-approval rev796`。
v30 一般使用 `--prepare-approval none` 和独立安装。不能继承 rev796 的位置绑定资格。
从已退役的 rev798 一次性迁移时使用下述专用程序。
按实际主、备次序输入。输出改为 `q4t-native-release-approval-v1` 提案，
含原双向资格、两份发行文件摘要和明确允许的旧包清单摘要。该命令没有安装权限。
真实业务决定需与引擎提交、主备角色、包清单和容量证据一致。
隔离试验和模拟数据不能用于正式核准。

**从已退役的 rev798 停机迁移。** 仅在原主备、核准原件、服务状态和历史仍在，
旧模型目录已移除，且设备处于稳定的 rev798 主包登记时使用。先用新主备完成实际
业务和双向切换验收。对同一条 `qualify-release` 命令追加
`--model-profile-config "$models" --prepare-approval rev798`，取得
`q4t-native-release-approval-v2`。其中 `retired_rev798_sha256` 固定旧核准原文，
规划、移存和创建目标代之前同时核对旧主发行文件与原设备核准。
同一对清单在其他独立安装中的有效 v1 核准不能代替这份原文。

`stopped_v28` 为空。新主备的内容、主辅模型配置、实例位置和程序分别核准。
旧文件仍须保留。

由新主包的分发器执行 `managed-deployment-plan`。用新主包路径、清单和模型目录，
追加 `--retire-rev798 "$old_primary"`，其中 `old_primary` 为原登记的规范包路径。
当前周期与修订取自已核对的停机记录，保留状态、历史代次和发行原件。
同一参数只适用于本次 `managed-archive`、`managed-restore` 和 `managed-deploy`。
移存或还原另需本机计划摘要，不能复制演练环境的文件编号或计划。
登记时 `--expected-manifest-sha256` 仍指向原主包，备包必须属于新获批的同一对。
成功后以新周期核对 `verify-versions`、`managed-status`、发布指针和保存的旧周期。
若事务中断，保留原请求与日志，按原输入重放。禁止用新 UUID 覆盖未完成的事务。
旧路径只用于核对历史启动参数。旧包没有获得新权重的运行或自动回退资格。

设备管理员应独立核对原始业务、双向切换与恢复结果，核对两个发行文件和
`pair_sha256`，确认范围后在停机窗口安装。由管理员持有
`/etc/q4t/approvals/` 及父目录，属主 UID 0，组和其他用户不可写。
将同一份提案按两份清单各自的 64 位小写十六进制摘要命名为
`<清单摘要>.json`，分别安装为 UID 0 的普通文件，权限 `0444`，
保留原规范 JSON 和结尾换行。禁止软硬链接。两份独立副本逐字节一致后再登记。
保留所有仍需恢复的版本及其原核准。缺件、错配或权限变化时停止新授权，
检查旧登记并恢复经复核的原件。停止服务的入口保持可用。
[隔离验证范围](evidence/native-transition-20261228/README.md)中未安装设备核准。

**首次登记。** 在 `managed-init` 和首次 `managed-publish` 完成后，
仅对还没有版本周期的安装运行。`package_dir` 是已发布的当前主包。
使用独立安装自己的身份和记录。已有周期或历史缺失时禁止重建。

```sh
"$q4t" service managed-register --state "$managed_state_dir" \
  --service-id "$registered_service_id" --root "$default_dir" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir" --expected-revision "$publication_revision" \
  --request-id "$new_cycle" --fallback-package "$fallback_dir" \
  --fallback-manifest-sha256 "$fallback_manifest" \
  --fallback-release "$fallback_release" \
  --fallback-release-sha256 "$fallback_release_sha256"
```

**先接续旧周期写入。** 如停机前有完整的版本或容量暂存写入，在预检或部署前，
按下面的计划命令提供同一组当前身份和修订参数，将子命令改为
`managed-replay-version`。先核对原周期 UUID，再执行。它只完成已经暂存且符合原
状态转换的写入。自动容量迁移必须对应原周期已记账的切换及其唯一请求 ID。
成功后检查 `version_replayed`、`profile_replayed`，重新读取版本和容量修订。
没有暂存写入时两项均为假。遇到部分记录、异源写入或未完成的部署时保留现场，
用产生该记录的原事务继续。此命令不会补造切换、授权启动或代办部署。

**核对容量。** 已有周期时，以当前控制根运行只读计划。核对服务、周期、
`revision`、`version_revision`、`entries` 及 `plan_sha256`。
计划只核对当前安装与可移动的历史记录，目标资格在部署时另行核验。

```sh
"$q4t" service managed-deployment-plan --state "$managed_state_dir" \
  --service-id "$registered_service_id" --root "$default_dir" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir" --expected-revision "$publication_revision" \
  --version-cycle-id "$source_cycle"
```

空清单跳过归档。上限为 128 份发布意图、32 个程序代和 16+2 份版本登记。
每个满额目录组只列出一份可移出的记录。逐项核准并保存计划后，把上面命令的
`managed-deployment-plan` 改为 `managed-archive` 并追加
`--plan-sha256 "$approved_plan_sha256"`。原件须位于同一挂载点，跨挂载时写入前拒绝。原件移到
状态目录下的 `native-deployment-archive/<摘要>/`，不删除、不压缩，
只释放登记位置。当前代、回退历史、已有检查点和活动引用受保护。
没有安全位置或有未决写入时先核对原因。中断须先按原方向完成。
若决定取消，仍在同一发布和版本状态时可改用 `managed-restore`，
保留原参数与原计划摘要。发布后回退使用跨版本迁移。

**签发并部署。** 目标必须是未登记过的不同主程序。旧版修复沿用原控制根作为备包，
此时令 `fallback_dir` 和 `fallback_manifest` 对应原控制根。
从 rev796 切到已核准的 v29 时，两者须指向本批原生备包。旧控制根只作停机回退，
保留旧周期和检查点，禁止把旧包用作新程序的自动备包。
若目标已保留，按上节迁移，不能靠换 UUID 重获机会。`release_file` 和
`approved_release_sha256` 对应目标安装，备包凭据取自获准的回退记录。
用一次操作登记新周期、保留旧周期完整结果、迁移容量并发布新控制根。

```sh
"$q4t" service managed-deploy --state "$managed_state_dir" \
  --service-id "$registered_service_id" --root "$default_dir" \
  --request-id "$new_cycle" --version-cycle-id "$source_cycle" \
  --expected-revision "$publication_revision" \
  --expected-version-revision "$version_revision" \
  --expected-manifest-sha256 "$approved_manifest_sha256" \
  --package "$repair_dir" --manifest-sha256 "$repair_manifest" \
  --model-dir "$model_dir" --release "$release_file" \
  --release-sha256 "$approved_release_sha256" \
  --fallback-package "$fallback_dir" \
  --fallback-manifest-sha256 "$fallback_manifest" \
  --fallback-release "$fallback_release" \
  --fallback-release-sha256 "$fallback_release_sha256"
```

**核对交接。** 首次登记回执的 `revision` 是版本修订。部署回执分别给出
发布修订 `revision`、签发修订 `version_revision`、`cycle_id`、
`generation_sha256` 和 `manifest_sha256`。两项都保持 `STOPPED`。
改用目标身份重新核对实际默认程序、`verify-versions` 和 `managed-status`，
原有核心隔离、启动预算、密钥撤销、用量和限额继续有效。经单独授权再启动。
发生中断或回执丢失时使用原程序和完全相同的请求继续，保留
`native-deployment.pending` 和 `native-version-bootstrap.json`。
不要交叉使用旧管理器续写。详见[短验和回退记录](evidence/native-repair-20261227/README.md)。

### 原生查询与停止登记服务

已完成发布的 v28、v29 和 v30 安装可使用相应的 `q4t` 查询和停止。使用服务所属账户，
从核验过的交接记录取得以下四个值。包和服务目录都使用规范绝对路径。
本机 rev800 使用核准包的 `bin/q4t`。以下查询和停机也允许使用另行核验过的独立构建。
这两个命令不启动模型，不发送操作系统信号。保留原主备、数据和旧版依赖。
完成查询或停机后，其他 v29 和 v30 托管操作仍需使用目标包核准的分发器。

仅查询时执行以下命令。

```sh
"$q4t" service managed-status --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256"
```

确认要停止这份登记的服务时再执行以下命令。停机请求会改变持久运行意图。

```sh
"$q4t" service managed-stop --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256"
```

在线时，客户端核对本机控制端的用户、进程身份和实际持有的实例锁。
外层持有者还须持有运行锁。一个只观察另一棵进程树的外层服务不能代为停机。
身份、锁或登记不符时，使用登记版配套工具核实。命令只向原持有者发送
一次停止请求，发送后最多等约 55 秒确认退出。在线请求没有回复时不会再尝试
离线改写。离线写入要求原实例锁、原 v2 核心写端和稳定的登记。外层从未初始化
时直接检查核心。已初始化时必须核对完整外层记录，残缺状态不允许切换为直接管理。
停止命令可以完成原核心账本中有效的待提交事务，保留启动计次、保护和未清理的授权。

| 结果 | 如何处理 |
|---|---|
| `business_ready=true` | 已核对在线服务报告的业务就绪状态。查询成功本身不保证业务就绪。 |
| `INACTIVE` | 未检测到运行持有者，但运行意图仍是 RUNNING。按需明确停机或由登记版管理器恢复。 |
| `DRAINING` | 在线时 `reported_stop_durable` 表示对端自报，`stop_durable` 仍为假。退出后核对 `stop_durable` 和 `reconciliation_required`。有遗留授权时保留原状态并按登记版流程完成清理。 |
| `STOPPED` | 停止命令仅在 `stop_durable` 和 `cleanup_confirmed` 同为真时返回 0。 |
| `UNKNOWN` | 当前未能确认。返回非零，写入可能已完成。先重新查询，核对登记和进程，切勿清空账本或强杀进程。 |

[专项回执](evidence/native-managed-control-20261225/README.md)区分真实设备上的
只读查询和临时目录中的停机测试。下列前台运行命令会改变持久意图并实际启动模型。

### 源码版托管前台运行

适用于已发布、启用外层监护、使用进程模式且无需硬内存上限的 v28、v29 和 v30 安装。
设备默认 rev800 使用核准包内管理程序，不要拿开发副本替换。
同一目录中的 `q4t-guardian` 必须与 `q4t` 内固定的 SHA-256 一致，所有者为服务账户或 root，
且组和其他用户均无写权。独立测试可使用 0755 副本。正式包沿用原权限，禁止改动登记文件的模式。
禁止覆盖登记版中的单个程序。停机升级与回退见上节。
已选择独立资源组的运行须按[托管服务的独立资源组](#托管服务的独立资源组)启动。

先按上节查询。确认状态为 `STOPPED`、已完成清理、没有隔离或保护。
把返回的 `revision` 和 `outer_revision` 分别保存为下面两个修订变量。
[核对版本](#源码版版本周期核验)后，将匹配的周期 UUID 存入 `cycle_id`。
以下启动与续跑示例仅在原先没有登记过版本周期的安装中省略整个 `--version-cycle-id` 参数对。
从同一核准包取得只读模型目录和 GPU 锁绝对路径。开发验证时，整段驱动须按
[评估约定](EVALUATION.md)持有 GPU 租约，并将同一描述符传入。

```sh
"$q4t" service managed-run --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir" \
  --lease "$gpu_lease" --expected-revision "$core_revision" \
  --expected-outer-revision "$outer_revision" \
  --version-cycle-id "$cycle_id"
```

另开终端按上节查询和停止。进程保持前台运行，不输出一次性就绪回执。
仅在 `business_ready=true` 时接流。旧修订、错误包、不同的锁、遗留授权、
隔离或保护都会阻止激活。退出后重新核实停机与清理，切勿复用上一次启动参数。
若外层持有者消失，健康 Guardian 可继续服务，停止客户端可直连它。
缺少原进程树的回收证明时保留待清理记录，不能凭 PID 消失强行重新启动。

新启动须有有效的设备观察。运行中观察失联时，健康模型可在
`READY_DEGRADED` 继续服务，稍后只重试采集。确认设备故障触发持久隔离。
控制器按核准容量门槛另留 1 GiB 启动准备空间，模型仍独立检查分配预算。
外层按原账本的冷却和次数上限恢复，操作员停止优先。
若已扣账但创建 Guardian 或固定新子进程身份失败，原持有者先核实子进程回收和
各代次，再退役原记录。启动次数不会退还，后续须重新申请。
退役写锁暂时被占用时显示 `PROTECTED`，持有者继续受理停止请求。原写锁恢复后
按原预算继续，期间保留账本与服务锁。身份冲突或账本异常时须核对现场。
见[启动中断与写锁恢复](evidence/native-managed-dispatch-20261227/README.md)。
Guardian 已退出而其余进程仍在清理时，外层继续持锁并重试写入已受理的停止意图。
30 秒终止和 5 秒强制退出窗口用尽后，外层只等待回收确认，期间不启动下一代。
收到停止请求后以清理完成且持久状态为 `STOPPED` 的查询结果为准。实测范围见
[前台监护回执](evidence/native-managed-owner-20261227/README.md)。

### 源码版托管后台运行

没有 systemd 时可直接启动独立的监护进程。在上面的命令中，把 `managed-run`
改为 `managed-run --daemon`。只有明确要把已停机的服务设为运行时才使用此命令。
续跑已有的 `RUNNING` 意图时，用 `managed-resume --daemon`。
[独立资源组](#托管服务的独立资源组)仍使用同版 `q4t-resource-enter`，
把 `--daemon` 紧跟在操作名之后。其他身份、参数和租约要求与前台一致。

| 结果 | 含义与操作 |
|---|---|
| 退出 0，`startup_confirmed=true` | 收到本次监护进程报告的业务就绪。`state` 可为 `READY` 或 `READY_DEGRADED`。后续查询以 `managed-status` 为准。 |
| 退出非零且 `startup_receipt=UNKNOWN`，或未收到回执 | 启动未确认。不要自动重复提交或按回执中的 PID 发信号。先用同一份登记资料查询原服务，再决定是否停止或重试。 |

默认等候 360 秒。在 `--daemon` 后加 `--startup-timeout-ms 30000` 可将等候改为
30 秒。允许 1 至 600000 毫秒。该值只约束调用方等候回执的时间，不改变模型
启动时限或重试预算。等待进程退出不会撤销已授权的启动。新监护进程建立独立会话，
标准输入、输出和错误连接到 `/dev/null`。使用 `managed-status` 查询运行状态，
用 `managed-stop` 持久停机。此命令不设置开机自启，也无法越过宿主的会话清理策略。
见[后台服务验证](evidence/native-managed-daemon-20261227/README.md)。

### 请求进度与监控降级

托管控制器从同一模型进程的私有通道读取逐请求进度。就绪后缺少完整的新鲜采样时，
健康服务可继续接流，状态可能为 `READY_DEGRADED`。诊断原因
`progress_observation_unavailable` 与 `nvml_unavailable` 分开记录。
前者表示请求进度不足，后者表示设备采集不可用。两者都不单独授权模型重启。

控制器只对指定执行阶段判定超时。要同时满足该阶段的实际进度预算、请求截止时间
后的宽限期，并有至少两秒的连续新鲜观测。调度主循环使用单独的执行预算。
文件、网络、客户端等待均不能替代这些证据。确认后按 `EXECUTION_DEADLINE`
记账、关闭接流，在用量封存和模型退役后仍须经过 CUDA 探测及正常启动准入。
该原因不代表已确认设备硬件失效。

同一代模型就绪满十分钟，且就绪后首次完整采样以来有新增的成功请求时，
控制器才可申请关闭历史故障。启动自检不计，重启预算保留。
如果恢复账本在申请前冻结，或在途写入无法确认，监护进程冻结新的恢复授权。
现有健康模型仍可接流，状态显示 `READY_DEGRADED`。同一代不重复提交这次申请，
也不据此判定旧故障已清除。运维人员需核对原账本和持久意图后再恢复授权。
控制连接或身份校验失败仍按原有保护处理。详见
[协议及故障注入回执](evidence/native-managed-progress-20261227/README.md)。

## 源码版托管续跑

适用于上述进程模式的 v28 和 v29 安装。先执行 `managed-status`。已有人持有时仅按原入口查询、
停止或等待。停止中 `PROTECTED` 表示清理受阻，`DRAINING` 表示正在排空。
两者都不能据此确认已经停机。无持有者时记录本次查询的 `revision`、`outer_revision`，
分别作为下文的 `core_revision`、`outer_revision`。任何未确认的结果都先重新查询。

若上次事务在改名前中断，只读查询会返回 `UNKNOWN`。先确认原服务已离线、安装身份
无误且没有其他管理操作，再执行下列命令。它只完成已经暂存并可核验的账本写入，
不发起新的角色退役、启动或状态迁移。若上次暂存了停止意图，重放后应以停止为准。
该命令不依赖尚不可读取的修订号。完成后重新查询。若仍无法确认，保留原始账本，
不可手动删除 pending 文件或猜测修订号。

```sh
"$q4t" service managed-replay --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256"
```

若只需处理上次开机遗留的尝试，用下面的离线命令。它不申请 GPU，不发进程信号，
不改变期望状态。先写入待清理角色的精确凭据，再按模型、控制器、网关的顺序退役。
中断后重新查询并用新修订继续。核实 `reconciliation_required=false`。
若已人工停止，还须确认 `stop_durable=true` 和 `cleanup_confirmed=true`。

```sh
"$q4t" service managed-reconcile --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" \
  --expected-revision "$core_revision" --expected-outer-revision "$outer_revision"
```

若状态为 `INACTIVE` 且原意图为 `RUNNING`，可以直接续跑。它会先完成相同的清理，
再经过正常的冷却、租约和准入检查。需要启用外层监护并解除所有既有保护。
手动停机后，续跑无法改变 `STOPPED`。需要重新启动时，按上一节执行明确的启动操作。
本命令保持前台运行，未安装开机任务。先[复核版本周期](#源码版版本周期核验)及当前两份修订。

```sh
"$q4t" service managed-resume --state "$managed_state_dir" \
  --service-id "$registered_service_id" --package "$package_dir" \
  --manifest-sha256 "$approved_manifest_sha256" --model-dir "$model_dir" \
  --lease "$gpu_lease" --expected-revision "$core_revision" \
  --expected-outer-revision "$outer_revision" \
  --version-cycle-id "$cycle_id"
```

无资源组且同次开机丢失持有者时，无法仅凭进程消失核实未退役记录。
身份冲突、角色来源不明时也须保留现场。不得删除待清理记录或重置预算。
已有绑定的尝试须经[托管资源组入口](#托管服务的独立资源组)核对。
[验证及限制](evidence/native-managed-resume-20261227/README.md)使用隔离历史记录，
未对宿主执行重启。

## 源码版托管密钥核验

在交接时用服务所属账户执行新编译的 `q4t`。从已核实的登记记录取得状态目录的
规范绝对路径和服务 UUID。

```sh
"$q4t" service verify-access --state "$managed_state_dir" \
  --service-id "$registered_service_id"
```

命令只读 v28 的 `client-access`。成功返回 `q4t-managed-access-v1`。
将 `revision` 和 `sha256` 与持久化回执核对。`clients` 包括当前没有可用密钥的
客户，后者单独计入 `revoked_clients`。`active_keys` 统计当前密钥，
`history_keys` 统计保留归属的全部密钥。输出不含客户名、密钥或逐键摘要。

锁忙、身份不符、文件损坏或存在待恢复写入时，命令非零退出。保留原文件，
由配套管理器恢复后再查。上线时另查网关已采纳的修订和摘要。禁止从初始配置
重新制表，防止复活已撤销的密钥。rev796 继续使用该版管理器进行在线操作。
[管理库验收](evidence/native-managed-access-20261225/README.md)使用真实网关和隔离后端。
[原生托管网关角色](evidence/native-gateway-role-20261225/README.md)已在隔离的兼容 Guardian
下完成逐请求授权与两代网关恢复。该角色只供监管进程调用。登记服务继续按原入口启动，
请勿手动运行内部角色或替换单个二进制文件。

## 源码版托管限额核验

停机交接时，用服务所属账户运行新编译的 `q4t`。从登记记录取得状态目录的
规范绝对路径和服务 UUID。该命令只读 v28 的 `client-limits` 账本。

```sh
"$q4t" service verify-limits --state "$managed_state_dir" \
  --service-id "$registered_service_id"
```

成功返回 `q4t-managed-limits-v1`。用 `revision` 和 `sha256` 与最近的
持久化回执核对。摘要覆盖客户策略的语义，不含临时凭据。`clients` 表示
客户总数，`quota_clients` 统计已启用请求或令牌分钟限额的客户数。
输出还包括策略格式 `policy_version` 与公平排队开关 `fair_queue`。

写锁忙、存在待提交事务、账本缺失或身份不符时，命令非零退出。保留原文件，
先由配套管理器完成恢复再查。不要用发行包的初始策略覆盖当前策略。
该结果不能证明模型已经采纳限额。分钟用量另用下节的命令核对。
从 v4 转至 v3 时保留对齐提案和首次 v3 提案。再次调额后，单凭最新策略与
摘要无法恢复旧版本全文。新管理库需要重放时按实际修订号比对原回执；
所需回执已超出最近 128 笔时保持等待。初次建账中断且缺少正式记录时，请交由原管理器恢复。
[联动测试](evidence/native-managed-limits-20261225/README.md)在隔离目录完成，
rev796 的启动和在线调额仍使用该版管理器。

## 源码版托管用量核验

用服务所属账户和交接记录中的状态目录、服务 UUID 核对 v28 用量账本。
建议在停机交接时运行。该命令不需要 GPU，不写入或修复现场。

```sh
"$q4t" service verify-usage --state "$managed_state_dir" \
  --service-id "$registered_service_id"
```

成功时返回 `q4t-managed-usage-v1`、修订号、模型代次、阶段、策略摘要和
封存标记。`empty` 表示尚无启用记录，`active` 表示本代已登记，`sealed`
表示本代用量已封存。只有同次开机、连续代次且原持有者已封存时，
才具备精确恢复分钟窗口的条件。账本状态不能证明模型或网关已经就绪。

缺失、身份不符、写锁占用或存在待提交记录时退出非零。保留标记与原目录，
交由原管理器完成恢复后复查。不要清空、复制覆盖或手工提升修订号。
[隔离验证](evidence/native-managed-usage-20261225/README.md)包含新旧写端交替和批处理用量。

## 源码版托管重启账本核验

用新构建的 `q4t` 核对停机中的托管状态。使用服务所属账户、无符号链接的
规范绝对目录和登记时留存的服务 UUID。该命令不接受本机独立服务的账本。

```sh
"$q4t" service verify-recovery --state "$managed_state_dir" \
  --service-id "$registered_service_id"
```

成功时退出 0，返回 `q4t-recovery-v1` 账本版本、格式标志、意图、隔离原因、
故障记录数和各角色的代号、授权占用及保留的重试次数。保留次数不能直接换算
成剩余预算，核验不会推进逻辑时钟。授权占用不证明进程存活，空闲也不授予启动权限。
遇到写锁占用、未完成事务、身份或摘要不符时拒绝读取。保留原始状态，
按登记版流程恢复，切勿清空预算或删除待提交文件。

[私有写端](evidence/native-managed-ledger-20261225/README.md)已在隔离副本验证。
此命令仅持共享锁，不接管登记服务，不能用来启动、退役或解除隔离。

已有完整外层监护登记时，可以同时要求核对两份账本。仍使用停机交接窗口，
不需要设备权限。

```sh
"$q4t" service verify-recovery --state "$managed_state_dir" \
  --service-id "$registered_service_id" --outer required
```

`outer.enabled` 表示外层监护已启用。即使为真，核心 `desired` 仍可为
`STOPPED`。核对命令本身不会启动任何进程或授权使用设备。
`charged_total` 为累计计次，`recent_starts` 为账本上次提交时保留的记录数。
`protected` 和 `unresolved_attempt` 分别表示保护已锁定和启动记录尚未清理。
缺少完整初始化、核心 v2 格式标志或记录互斥锁时，联合核验失败。
不能降为单查核心后宣称外层已通过。见[外层恢复记录](evidence/native-outer-20261225/README.md)。

## 独立资源组管理

源码构建可以单独生成 C++ 程序 `q4t-resource-control`。仅用于尚未关联
设备权限的 cgroup v2 资源组。已关联设备的安装仍由配套管理器负责。
程序不接受 PID、不启动模型、不发送信号，也不授权使用 GPU。
内存控制器的限制不能当作 Thor 物理内存上限。

```sh
cmake --build .q4t-work/dev-build --target q4t_resource_control
.q4t-work/dev-build/q4t-resource-control --help
```

由管理员核对程序和来源，在受保护的位置部署，勿设置 setuid。以下命令由
root 直接执行。`control` 指向管理员核验过的程序，`resource_dir` 是新安装
的 UTF-8 绝对路径。完整绑定转义后须能在 8192 字节内表示，预留内核
标识和版本号宽度。父目录归 root 所有且其他用户和组不可写。宿主根控制组须已
启用 memory 与 pids。用已核准的服务 UUID、非零运行用户与组及服务预算。
高水位和上限均按 MiB 计，要求 32 ≤ 高水位 ≤ 上限 ≤ 131072，任务数
8 至 4096。外层监护组固定为 384 / 512 MiB 和 64 个任务。两组都禁用
交换并启用组内 OOM 处理。

```sh
"$control" init --directory "$resource_dir" --service-id "$registered_service_id" \
  --runtime-uid "$runtime_uid" --runtime-gid "$runtime_gid" \
  --memory-high-mib "$high_mib" --memory-max-mib "$max_mib" --tasks-max "$tasks"
"$control" status --directory "$resource_dir" --service-id "$registered_service_id"
```

其余操作用相同的目录和服务 UUID 替换上例中的 `status`。核对私有记录、
公开记录及下节运行用户的核验结果。只有 `ready` 且内核核验通过时才具备
资源组条件。运行进程进入仍须单独授权。

* 首次私有记录落盘之前中断，按原参数重试 `init`。有私有记录后用
  `init-resume` 续建或修复公开副本。已发布的私有记录丢失时停止操作。
* 主机真正重启且旧组已消失后，用 `renew` 更新内核身份。同次启动内
  资源组丢失需调查，不能原地重建。
* 退役时用 `remove` 先撤销新准入。仍有进程时命令失败，已有进程继续运行。
  由服务所有者正常停机，再重试 `remove`。确认两组均空且身份匹配后才删除，
  原安装记录保留。新安装使用新的目录。

见[实机互读及中断恢复记录](evidence/native-resource-admin-20261225/README.md)。

## 源码版资源组核验

已有 v2 资源组安装时，使用安装记录指定的运行用户和组核对公开记录。
`resource_dir` 是管理员提供的规范绝对目录，`registered_service_id` 是
独立核对过的服务 UUID。命令不需要模型或 GPU。安装目录和父目录应由
root 所有，其他用户和组不得有写权限。

```sh
"$q4t" service verify-resources --resource-directory "$resource_dir" \
  --service-id "$registered_service_id"
```

成功返回 `q4t-resource-verification-v1`。核对 `binding_sha256`、版本、
`outer_empty` 和 `service_empty`，以及 `high_bytes`、`max_bytes`、
`pids_max`。空闲标志仅代表读取时的内核状态。该命令没有启动或清理授权。
无法核实身份、控制器、权限或限额时保留当前登记，联系安装管理员核对。

仅在已进入该安装的 `service` 叶子的受控采集进程内，才能提供独立批准的
完整绑定摘要来读取实时样本。请勿在执行时直接信任待核验目录生成的摘要。

```sh
"$q4t" service verify-resources --resource-directory "$resource_dir" \
  --service-id "$registered_service_id" \
  --sample-binding-sha256 "$approved_resource_binding_sha256"
```

样本沿用 `q4t-native-resource-memory-v1`，时间来自单调时钟，两秒后失效。
主机物理内存与服务组用量分别判断。采集失败表示观测未知，不能据此停止
健康服务。命令在独立进程中采集，
同一用户和服务只保留一个采集进程。两秒未完成则请求结束该进程，
额外轮询清理最多 200 毫秒。调度延迟可能增加实际耗时。内核读取仍未
退出时占位不会释放。遇到占用或超时请稍后再查，不要自行清理其他进程。
当前入口只读，尚未接入生产控制器自动轮询。见[有界采集](evidence/native-sampling-20261225/README.md)。
关联设备的安装与进程进入仍使用配套管理流程。见[设备核对记录](evidence/native-resource-20261225/README.md)。

## 托管服务的独立资源组

适用于使用进程模式的已发布 v28 包、已启用外层监护、未与设备关联的
[独立 v2 安装](#独立资源组管理)。安装使用同一个服务 UUID、运行用户和组。
使用受保护目录内同一构建的 `q4t-resource-enter`、`q4t` 和 `q4t-guardian`。
先按[托管前台运行](#源码版托管前台运行)核对停机状态、主备身份、租约和两份修订，
按资源组安装记录核验并固定完整绑定摘要。核对版本周期，未登记周期的独立安装省略周期参数对。管理员以 root 启动配套入口。

```sh
"$entry" managed-run --state "$managed_state_dir" --directory "$resource_dir" \
  --service-id "$registered_service_id" --binding-sha256 "$approved_resource_binding_sha256" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --model-dir "$model_dir" --lease "$gpu_lease" \
  --expected-revision "$core_revision" --expected-outer-revision "$outer_revision" \
  --version-cycle-id "$cycle_id"
```

已有 `RUNNING` 意图时，用 `managed-resume` 替换
`managed-run` 并提供最新修订。入口进入 `outer` 后永久降权。只有通过原账本、
父子身份和绑定核验的 Guardian 才能自行进入 `service`，随后启动业务进程。
每次启动准备时还会固定已批准的公开记录。即使资源采样仍然新鲜，在最终放行前
检测到同内容换发或撤销也会拒绝这次启动。绑定按本次调度记录，后续需要资源组时仍须经配套入口，勿改用进程模式绕过限制。
使用原运行身份执行 `managed-status` 和 `managed-stop`。若资源安装在运行时撤销，
健康业务保持可用，观测显示 `resource_observation_unavailable`，新准入受阻。
核实持久停止、两组为空后才可移除资源组。此流程没有授予设备独享或保证
物理内存上限。见[实机回执](evidence/native-managed-domain-20261227/README.md)。

若原持有者意外退出，先核实两份账本修订、原包身份与资源安装。只需离线处理
未退役记录时，由管理员执行以下命令。命令不使用模型目录或 GPU 锁，不发送信号。

```sh
"$entry" managed-reconcile --state "$managed_state_dir" --directory "$resource_dir" \
  --service-id "$registered_service_id" --binding-sha256 "$approved_resource_binding_sha256" \
  --package "$package_dir" --manifest-sha256 "$approved_manifest_sha256" \
  --expected-revision "$core_revision" --expected-outer-revision "$outer_revision"
```

同次开机必须使用当次调度的完整绑定，内核须显示原服务组为空，全部已知原进程
身份须已退出。跨开机先按安装流程 `renew`，提供新核准的绑定，核对续期关系并
按旧票据完成退役。`previous_boot` 区分是否处理了上次开机的尝试，`retired`
为本次退役的核心角色数。清理本身保留停机决定、隔离、尝试次数和冷却。
中断后重新查询两份修订。已有可恢复的 `RUNNING` 意图时也可直接使用上面的
`managed-resume`，入口先执行同等核验，再按预算申请下一次调度。
服务组仍有成员、原持有者仍存活或安装关系无法确认时，保留原记录和现场。
不要清空资源组、替换绑定或手动修改账本。见[恢复回执](evidence/native-managed-reclaim-20261227/README.md)。

## 绑定资源组并启动

只用于新建的本机服务和[独立资源组](#独立资源组管理)。原来未绑定的实例
保留原有入口，登记版继续使用配套管理器。设备隔离授权、外层托管重建和
自动主轻档切换仍须另行接入。

管理员执行以下构建时使用普通构建账号。核对程序来源和摘要后，将同次
构建的 `q4t`、`q4t-guardian`、`q4t-resource-enter` 部署在同一受保护目录。
启用网关时也保留同版网关和配置。禁止 setuid。升级和回退须保留各自的
配套入口，按所选版本指定绝对路径。入口程序在构建时固定引擎的 SHA-256。

```sh
cmake --build .q4t-work/dev-build --target q4t_resource_enter q4t_resource_control
```

安装时为新服务分配独立的服务 UUID，记录运行用户和组、目录、预算及审批
结果。核对公开记录和内核后由管理员确认完整绑定摘要。用该运行用户执行
初始化，沿用本机共享 GPU 租约文件，模型和状态目录保持分离。

```sh
"$q4t" service init --state "$state" --model-dir "$model_dir" --port "$port" \
  --lease "$lease" --resource-directory "$resource_dir" \
  --service-id "$registered_service_id" \
  --resource-binding-sha256 "$approved_resource_binding_sha256"
"$q4t" service version-status --state "$state"
```

核对 `initial_resource_sha256`。管理员用 root 运行配套入口，先检查，再
选择前台运行或后台启动。以下示例为前台运行。生产环境后台运行时，将
第二条命令中的 `run` 改为 `start`。开发阶段仍由测试驱动全程持有独占租约。

```sh
"$entry" check --state "$state" --directory "$resource_dir" \
  --service-id "$registered_service_id" --binding-sha256 "$approved_resource_binding_sha256"
"$entry" run --state "$state" --directory "$resource_dir" \
  --service-id "$registered_service_id" --binding-sha256 "$approved_resource_binding_sha256"
```

入口只移动自身。它在管理员锁内进入外层组，永久降到安装记录中的
用户和组，只保留该用户已有的 video、render 补充组。随后进入服务组，
核对并执行同版引擎。进程树继承服务组，启动授权和 GPU 租约仍各自核对。
主机重启后先完成 `renew` 并重新核准新摘要。只允许同目录、同安装身份、
同运行身份和同策略的后续版本。历史初始绑定保持不变。

状态和停止仍由原运行用户在原目录执行。不同目录即使复用了相同的服务
UUID，也不能接管正在运行的实例。撤销新准入后，已有模型可以继续服务。
重新加载模型前须重新核验准入。若停机或清理不能确认，保留记录并检查
实际进程和两组成员，切勿强删或创建同名替代组。

```sh
"$q4t" service status --state "$state"
"$q4t" service stop --state "$state"
```

见[准入与实际 HTTP 回执](evidence/native-resource-entry-20261225/README.md)。

## 停机迁移相同模型

以下针对新源码。本机自监护的选择和登记主备的核准分开管理。
**只迁移同一套内容。** 切换 SSD-Stream 和标准 NVFP4、重分片或更新分词器都需新资格。
不要改写原签发件、清空恢复账本或用链接模拟旧目录。保留原件直至迁移核验通过。

本机实例先用 `service stop` 确认 `stop_durable` 与 `cleanup_confirmed`，
核对 `status` 中的 `STOPPED`，保留活动和上一版程序。按[本机示例](../README.zh-CN.md#从源码运行本机监护服务)
设置变量。用 `version-status` 记录 `selection`、两个程序摘要和 `model_content`。
由当前选定引擎执行以下命令。新目录使用无符号链接的绝对路径。

```bash
"$q4t" service version-status --state "$state"
"$q4t" service rebind-model --state "$state" --expected-selection "$selection" --model-dir "$new_model"
"$q4t" service check --state "$state"
"$q4t" service version-status --state "$state"
```

首次 `init` 会将完整内容身份写入私有状态目录的 `model-content.json`。
若仅有旧 `model_inventory`，首次迁移须从已核对的原位置完整读取，也可先对原位置执行一次
`rebind-model`。仅固定 `config.json` 的旧状态需另外建实例。
新位置将完整重读。仅迁移辅助模型时仍须提供当前主目录，可追加
`--model-profile-config "$models"`，只允许更改已配置的目录。
迁移同时持有实例锁与写锁，拒绝未销账的运行授权和过期选择。同一次原子替换更新
本机活动与前一版本的模型位置。服务 ID、程序摘要、内容身份、隔离和故障预算保持不变。
每次提交都刷新防重放的 `selection`，即便回迁原位置也不能再用旧值。
如有中断，先重读选择与账本再判断结果。回迁时用最新选择和原目录重复上面流程。
程序 `rollback` 沿用迁移后的位置。不要直接回写历史选择文件。

## 托管主备的模型部署记录

仅适用于新源码的 v30 服务包与 v13 引擎。原 v28/v29 核准和 rev798 不接受位置覆盖。
程序双向资格与 `/etc/q4t/approvals/` 的独立核准继续生效。
模型内容、已核准的辅助模型和限额仍受包约束。服务账户不能为自己核准新位置。

1. 停止登记服务，确认持久停机、清理完成、无运行授权且没有其他维护操作，保留原记录与只读副本。
   使用登记的规范绝对状态目录 `state` 和新模型目录 `new_model`。
   按[模型配置](#源码版模型配置)准备私有 `models` 文件，包含全部五个顶层辅助模型、
   已核准的嵌套项、限额和别名。保持目录隔离，文件在核验及运行期间不得改写。
2. 从可信构建运行下列提案命令，将标准输出原样保存到私有新文件。
   它会完整读取主权重，不改安装。独立复算主模型身份可用
   `service model-identity --model-dir "$new_model"`。

```bash
"$q4t" service model-binding --state "$state" --model-dir "$new_model" --model-profile-config "$models"
```

3. 管理员从可信程序和上述位置独立复核提案，比较两包的 `model_assets`、
   `model_content_sha256`、部署的 `content` 与辅助配置。确认 `state_sha256`
   是状态绝对路径字节的 SHA-256（无换行）。首次安装或迁移均由管理员在停机期间
   原子安装 `/etc/q4t/models/<state_sha256>.json`。上级目录须归 root，
   组与其他人不可写，不得含符号链接。文件归 root，普通单链接、权限 `0444`，
   最大 64 KiB。原样保留规范 JSON 与结尾换行。不得直接信任服务账户提供的摘要。
4. 离线 `verify-profiles` 与 `qualify-release` 用新位置并追加
   `--model-profile-config "$models"`。已登记的 `verify-profiles --selection-state`
   以及 `verify-versions`、`managed-run` 按原命令提供新 `--model-dir`，
   使用管理员记录，不传配置覆盖。核对发布、恢复周期和故障记账不变，再按授权启动。
   服务组合包内租约和对象存储设置，检查它们与主模型及各嵌套辅助目录的隔离。
   状态与模型目录不可互相包含。每代模型、暂缓后的每次重试和子进程放行前均复核核准记录、
   原文件清单及辅助路径，运行期查询和停机不依赖模型盘。
   若失败保持停机，原文件身份仍匹配时恢复原核准记录，
   原件若已重建则需重新完整核验。模型内容变化需重新验收，不能只替换部署记录。

## 源码版模型配置

用新版 `service init` 新建本机实例时，状态目录和租约文件须在主模型和
可选模型目录之外。对象目录和模型目录不能互相包含。按路径组件核对，
不访问对象盘。部署者还需避免用绑定挂载把同一目录映射到两个位置。
`service version-status` 的 `model_inventory` 展示初始化时固定的两组数量与
SHA-256 摘要。用 `service check` 核对当前文件。原本机状态的该字段为 `null`，
升级时沿用原有的 `config.json` 校验，不把当前目录自动当作已验版本。

* 顶层 JSON 内容包括必需的 `config.json`、`tokenizer.json`、
  `tokenizer_config.json`，合计上限 512 MiB。
* 递归核对 `.json`、`.bin`、`.safetensors`、`.tiktoken` 和 `.txt` 的相对名称、
  设备、inode、大小、修改和状态变更时间。启动时抽读文件首尾，初始化与迁移时完整读取。
  必须包含权重及独立 `ple/` 资产或索引和内嵌 PLE 表。
  最多 256 份非空普通文件，遍历上限 8,192 个目录项、
  32 层子目录，拒绝符号链接。复制或重建相同内容也可能改变身份。

新增、丢失或替换受控文件会阻止启动、升级与回退。运行中可用 `status` 查询，
也可用 `stop` 停机。不要手改状态摘要或覆盖旧目录。切换到不同内容时先准备经核验的
独立目录与独立状态，保留原程序、状态和模型供回退。新格式不可交给旧读端。
可选模型仍按下述配置单独核对。详见[实机证据](evidence/native-assets-20261224/README.md)。

初始化新实例时，按[首页示例](../README.zh-CN.md#从源码运行本机监护服务)
加上 `--model-profile-config FILE`。使用不超过 16 KiB 的普通 JSON 文件，
不可为符号链接。状态目录应保持私有，导入后可移走输入文件。省略此项的旧实例
继续使用原启动参数。该选项与容量、客户策略、网关、应用存储配置可组合。

* `version` 固定为 1。至少填写一项模型设置。`model_names` 包含 Chat 的
  `name` 和 `aliases` 数组，省略时使用 `qwen3.8-flash-next` 且无别名。
  主名称和别名不能以 `--` 开头，也不能与已启用的公开辅助模型名冲突。
* 可选的顶层模型为 `native_embedding`、`native_asr`、`native_tts`、
  `native_tts_base` 和 `native_tts_design`。每项用 `directory` 指向独立
  的绝对目录，最多 4096 字节，禁止根目录、空分量、末尾斜线、`.` 和 `..`。
  [模型配置实现](../src/service/native_models.cpp)会补齐固定模型、版本及权重摘要。
  自带身份时必须完整且与当前程序内置值一致。允许设置限额的模型可以省略整个
  `limits` 使用默认值。显式指定时必须提供所有字段，可参照
  [已验配置](evidence/native-models-20261224/business.json)的 `configured.model_profile`
  并为每个模型补上本机路径。服务会用引擎的资源规划函数核对请求上限与工作区
  的组合。预算过小时初始化即失败。请调整请求上限或预留足够的工作区后重新初始化。
* `native_asr` 内可以增加 `alignment`、`vad`、`speaker`、`separator`。
  说话人模型需要 VAD，以及对齐或 Base 模型。分离还需说话人和对齐模型。
  三种合成模型共用同一组限额。VoiceDesign 还需要 Base。
* `service version-status` 返回隐藏目录的 `model_profile`。启动前后分别检查
  许可摘要及引擎报告的配置。明确不一致时以 `model_profile_mismatch` 隔离。
  运行中可选模型损坏会影响相关请求。检查运维口 `/v1/config` 的
  `native_*_health`，用实际请求验证所需模型。目录选择不会复制权重。
* 选用多个模型会提高冷启动内存估算。未就绪期间遇到引擎明确拒绝时，
  `service status` 的 `controller_health.reason` 可见
  `startup_memory_insufficient`。经校验的需求按 MiB 向上取整并提高
  `model_launch_floor_mib`。若仍不足会报告 `startup_memory_floor`。
  先释放可安全回收的资源。不要删除账本或绕过预留检查。
  门槛在当前 Guardian 内有效，重启预算和退避到期时间保存在账本中。

升级及回退需选择能识别 `q4t-local-models-v1` 的配套程序。
原始配置、模型目录及旧登记数据均应保留。见[验收记录](evidence/native-models-20261224/README.md)。

## 源码版应用对象存储

对新实例，在 `service init` 添加 `--application-state-config FILE`。
按[初始化示例](../README.zh-CN.md#从源码运行本机监护服务)准备独立的
`q4t-objects-v1` JSON 文件。只接受不超过 16 KiB 的普通文件，拒绝重复键、
未定义字段及文件自身为符号链接的情况。配置固定在私有状态中，原文件可以移除。

* `directory` 为空时使用新实例的 `application-objects` 子目录。也可以填写最长
  4096 字节的绝对目录，不能为根目录，也不能有 `.`、`..` 路径分量。
  对象工作进程拒绝符号链接，要求目录归当前用户且权限为 0700。
  未指定配置文件时继续沿用本机实例的 `$state/.local/state/q4t/objects`。
* 单对象限额为 1 至 32 MiB，单客户和全局字节限额依次不减，全局最多
  1048576 MiB。每客户对象数至少为 1，不超过总数，总数最多 100000。
  单次读写超时范围为 1 至 30000 毫秒。`live_recordings` 可选，默认为
  `false`。这项开关不提供实时媒体传输程序。
* 用 `service version-status` 查看不含目录值的 `application_state`。控制器在
  开放业务前核对每代程序的存储配置。不一致时记录 `application_state_mismatch`
  并隔离。配置一致后，即使对象目录无法访问，正常 Chat 仍可继续，
  需要存储的请求按原规则返回错误。就绪状态不代表存储可用。

保持原服务停流和数据备份，确认所选路径及客户身份后再操作已有存储。
禁止两个服务共用可写目录。当前命令不搬迁数据、不接管已登记的实例。
回退时使用支持 `q4t-local-application-v1` 的程序并保留现有状态，旧版无法读取时不要删除字段。
[同版不同目录切换和跨代查回](evidence/native-objects-20261224/README.md)已实测。

## 源码版三程序升级与回退

本机网关的私有入口文件及其摘要保持固定。只更新程序时，请勿重写其中的网关路径
或重置状态。先按[本机切换说明](../README.zh-CN.md#成对切换本机引擎与-guardian)
停流并确认停止，在新的独立目录准备同一次构建的三程序及可信摘要。
本节只适用于已托管网关的本机服务。

```bash
"$next" service version-status --state "$state"
"$next" service upgrade --state "$state" --expected-selection "$expected" \
  --engine-sha256 "$engine_sha" --guardian-sha256 "$guardian_sha" \
  --ingress-sha256 "$ingress_sha"
"$next" service check --state "$state"
```

`expected` 取第一次查询的 `selection`。成功后检查 `active.gateway_source` 为
`release`，`active.gateway_sha256` 等于可信的网关程序摘要。顶层
`ingress_sha256` 仍指私有配置。每次切换只保留紧邻上版的选择，需自行保留程序文件。
提交状态不确定时先重新查询。确认程序与状态一致后才显式启动。

回退前再次停流、确认停止。使用支持当前格式的管理程序按最新 `selection` 回退。
即使新网关已损坏，也要保留支持回退的管理程序。回退后用恢复的版本检查并启动。
保留最新凭据、限额和用量，勿用历史副本覆盖。恢复到配置指定的网关时，
`gateway_source` 为 `configuration`。详见[两版程序实机记录](evidence/native-release-set-20261224/README.md)。

## 原生服务入口与可选前置

代理需保留 Responses 的完整查询，尤其是 `beta=true`、`starting_after=0` 和多值 `include[]`，并独立透传幂等键、多代理选择和 SDK 重试计数。不要重定向或自动再发写入。应用可使用[查回与续流助手](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。rev796 两包已带[单次写入及续流所需文件](evidence/serve-tool-registration-20261224/registration/packages.json)。旧包按[客户端选择说明](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)另取。

Responses 客户端和网关不要全局注入 `OpenAI-Beta`。按原请求独立指定多代理头和 beta 查询。
使用[同版读取器和写入助手](evidence/serve-response-selector-headers-20261221/README.md)在请求发出前检查默认选择。

网关和应用的全局配置中移除 `Idempotency-Key` 与 `X-Stainless-Retry-Count`，包括 SDK 读取的环境默认头。
把操作键留给一次写入和它的按键查回，保留 SDK 实际生成的重试计数。
[操作头检查](evidence/serve-sdk-operation-headers-20261221/README.md)仅覆盖相应客户端，代理仍须原样传递这些值。

部署 rev794 时，SDK 写操作可用[单次写入用法](SDK_METHOD_COMPATIBILITY.md#单次写入)同时禁用重试和 HTTP 重定向。每个写操作使用新副本，代理也须关闭重发。断线后先核对原操作结果。

[首次搜索向量库](SDK_METHOD_COMPATIBILITY.md#首次搜索向量库)只提交一次，核对终页后再使用片段。
搜索可更新活动时间并延长保留期，断线后不能据此推断命中或自动重搜。

普通和 beta 路径都可用源码助手[首次删除已存的 Response](SDK_METHOD_COMPATIBILITY.md#首次删除已存的-response)。
保存原路径和多代理设置。仅在回包明确确认同一个 ID 已删除时才登记成功。断线后 GET 返回 404 也要保留未决状态。

rev794 主备包尚无此保护。Agent 会话写入须关闭 SDK 和代理自动重试，断线后先查会话、轮次和条目。同版原生入口和可选 nginx 配置均已验证。自有入口须透传 `X-Stainless-Retry-Count`、事件的 `Idempotency-Key` 及响应的 `X-Should-Retry`。仅看能力字段 `agent_session_write_retry` 无法排除旧入口漏传。见[入口差异与实测](evidence/serve-agent-session-retry-20261218/README.md)。

rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。启用前检查 `conversations.delete_retry`。外部入口应透传请求头 `X-Stainless-Retry-Count` 和响应头 `X-Should-Retry`。缺失或零计数视为新的删除请求。见[两种断线场景](evidence/serve-conversation-delete-retry-20261218/README.md)。

原生服务现已支持[密钥轮换/撤销、动态客户端限额和重启用量交接](SERVE_ACCESS_CONTROL_2026-11-09.md#操作入口)。
配置修改区分持久提交与运行中实际生效；辅助文件失能保留已生效策略，
正常停止可精确交接，未知交接等待完整配额窗口。兼容包切换保留当前
密钥、限额和用量，迁移后不能恢复旧静态Key包。默认服务保持停止，
TLS和外部前置按部署需要选择；[实际交付证据](evidence/serve-access-delivery-20261109/README.md)
与其余未完成总任务分别记录。

受管默认包已支持[实测轻量配置的自动降级与恢复](SERVE_ADAPTIVE_PROFILES_2026-11-11.md)：
可靠RAM压力下关闭MTP，保持原上下文、媒体、工具、schema和专用嵌入能力；
恢复需持续余量、冷却及持久预算。`service profiles-status`查询当前选择。
NVML/日志/指标失能不触发切档，原设备故障保护保持。

受管包已支持[已验旧服务版本的有界自动回退](SERVE_VERSION_RECOVERY_2026-11-11.md)：
确认的代码致命退出经整树清理、独立设备探测和资格核对后，最多
回退一次；固定 Guardian 保持原启动预算、客户端用量及停止意图。
`service version-status`查询当前周期、实际 payload 和已用额度。
辅助依赖失能不触发版本切换，回退版再失败进入持久保护。可回退发布
及人工整包回退见[当前交付](evidence/serve-root-delivery-20261116/README.md)。
人工回退根也保留原生outer及该根最后持久化的恢复周期；往返不重置
消费、故障和预算。`service status/observe`显示当前恢复等待角色、原因
和剩余时间。冷启动/资源与宿主组合仍按总计划继续。

[从 rev794 升级到 rev796 的管理程序](evidence/serve-tool-delivery-20261223/README.md)要求显式确认新增能力。修复摘要后的主包使用 v231 记录，回退包使用 v230，不能套用原候选的 v229、v228。只有同批且通过资格核验的等能力主备包才能自动互换。Responses 的 `computer_call` 交由客户端处理，服务端不会自动执行。不能将新增能力的配置直接降回 rev794。[新签封包的双向续答](evidence/serve-signed-summary-20261223/README.md)已核对压缩历史、工具和会话。[rev796 已完成主备登记](evidence/serve-tool-registration-20261224/issued.json)。在设备上确认选择的版本、容量和服务意图后再启动。旧服务保留原数据，未决操作不得依靠切回旧版重试。

### 核对实际执行的服务管理代码

当前 v30 入口为核准包的 `bin/q4t service`，见[本机操作](#rev800-托管操作)。以下旧版说明适用于回退后的对应环境。

旧发行包中的 `bundle/engine/q4t service` 从 `bundle/manifest.json` 验证并加载管理代码。默认程序先查找其实际可执行文件目录下的 `service/manifest.json`。独立管理程序使用相邻的 `service-tools/current/manifest.json`。`--package` 选择操作的目标包，管理代码的来源由调用的可执行文件位置决定。

配额策略升级前，可用原主包和回退包的记录复核两份管理程序。将下列变量设为 rev748 与 rev750 的配对目录、待核验的服务包及其发行清单摘要。同一条命令可分别检查主包与回退包。[包身份与实机升级回执](evidence/serve-quota-profile-migration-20261211/installed-managers.json)

```bash
python3 -IB docs/evidence/serve-quota-profile-migration-20261211/verify.py "$rev748_pair" "$rev750_pair" \
  --manager-package "$service_package" --manager-sha256 "$manifest_sha256"
```

旧版默认包已包含[原生保留管理](SERVE_NATIVE_MAINTENANCE_2026-11-17.md)：
`service maintenance-status --state build/service-native-state`查询发布意图、
发布目录和版本登记的容量及受保护记录。维护须STOPPED，显式选择1—4项，
先生成计划，再按计划SHA256归档或恢复；原始包/证据不删除，恢复预算不重置。
两代已审查历史计划可由新入口原样恢复。[实际交付与回退证据](evidence/serve-native-maintenance-delivery-20261117/README.md)。

新`service prepare`默认选择原生入口，显式提供`--native-ingress`
所指的`q4t-ingress`及构建来源回执；不探测、复制或启动nginx。
`--ingress-mode nginx --nginx PATH`仅保留显式旧网关模式。直接运行
`build/q4t serve`保持原含义，服务封装由Guardian管理入口与模型生命周期。
默认保持loopback策略；原生TLS/LAN、mTLS/本地CRL、换证和CORS已
完成针对性验收，按部署配置选择启用。标准API与其他接入缺口继续按
[当前总计划](SERVE_MASTER_PLAN_2026-11-08.md)实现。当前控制器/
journal仍使用Python，必要的CUDA、系统与模型依赖不变。
日志阻塞隔离见[R01交付](SERVE_OBSERVATION_IO_2026-11-08.md)，
原生入口既有能力见[交付说明](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)。

首次v4接入包、实际模型TLS短验、凭据管理与回退见
[原生接入交付](SERVE_NATIVE_ACCESS_2026-11-08.md)。
网关 TLS 使用系统 OpenSSL 3。项目未移植 nginx 代码，发行无需携带 nginx。
构建默认启用`Q4T_ENABLE_NATIVE_TLS=ON`，需要匹配的OpenSSL 3开发头
文件及系统运行库；可用`-DQ4T_ENABLE_NATIVE_TLS=OFF`构建明文入口。
运行时 TLS 入口按需加载 libssl/libcrypto。源码版的[加密状态和签名](evidence/native-crypto-20261224/README.md)、
WebSocket 握手及可选上传校验由 C++ 完成。rev796 保留原有的按需加载路径。
原生文件获取在独立子进程内按需加载同一系统libssl，
不调用外部下载服务；文件输入已通过针对性CPU和真实PDF/表格/历史业务并交付，
见[文件输入发行](evidence/serve-file-inputs-delivery-20261110/README.md)。

当前发行提供`serve --file-input-policy-file FILE`及纯CPU
`q4t file-input-policy-check FILE`；文件需当前用户所有、0600或0400，
最小配置为`{"version":1}`，可覆盖获取策略、各解析域预算及表格准备
输出上限。`service prepare --file-input-policy FILE`将策略封入发行包，
`/v1/config`的`file_inputs`报告实际数值与SHA，不泄露私有地址或路径。
请求不能覆盖部署策略；网络或codec故障只失败依赖该功能的请求。
完整参数、累计预算与发行回退说明见上述文件输入计划。
关闭网关 TLS 后，完整引擎构建仍需为 HTTPS 下载提供 OpenSSL 开发头。
启用 SIP 时对应进程也依赖 OpenSSL。缺库或坏证书不会触发明文回退、
停止或重启健康模型。OpenSSL 按 Apache-2.0 许可用于传输。

PDF解析通过独立受限进程调用系统
[Poppler](https://poppler.freedesktop.org/)的`pdfinfo`、`pdftotext`和
`pdftoppm`，使用标准输入输出提取文字与全部页面图像。q4t不链接或
随包分发这些GPL工具；本机组件版本24.02.0，许可随系统包保存在
`/usr/share/doc/poppler-utils/copyright`。只在PDF请求时启动，缺失、
超时或异常只失败该请求；普通文本服务不依赖它们。需要Linux
Landlock ABI4及seccomp支持，不能用无隔离执行作为回退。实际PDF文本/页图API与跨版本业务已验，见
[文件输入发行](evidence/serve-file-inputs-delivery-20261110/README.md)。

Office 与技能包共用[原生 ZIP 读端](evidence/native-codecs-20261224/README.md)，
在纯内存沙箱内核对目录、展开预算与校验和，不解压到主机目录。PPMd、
随机化 BZip2 和带过滤器的 XZ 均由同一工作进程读取。
[原生 XML 读端](evidence/native-markup-20261224/README.md)在 Office 进程内
解析扩展名称，拒绝 DTD、自定义实体与损坏的元素结构。
保留的 rev796 仍通过系统 libarchive 和 libxml2 处理对应内容。

网页搜索在隔离进程进入纯内存 seccomp 沙箱后才读取和解析页面。
原生 HTML 读端不访问文件、发起网络请求、执行脚本、创建进程或申请可执行内存。
搜索接入需[显式配置网页搜索策略](#原生网页搜索)。UTF-8、XML 宽字符编码、
Latin-1 和 Windows-1252 的处理使用项目代码。其他旧字符集及 RTF 代码页
仍使用系统 libc 的 iconv，进入沙箱前按 HTTP 声明或预设的有限集合准备，
支持从网页 meta 和 XML 声明识别 GBK 等编码。声明的转换器不可用时拒绝解码。
XML 声明必须符合检测出的宽字符字节序，CDATA 内的 CRLF 也归一化为 LF。
未使用的字符集缺失不影响核心模型。

Legacy Office/Apple适配使用隔离子进程中的系统
[LibreOfficeKit](https://docs.libreoffice.org/libreofficekit.html) C API，
构建需`libreofficekit-dev`头；不随q4t分发或启动Office常驻服务。
只有对应文档请求按需加载系统运行库和过滤器，普通文本、原生
OpenXML/ODF/RTF不依赖它。固定系统路径可通过CMake的
`Q4T_SYSTEM_LIBREOFFICE_DIRECTORY`指定，默认`/usr/lib/libreoffice/program`。
缺失/超时仅失败对应请求，禁止以无隔离模式回退。每次转换使用独立
私有配置，关闭宏、主动内容和链接更新，限制总写入、文件/线程创建、
时间及地址空间；未确认退出时不复用占槽或清理其目录。
本机接口版本24.2.7，系统包保留MPL-2.0、Apache-2.0及各过滤器许可
（见`/usr/share/doc/libreoffice-core/copyright`和对应依赖包）。q4t按
官方C ABI实现适配，未复制其实现源码。DOC/XLS/PPT、Apple/XLSB
实际内容及隔离边界已做针对性CPU验证；转换回执保留产品版本、
BuildId及转换结果SHA，原件SHA单独保持。Google查看链接和快捷方式
通过同一来源策略获取真实导出，保留原件与跳转来源；公开Sheets样表
已做实网短验，私有文档仍须具备实际访问权限，不注入用户凭据。
嵌入文档和统一API消费已接入；各格式组件证据和综合业务分别记录，
不会将一种格式的业务短验宣称为所有文档内容都已逐一验收。
Apple/XLSB适配的固定上游测试资料及无照片派生说明见
[测试来源与MPL许可](../tests/fixtures/file_adapters/README.md)。

源码版使用[内置 C++ 编码器](evidence/native-deflate-20261224/README.md)生成 PNG 预览。
静态 WebP 的 VP8、VP8L 和透明通道由[内置 C++ 解码器](evidence/native-webp-20261224/README.md)
处理。构建和运行均无需安装 WebP 库。主进程校验容器和预算，子进程保留纯内存
沙箱、超时、取消和退出回收。动画仍按既有静态图片合同拒绝。该变更不影响视频解码。

原件、RGB PNG 和原始编解码身份共同保存。为使旧版能读取新记录，
`q4t.webp_rgb_png.v1` 沿用 `decoder.name=libwebp` 和 `encoder.name=zlib`
两个固定字段。请用版本和摘要区分实际生产者。新记录的 `q4t-native-webp-1`
标识内置解码器及其源码摘要，`q4t-deflate-1` 标识内置编码器。读旧记录时
保留原版本和摘要。保留的 rev796 仍使用系统 libwebpdecoder 3 和 zlib 1。
格式来源、参考库和许可见[参考说明](REFERENCE.md#webp)。
历史验收见[针对性业务短验](evidence/serve-prepared-source-business-20261116/README.md)。

HEVC Main 可通过 MP4（hvc1）和带 `ftyp` 的 QuickTime MOV（hev1）输入，AV1 已验证 WebM 和 MP4。通过 Responses 的 `input_file` 提交文件或文件 ID。能力端点 `/v1/capabilities` 的 `file_inputs.native_video` 列出编译支持，每个请求另行检查本机 GStreamer 软件插件。HEVC 使用 `h265parse` 与 `libde265dec`，AV1 使用 `av1parse` 与 `av1dec`。Thor 上缺失对应插件或 Main Intra 配置无法协商时，该请求返回 503 `file_video_dependency_unavailable`。 [容器与解码对照](evidence/serve-video-software-codecs-20261211/cpu.json) · [原生业务](evidence/serve-video-software-codecs-20261211/device.json)

rev782 两份包可从末帧的可靠时间区间确定已录完的 VP8、VP9 WebM 时长。继续使用 rev780 时，文件需要带封装总时长。缺少可靠末帧结束时间的输入会返回 400。[使用边界和读回](evidence/serve-webm-timeline-20261214/README.md)

rev784 两份包和源码版可把已录完的 MKV 作为 Responses 的 `input_file` 提交。先检查 `file_inputs.native_video.containers` 中有 `mkv`，使用 `video/matroska` 上传文件或传入内联数据。仅含音频的 MKV 和未知 EBML 类型返回 400 `invalid_file_video`。rev782 尚未声明该能力，这两类文件在旧包上可能等到超时。[已验证的编码与输入方式](evidence/serve-matroska-input-20261214/README.md)

原生视频容器准备已交付：独立worker通过
GStreamer 1.x系统库和固定软件插件解码H.264/VP8/VP9，保留采样帧、
原始PTS、尺寸及实际库身份。构建头文件为`libgstreamer1.0-dev`和
`libgstreamer-plugins-base1.0-dev`，运行插件来自系统base/good/bad包；
不将GStreamer链接为核心启动依赖，也不启动外部解码程序。缺库和
解码失败只影响相应准备请求，worker复用有界回收与请求槽。
适配依据[官方API](https://gstreamer.freedesktop.org/documentation/app/appsink.html)，
未复制codec源码；系统库/插件按各包保留LGPL等许可，OpenH264保留
BSD许可，以系统`/usr/share/doc/*/copyright`为准。统一文件输入、实际
帧显示区间快照、MCP/计数/审核及共享预算已接通；原MP4/WebM、VP8 SSE、
实际工具VP9续答、MCP资源和删除后的冻结回放通过真实模型短验。
[可回退发行](evidence/serve-video-geometry-delivery-20261116/README.md)
保留媒体主轻及整树版本恢复；正交旋转/镜像和非方形像素已有原件
JSON/SSE与恢复后的冻结视频验收。rev244补齐有界缩放、斜切及非直角
旋转和v4冻结历史。视频文件或帧入口可显式选择`detail=high`，每帧
至少65536像素，预算不足拒绝；auto/low保持原参考数值。原小尺寸
默认模式的质量失败仍保留，不能保证所有视频都能正确回答。
[本次交付](evidence/serve-video-affine-delivery-20261117/README.md)
覆盖真实JSON/SSE、主轻及保留控制组合；rev254进一步补齐非单位齐次比例与有限透视，
[原生整数像素变换/v5冻结重放](evidence/serve-video-projective-delivery-20261117/README.md)
已经实际验证并可回退交付。多轨、裁剪画布和其余格式继续实现。
详见[原生视频计划](SERVE_NATIVE_VIDEO_INPUT_2026-11-16.md)。

Responses可通过`include:["reasoning.encrypted_content"]`取得本服务
签发的密文状态，用于无状态续聊或持久会话；绑定客户端、模型和模板。
原Qwen推理明文投影仍可见，这不等于整段响应或磁盘加密。
本机服务UID可用`q4t state-keys inspect|initialize|rotate
--object-store-dir ABS_DIR`管理密钥；轮换要求`--expected-revision N`，
旧密钥仅通过`--retire KEY_ID`显式退役，无需重启模型。
详见[加密状态与管理边界](SERVE_RESPONSES_ADVANCED_2026-11-09.md#a073-原生密钥运维接入)。

应用状态的原生留存管理使用 `q4t state-retention inspect
--object-store-dir ABS_DIR`。自动过期清理保护未结束任务及仍被引用的
状态；永久孤立条目默认保留，可明确用 `--item-created-before UNIX_SECONDS`
选择创建时间更早的条目。确认计划后，以相同条件运行 `collect
--expected-plan SHA256`；每批最多128个同客户端对象，变化返回冲突，
丢回执时重新inspect，不盲目重试。无需重启模型；`--offline`只用于
可独占的停服目录。详见[留存治理](SERVE_APPLICATION_RETENTION_2026-11-10.md)。

原生Files提供`POST/GET /v1/files`、`GET/DELETE /v1/files/{id}`和
`GET /v1/files/{id}/content`，兼容官方SDK multipart上传与原字节下载，
按客户端隔离并持久保存。单File协议上限512MiB（batch输入200MiB），
部署文件/普通body与存储限额分别生效；上传不整文件缓存到RAM。
较大文件需显式配置私有客户端策略v4的`max_file_body_bytes`及原生
入口策略v5的`file_body_bytes`，未升级配置保持原容量，不隐式扩大。
Files默认batch留存30天，其余永久，可用`expires_after`明确覆盖。
用法/安全旧包迁移见[客户端容量](SERVE_ACCESS_CONTROL_2026-11-09.md)，
[业务及发行证据](evidence/serve-files-delivery-20261110/README.md)。
Uploads已提供原生创建、分块、顺序/MD5完成及取消，生成标准File；重复Part保持原字节，取消有独立准入/内存，见[交付证据](evidence/serve-uploads-delivery-20261110/README.md)。默认部署容量保持，较大Part需显式配置。
模型原生file_id/file_data/file_url内容消费已完成实际PDF/表格和历史
复用验收，见[交付记录](evidence/serve-file-inputs-delivery-20261110/README.md)。

### 删除后复用已存 Chat 的完成 ID

[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。检查 `/v1/capabilities` 中的 `stored_chat.history.create` 和 `keyed_replay`。保存 `X-Q4T-Chat-History`，从首次读取起传 `q4t_history_id`。SSE 响应头只标识拟保存的记录，收到成功终态和 EOF 或核对查回结果后再使用回答。代理需透传该响应头，跨域时在允许的来源下显式暴露它。使用 rev794 的主备包时，仍须为每轮生成使用唯一完成 ID。

[已存 Chat 存储交接预演](evidence/serve-chat-store-handoff-20261217/README.md)通过 L1。分别链接 rev794 主包、新源码和回退包的原生库，完成升级、回退、再升级共 38 次操作。回退包的普通元数据更新保留了新记录的标识，重新升级后查回历史回执未覆盖该更新。回退包对带条件的读取、更新和删除返回 400，应用不能自动去掉条件重发。rev794 仍不支持历史条件，需保持 ID 唯一。预演期间未改动设备上的两个包。

[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。先核对 `/v1/capabilities` 的 `stored_chat.history`。详情 GET 返回 `X-Q4T-Chat-History`，在后续各页、详情、元数据 POST 和 DELETE 的查询串中带上 `q4t_history_id`。代理必须透传条件和响应头。收到 `409 stored_chat_history_changed` 时丢弃部分结果并核实目标，不要去掉条件自动重发。该条件只区分记录，无法识别同一记录的元数据版本。未带条件的首次请求仍按当前 ID 执行。

[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。外部代理须保留请求头 `X-Stainless-Retry-Count` 和响应头 `X-Should-Retry`。收到 `409 stored_write_outcome_unknown` 后请重新读取并核实业务归属。计数缺失或为零时按新请求处理，不要自动重发 DELETE。回退前排空在途删除，停用 ID 复用。

[新引擎和原生 TLS 入口](evidence/serve-chat-incarnation-20261217/README.md)在读取新记录的消息页时返回 `X-Q4T-Chat-History`，值为 32 个小写十六进制字符。外部代理需要保留该响应头。跨域浏览器如需读取，请将其加入 `exposed_headers`。只要允许删除后复用完成 ID，请使用 `require_history_id=True` 或 `requireHistoryId: true`。严格模式要求每一页都有 `X-Q4T-Chat-History`，缺少标识的旧记录也会被拒绝。默认允许全程无标识的旧服务，发现标识变化、出现、丢失或重复都会中止。

元数据更新不改变历史标识。旧记录的未绑定回执及同名重建前的旧键可能返回 `409 stored_write_outcome_unknown`，请核实当前记录。禁止自动换键重发。回退旧服务前请停止复用 ID，结束在途翻页，停用跨版本元数据重试。继续使用 rev794 的两个包时，请为每次生成分配新 ID。

### 余量受限时读取文件列表

旧版 rev794 的 `GET /v1/files` 每次固定预留 32 MiB。采用[新引擎](evidence/serve-file-list-memory-20261217/README.md)后，小页从 64 KiB 起按实际返回的元数据增长。若收到 `503 file_list_memory_exhausted`，保留最后一次成功的 `after` 游标及原筛选条件，减小 `limit` 再读。单条也失败或遇到 `object_reply_memory_exhausted` 时等余量恢复后再请求。总额度不足时仍可在入场时报错。

### 文件和分片丢失响应后的查回

源码 L2 已通过。rev794 不提供这三项回执。使用 rev796 时应成对更新入口和引擎。 升级后先向实际入口请求 `GET /v1/capabilities`，核对 `files.creation_receipt`、`uploads.creation_receipt`，以及 `uploads.creation_receipt.operations` 中的 `create` 和 `parts`。代理需原样保留查询参数、`Idempotency-Key` 和 `X-Stainless-Retry-Count`。任一条件不满足时关闭 SDK 自动重试。不要假定旧请求可以查回。

每个创建操作使用独立的 `Idempotency-Key`，在同一客户端下跨接口唯一。键长 1 至 255 个可见 ASCII 字符，不含逗号或空格。把原请求、操作键和文件来源一起保存。首次提交不带查回参数。若响应丢失，24 小时内用同一客户端和键向**原 POST 路径**重发相同内容，在查询串附加 `?q4t_replay_only=true`。查回也要发送全部字节，仍受原请求大小和速率限制。换 multipart 边界或表单顺序不影响匹配。

| POST 路径 | 必须保留的内容 | 查回结果 |
|---|---|---|
| `/v1/files` | 文件名、用途、媒体类型、有效留存期与文件字节 | 原 File。已删除或过期时不会重新创建 |
| `/v1/uploads` | 原创建 JSON，键顺序可变。也可在原 JSON 加 `q4t_replay_only: true` | 同一 Upload 当前状态，已完成时含原 File 信息 |
| `/v1/uploads/{upload_id}/parts` | 原 Upload ID 和分片字节。不同位置即便字节相同也要分配不同操作键 | 仅在会话仍为 pending 时返回原 Part。会话有效期一小时 |

**首次创建上传会话**　[写入助手](evidence/serve-upload-session-client-20261221/README.md)要求服务声明上传上限、一小时期限和创建回执。
先保存操作键、原创建 JSON 和待上传字节。一个逻辑操作只选一个客户端，以下两种写法等价。

```python
from tools.serve_responses.write_client import create_upload_once

session = create_upload_once(client, original_create_body, key=create_key, capabilities=capabilities)
upload_id = session["id"]
```

```js
import {createUploadOnce} from './tools/serve_responses/write_client.mjs';

const session = await createUploadOnce(client, originalCreateBody, {key: createKey, capabilities});
const uploadId = session.id;
```

Python 异步用 `await create_upload_once_async(...)`。仅当使用全新键且拿到匹配的 `pending` 会话时才开始上传分片。
会话键与每片的键分开保存。相同键有可能对应已经写入部分数据的旧会话。若不确定进度，先按已记录的分片键查回。
断线后不要再次调用首次创建。创建回包丢失且未知 ID 时显式传 `upload_id=None` 或 `uploadId: null`，否则传已知 ID。

查回上传会话可用[Python 同步、异步和 Node 助手](SDK_METHOD_COMPATIBILITY.md#按创建键核对上传)。
尚未提交完成或取消时，用[首次发送入口](SDK_METHOD_COMPATIBILITY.md#首次完成或取消上传)核对原上传和文件。
原始分片顺序和可选校验值由应用保存，确认丢失后不要重发。
已保存原创建键与 Upload ID 且入口具备创建回执时，可[按原件核验已完成的上传](SDK_METHOD_COMPATIBILITY.md#核验丢失完成响应的上传文件)。
应用须提供原件摘要。若已知 File ID，下载前还要核对 ID，即使两个文件内容相同。
用原创建键和原请求，已知上传 ID 时一并核对。只有 `completed` 带文件。上传的一小时期限与文件期限分开计算。
文件从组装时起算，按 `expires_after` 处理。未指定时仅 Batch 输入默认保留 30 天。查回不保证文件尚可下载。

**新建上传的数字校验**　`bytes` 为 0 到 8 GiB 的整数字节数，Batch 另限 200 MiB。
`expires_after` 指定 `anchor=created_at` 和 3600 到 2592000 的整秒数。
[已验源码](evidence/serve-upload-integers-20261220/README.md)接受 `3.0` 和 `3.6e3` 等整值写法，
对 `3.00000000000000001` 等分数返回 400，错误参数为 `bytes` 或 `expires_after`。
明确收到这项新建校验错误后可修正并使用原键。响应丢失时先按原请求查回，不能据此改写参数。
rev794 在提交前须由调用方检查原始数字，支持创建回执的服务也要单独核对数字校验版本。

**文件和分片**　使用[同一提交的源码助手](evidence/serve-multipart-receipt-helpers-20261221/README.md)。首次提交和查回都须传实际入口的能力文档。
首次提交文件用 `create_file_once` 或 `createFileOnce`，提交分片用 `add_upload_part_once` 或 `addUploadPartOnce`。
下例仅用于响应丢失后的查回。两种语言的调用都只发送一次。已知原 ID 时另传
`file_id` 或 `part_id`（Node 为 `fileId` 或 `partId`），助手会校验它。Python 异步方法加 `_async` 并使用 `await`。

```python
from tools.serve_responses.write_client import recover_file_write

original = dict(data=payload, filename="answer.txt", mime_type="text/plain", purpose="user_data")
file = recover_file_write(client, original, key=file_key, capabilities=capabilities)
```

```js
import {recoverUploadPart} from './tools/serve_responses/write_client.mjs';

const part = await recoverUploadPart(client, partBytes, {
  uploadId, key: partKey, capabilities,
});
```

保存原始 `bytes` 或 `Uint8Array`。文件上限 512 MiB，Batch 文件 200 MiB，分片 64 MiB，按实际服务上限取小值。
为避免 SDK 改写，文件名不含控制字符、双引号和反斜杠，媒体类型用首尾无空格的可打印 ASCII，Node 还要求小写。
Node 的文件名只传基本名称。SDK 会去掉目录，因此助手在发送前拒绝含 `/` 的名称。原操作若已带目录，请保留原名并使用能原样传输它的 Python 客户端查回。
若首次指定了 `expires_after`，查回时保留原对象。回包会核对文件名、用途、长度、期限或分片所属会话。
媒体类型与内容由服务按键比对，回包不含原字节。需要检查内容时另行下载核对。
关闭代理重试，确保查询串透传。响应异常时保留未决状态。

带正数 SDK 重试计数的请求只查回执。`504 object_commit_unknown` 表示提交结果未明。`409 stored_write_outcome_unknown` 表示当前没有可用回执，不能由此推断原写入失败。`409 idempotency_key_conflict` 要求核对键、目标和内容。`stored_result_unavailable` 或 `upload_not_pending` 表示原资源不可再取或分片会话已结束。已知 ID 时优先检查原资源，完成与取消仍用原 Upload ID。不要换键盲重发。首次请求没有提供键，或超过回执期后普通重发，均可能产生新资源。

rev796 使用同批回退包。隔离保留在 rev794 的原任务和数据，禁止依赖新能力的客户端在旧包上自动重发。新旧包混用时也应关闭此功能。详见[实测记录](evidence/serve-file-recovery-20261217/README.md)。

### 按原始长度与摘要核对文件

使用[同版源码助手](evidence/serve-file-content-20261221/README.md)，传入原客户的 File ID、预期字节数和可信的 64 位小写十六进制 SHA-256。
上传前从原文件计算。分片应按最终组装顺序计算。缺少可信摘要时，不能用本次下载算出的值为本次下载背书。
这一步使用已知 ID 的 GET，不依赖文件或上传会话的创建回执。不要因查不到文件而重新上传。

只需确认内容时用 `verify_file_content` 或 `verifyFileContent`。助手逐块计算，不保留整份文件。
需要把文件交给后续业务时，改用 `read_verified_file` 或 `readVerifiedFile`，明确给出可接收的最大字节数。
每个方法独立调用一次 GET。预算只约束返回的文件内容，网络缓冲和 SDK 开销另计。
以下两例展示两种选择。Python 异步方法加 `_async` 并使用 `await`。

```python
from tools.serve_responses.write_client import verify_file_content

receipt = verify_file_content(client, file_id, expected_bytes=size, sha256=original_sha256)
```

```js
import {readVerifiedFile} from './tools/serve_responses/write_client.mjs';

const bytes = await readVerifiedFile(client, fileId, {
  expectedBytes: size, sha256: originalSha256, maxBytes: 2 * 1024 * 1024,
  signal: AbortSignal.timeout(30_000),
});
```

示例中的 30 秒是整次读取的示例期限，请按实际文件和网络调整。Node 的 `verifyFileContent` 同样接受 `signal`。
两版 Node SDK 在收到响应头后仍可能一直等待流结束。需要限制等待时，请显式传入带期限的 `AbortSignal`。
纯核验返回 `file_id`、`bytes` 和 `sha256`。带内容的读取返回 Python `bytearray` 或 Node `Uint8Array`。
要求完整的 200、未压缩的 `application/octet-stream`，分段传输须正常结束。两种模式都等待流结束。
超限、摘要不符、断线、取消或请求错误时，保留原记录，核实客户、文件 ID 和来源。助手不重试，不跟随跳转。
404 也可能表示当前客户无权读取。回退到旧助手时，由应用核实状态、完整长度和原始摘要后再发布文件。

### Batch 提交、查询与丢失响应恢复

可省略 `metadata`，也可显式传 `null` 或字符串字典。最多 16 对，键最多 64 个 Unicode 码点，
值最多 512 个。空键和空字符串值有效。创建前保留实际发送的对象，按键查回时不要删除空键、
改写键名或把省略项补成空值。若旧版预检拒绝空键，请更新[应用合同](evidence/serve-batch-metadata-20261221/README.md)。

原生 Batch 支持创建、查询、列表、取消和 JSONL 结果文件。Chat Completions、Completions、Responses、Moderations 和 Embeddings 可执行，Embeddings 需配置对应后端。图像生成、图像编辑和视频仍需后端。在线与 Batch 分开计算分钟配额。后台 Responses 会等待原任务终态与资源排空，结构化失败与取消保存实际用量，重启不重放已开始且结果不明的行。

[创建回执](evidence/serve-batch-write-recovery-20261217/README.md)要求引擎和接入层均已升级。先从实际服务的 `GET /v1/capabilities` 确认存在 `batches.creation_receipt`，核对键名、查询字段和保留时间。rev792 不提供 Batch 或 Evals 创建回执。旧版配置路径前缀时，也不能假定其他接口的写入键已送达。已知 ID 时优先按 ID 查询，未确认结果前不要重发创建请求。

rev794 可使用[单次查回助手](evidence/serve-sdk-batch-receipts-20261218/README.md)。首次 POST 到 `/v1/batches` 前，保存实际发送的 JSON 和独立操作键。用[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)发送 `Idempotency-Key`，关闭自动重试和重定向。代理也须关闭重发并保留该头和 `X-Stainless-Retry-Count`。

仅在创建回包丢失时，在 24 小时内用同一客户、目标、键和原请求体查回。下面的 `capabilities` 为实际入口返回的完整 JSON。保留 `original` 中字段的省略和显式空值，助手仅添加 `q4t_replay_only: true`。选择一种调用方式即可。

```python
from tools.serve_responses.write_client import recover_batch_write, recover_batch_write_async

batch = recover_batch_write(client, original, key=key, capabilities=capabilities)
# 异步可改用以下一行
# batch = await recover_batch_write_async(async_client, original, key=key, capabilities=capabilities)
```

```js
import { recoverBatchWrite } from './tools/serve_responses/write_client.mjs';

const batch = await recoverBatchWrite(client, original, {key, capabilities});
```

返回当前任务的原始对象。Python 使用 `batch["id"]`，Node 使用 `batch.id`。成功查回后检查 `status`、`errors` 和两类文件。即使 HTTP 成功，任务仍可能失败、取消或只有部分结果。能力不符、原请求不合法或回执冲突会抛出 Python `ValueError` 或 Node `TypeError`。HTTP 与连接错误保留 SDK 异常。不要自动重建任务。

从[同一版源码](evidence/serve-batch-wire-20261220/README.md)获取助手，Node 使用 22 或更新版本。
查回须收到完整的 200 响应。202、206、长度冲突、重复字段或异常计数都不能确认创建结果。
保留原键和原任务信息供核对。独立 Chat 和 Responses 客户端包不含此助手。

成功返回 HTTP 200 和当前 Batch。409 的 `stored_write_outcome_unknown` 需根据列表和业务记录确认结果，`idempotency_key_conflict` 需核对请求，`stored_result_unavailable` 表示资源不可用。未命中不能证明原请求失败。不要去掉只查字段或换键来重试。设备主备身份与回退状态见[当前状态](STATUS.md)。

### 已知 Batch ID 时读取任务和文件信息

已保存任务 ID 时，优先按 ID 查询，不需要创建回执键。使用同一客户、同一入口和首次提交的
`original`。一次调用只读一次任务。对有结果文件的 `completed`、`cancelled` 或 `expired`，
再按成功文件、错误文件的顺序各读一次元数据。没有对应 ID 时跳过。不会下载文件内容或自动轮询。
原请求期限是 3600 至 2592000 之间的整数秒，Python 从 `3600.0` 或 `3.6e3` 读出的整数值也能核对。
请保留可信的原始请求。已被浮点解码器舍入的数值不能用来证明原始写法。

```python
from tools.serve_responses.write_client import read_batch_snapshot, read_batch_snapshot_async

view = read_batch_snapshot(client, original, batch_id=saved_id)
# 异步客户端改用下面一行
# view = await read_batch_snapshot_async(async_client, original, batch_id=saved_id)
batch = view["batch"]
print(batch["status"], [file["id"] for file in view["files"]])
```

```js
import { readBatchSnapshot } from './tools/serve_responses/write_client.mjs';

const {batch, files} = await readBatchSnapshot(client, original, {batchId: savedId});
console.log(batch.status, files.map(file => file.id));
```

进行中和 `failed` 都保留任务本身并返回空文件列表。先查看 `status` 和 `errors`，
失败时可能只写出了部分行。任一次读取失败都不会返回部分查询结果。HTTP 和连接错误沿用 SDK 异常，
回包或绑定冲突抛出 Python `ValueError` 或 Node `TypeError`。保留已知 ID，先核实租户和任务再决定何时重读。
这些 GET 不会锁定文件，后续下载仍可能过期。取得可信原始字节后按下节完整核对。

### 一次取回 Batch 文件和行索引

使用同版完整源码。读取批次、元数据和两份文件共用[操作开始时的客户端配置](SDK_METHOD_COMPATIBILITY.md#多步核对文件时固定客户端配置)。
动态凭据须始终对应同一租户。任何一步失败都不能先发布一部分结果，重新读取时保留已知文件摘要。

任务有结果时，用[同版完整源码](evidence/serve-batch-download-20261221/README.md)取回全部下载和索引。
准备原任务的 `saved_id`、创建正文 `original`、原 JSONL 字节 `inputs` 和提交时保存的 `saved_input_sha256`。
`max_bytes` 或 `maxBytes` 是两份下载正文合计上限，下例按 16 MiB 示意。输入原件、索引、解析和网络缓冲另计。
大文件请按[分块索引](#按原输入核对-batch-结果文件)处理。

* 首次接收时，确认使用可信的同一入口、租户和原任务，显式选择 `from_origin`。
  此时摘要来自实际接收的字节。它能供下次复核，不能独立证明首次来源或识别同形替换。
* 已保存可信摘要时，传以 File ID 为键的完整映射，不能遗漏失败文件。
  如首次接收前就要求独立的内容证明，请先从可信渠道取得摘要。原有[文件核验](#按原始长度与摘要核对文件)仍强制要求摘要。

```python
from tools.serve_responses.batch_results import read_batch_results

result = read_batch_results(
    client, original, batch_id=saved_id, input_bytes=inputs,
    input_sha256=saved_input_sha256, max_bytes=16 * 1024 * 1024,
    file_digests="from_origin")
saved_digests = {entry["file"]["id"]: entry["sha256"] for entry in result["files"]}
by_id = {entry["file"]["id"]: entry["chunks"] for entry in result["files"]}
rows = result["rows"]
```

异步 Python 改用 `await read_batch_results_async(...)`。Node 可另传 `signal` 取消。

```js
import {readBatchResults} from './tools/serve_responses/batch_results.mjs';

const result = await readBatchResults(client, original, {
  batchId: savedId, inputBytes: inputs, inputSha256: savedInputSha256,
  maxBytes: 16 * 1024 * 1024, fileDigests: 'from_origin',
});
const savedDigests = Object.fromEntries(result.files.map(f => [f.file.id, f.sha256]));
const byId = new Map(result.files.map(f => [f.file.id, f.chunks]));
const refs = result.rows;
```

保护好任务、文件、摘要和执行记录。重读时将 `from_origin` 换为 `saved_digests` 或 `savedDigests`，
成功后 `verification` 为 `pinned`。首读为 `from_origin`。助手读取一次任务和每份文件的元数据，核对总量后
每份正文最多下载一次。任务未结束、失败或无产物，文件缺失、内容截断或任一索引检查失败时抛出异常。
保留原任务 ID 查状态。不要自动重交，也不要在摘要不符时改成首次接收。
有产物的取消和过期任务仍可能包含错误行。Chat 和 Responses 的行已绑定输入，可直接
[按两段原始字节核对](#核对-batch-的-chat-和-responses-生成行)，无需重建索引。

### 按原输入核对 Batch 结果文件

任务 `completed` 仍可能有失败行，HTTP 200 的 Responses 也可能处于 `cancelled`。
用同一版[源码助手](evidence/serve-batch-result-index-20261221/README.md)核对文件后按原输入顺序处理。
该助手不联网。使用同一客户、同一入口获取的原始 Batch 和 File 对象，保留创建时的
`saved_id`、原请求 `original` 和未转码的输入字节。不要从待核对的结果反推原 ID。

为每个非空的 `output_file_id` 和 `error_file_id` 提供一份下载。
`downloads` 是由 `{"file": metadata, "chunks": content}` 组成的列表，顺序不限。
Python 可传字节或逐块提供字节的文件，Node 可传 Uint8Array 或同步、异步字节流。
原生结果文件的 `expires_at` 与 `created_at` 之差须符合原请求的 `output_expires_after.seconds`，
默认 30 天。通用 SDK 的 File 类型允许省略到期时间，使用前请确认存在。
若已独立保存 SHA-256，给每份下载加 `sha256`，输入使用下例的可选参数。摘要均为小写十六进制。

```python
from tools.serve_responses.batch_results import index_batch_results

rows = index_batch_results(batch, request=original, batch_id=saved_id,
                           input_bytes=input_bytes, files=downloads,
                           input_sha256=saved_input_sha256)
for row in rows:
    print(row["custom_id"], row["status_code"], row["response_status"], row["error_code"])
```

```js
import { indexBatchResults } from './tools/serve_responses/batch_results.mjs';

const rows = await indexBatchResults(batch, {
  request: original, batchId: savedId, inputBytes, files: downloads, inputSha256: savedInputSha256,
});
for (const row of rows) {
  console.log(row.custom_id, row.status_code, row.response_status, row.error_code);
}
```

仅处理有行的 `completed`、`cancelled` 和 `expired` 任务。若任务失败、文件不齐或任一行冲突，
保留原件，先查原任务，不能使用部分索引或重交任务。无 HTTP 回包的行其 `status_code` 为空。
用 `file_id` 选文件，从零起算的 `offset` 读取 `bytes` 个字节，按原字节核对行的
`sha256`，长度和摘要都含行末换行。文件名、长度和 `custom_id` 不能独立证明字节来源。
生成接口按行核对回显的模型名，向量和审核核对批次规范名。Chat 和 Completions 指定的
`request_id` 应出现在成功正文的 `id` 中。索引中的 `request_id` 是服务端执行请求的标识。
最后按对应接口检查正文、拒答、调用参数和工具执行记录，再决定能否交付或执行。

### 核对 Batch 的 Chat 和 Responses 生成行

使用同一提交的完整源码。保留建索引时的可信输入和下载文件。下例的 `inputs` 是原输入文件字节，
`by_id` 按文件 ID 提供原下载字节。为便于展示，示例用内存切片。大文件请按相同的偏移和长度从文件读取。
`downloads` 中的字节流必须未消费。旧索引没有绑定输入，需要用原文件重新建索引，无需重交 Batch。

```python
from tools.serve_responses.batch_results import index_batch_results, read_batch_generation

rows = index_batch_results(batch, request=original, batch_id=saved_id, input_bytes=inputs,
                           files=downloads, input_sha256=saved_input_sha256, bind_inputs=True)
for ref in rows:
    if ref["status_code"] != 200:
        continue  # 另行处理错误行
    i, j = ref["input_offset"], ref["offset"]
    value = read_batch_generation(
        ref, input_line=inputs[i:i + ref["input_bytes"]],
        result_line=by_id[ref["file_id"]][j:j + ref["bytes"]])
    print(ref["custom_id"], value["status"] if ref["endpoint"] == "/v1/responses" else value.id)
```

```js
import {indexBatchResults, readBatchGeneration} from './tools/serve_responses/batch_results.mjs';

const refs = await indexBatchResults(batch, {
  request: original, batchId: savedId, inputBytes: inputs, files: downloads,
  inputSha256: savedInputSha256, bindInputs: true,
});
for (const ref of refs) {
  if (ref.status_code !== 200) continue;  // 另行处理错误行
  const value = readBatchGeneration(ref, {
    inputLine: inputs.subarray(ref.input_offset, ref.input_offset + ref.input_bytes),
    resultLine: byId.get(ref.file_id).subarray(ref.offset, ref.offset + ref.bytes),
  });
  console.log(ref.custom_id, ref.endpoint === '/v1/responses' ? value.status : value.id);
}
```

两段原文都包含原有换行。助手先重核长度与摘要，再核对该行请求和生成结果。仅信任应用自己从完整文件生成并保护的索引。
不要接收下载方随附的引用或摘要作为信任依据。输入中可能有取消凭据，请私下保存。
数字若超出安全整数范围，或转为双精度后不能按原十进制值往返，读取停止，保留原件供核对。

* Chat 返回单个完成结果或多选择结果。逐个检查 `finish_reason`、`message.refusal` 和工具计划，截断内容不能交给工具。
* Responses 返回核验后的资源。先检查 `status` 和拒答，再按[工具回填指南](SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)处理。
  需要历史或 MCP 审批时，Python 传 `tool_history`、`mcp_approval_requests`，Node 传 `toolHistory`、`mcpApprovalRequests`。
  HTTP 200 也可能是取消、失败或未完成。
* 重读没有执行副作用。应用仍需核对权限、参数和业务执行记录。按任务、行和工具调用标识防止重做。
  校验失败时保留输入和回包定位，不要重发任务。独立八文件包不含 Batch 助手。

### 核对合成音频与转录结果

需要把合成音频交给转录时，先等合成结果通过检查。下面两种写法任选一种。
在仓库根目录使用已连接到目标服务的 `client`。示例模型和音色需已在服务端配置。
每一步单独计量，任一步失败都不能自动从头重跑。

```python
from tools.serve_audio.client import create_speech, create_transcription

clip = create_speech(client, {
    "model": "qwen3-tts-12hz-1.7b-customvoice", "voice": "serena",
    "input": "你好，会议下午三点开始。", "response_format": "wav", "stream_format": "sse", "speed": 1.0,
})
result = create_transcription(client, {
    "model": "qwen3-asr-0.6b", "response_format": "json", "file": ("speech.wav", clip["audio"], "audio/wav"),
})
print(result["text"])
```

```js
import {createSpeech, createTranscription} from './tools/serve_audio/client.mjs';

const clip = await createSpeech(client, {
  model: 'qwen3-tts-12hz-1.7b-customvoice', voice: 'serena',
  input: '你好，会议下午三点开始。', response_format: 'wav', stream_format: 'sse', speed: 1,
});
const result = await createTranscription(client, {
  model: 'qwen3-asr-0.6b', response_format: 'json', file: new File([clip.audio], 'speech.wav', {type: 'audio/wav'}),
});
console.log(result.text);
```

从同一份源码获取 [Python](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_audio/client.py) 或 [Node](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_audio/client.mjs)
及同语言的[单次写入助手](SDK_METHOD_COMPATIBILITY.md#单次写入)，保留目录结构。
Node 使用 22 或更新版本，TypeScript 另取[类型声明](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_audio/client.d.mts)。
传入官方 SDK 的请求字段。Python 异步函数在原名后加 `_async` 并使用 `await`。
翻译用 `create_translation` 或 `createTranslation`，指定服务登记的翻译模型及原音频文件。

| 请求 | 成功后取得的结果 |
|---|---|
| 合成 | `audio` 是字节，`usage` 来自 `speech.audio.done`。普通二进制回包没有终态用量，该字段为空 |
| 转录 | 默认 JSON 返回 `text` 和用量。流式请求返回核对过增量的 `transcript.text.done`，即使请求的格式为 `text`。双人语音按分段 ID 比对，允许时间重叠 |
| 转录或翻译 | 非流式 `text`、`srt`、`vtt` 返回字符串。静音可得到空文本或无字幕条目的结果。翻译不使用转录流 |

普通转录的 `verbose_json` 默认返回分段。各段用单空格连接须还原正文。只申请词时间戳时不要求分段，
纯标点可没有词。普通分段、词和字幕各按时间先后排列，字幕结束时间最晚为 600 秒。
请求 `logprobs` 时，有正文也须有概率记录。`bytes` 的每一项须为 0 至 255 的整数。

助手在内存中汇集完整响应，所需空间随录音和正文增长。按业务限制录音时长、输出大小及同时在途的请求数。
HTTP、编码、用量或终态异常时，保留原请求及已知结果，停止后续写入。没有按键找回这三类原结果的接口。
[回放记录](evidence/serve-audio-results-20261221/README.md)列出各格式的检查边界。
音频格式检查无法证明每个样本都存在，也不能评价听感和识别准确性。

### 核对多条提示的补全结果

在仓库根目录使用已配置的 `client` 和服务登记的 `model`。以下 Python 和 Node 例子任选一个。
两个提示各取两个结果，`index // 2` 对应原提示的下标。普通 JSON 可去掉 `stream` 和 `stream_options`。
指定 `best_of` 时，交付数量仍按 `n` 计算，用量包括未入选的候选。

```python
from tools.serve_completions.client import create_completion

request = dict(model=model, prompt=["项目版本", "验收记录"], n=2,
               stream=True, stream_options={"include_usage": True})
result = create_completion(client, request)
for item in result["choices"]:
    print(request["prompt"][item["index"] // request["n"]], item["finish_reason"], item["text"])
print(result["usage"]["total_tokens"])
```

```js
import {createCompletion} from './tools/serve_completions/client.mjs';

const request = {model, prompt: ['项目版本', '验收记录'], n: 2,
  stream: true, stream_options: {include_usage: true}};
const result = await createCompletion(client, request);
for (const item of result.choices) {
  console.log(request.prompt[Math.floor(item.index / request.n)], item.finish_reason, item.text);
}
console.log(result.usage.total_tokens);
```

异步 Python 用 `await create_completion_async(async_client, request)`。从同一提交取
[Python](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_completions/client.py) 或 [Node](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_completions/client.mjs)
和对应语言的[单次写入助手](SDK_METHOD_COMPATIBILITY.md#单次写入)，保留原目录。
TypeScript 另取[类型声明](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_completions/client.d.mts)。Node 使用 22 或更新版本。

若原请求提供 `request_id` 和配套的 `cancel_token`，助手要求回包 ID 与原请求一致。取消令牌应保密，不能用作查回键。
用量按提示下限和全部候选的生成预算核对。未带后缀的 token ID 请求另核对准确的输入数量。
`echo=true` 时逐条核对字符串提示前缀，零预算时核对全文。非空 token ID 需要模型解码器才能还原原文，助手无法校验其回显。
助手按 q4t 的 JSON 和 SSE 格式接收整个回包，内存需求随总回包增加。流式请求等到每个选择结束、
请求的用量到齐、收到独立的 `[DONE]` 事件并读完传输后才返回。需要增量显示时自行保留预览与未决状态。
`length` 表示到达长度限制，`content_filter` 表示受内容过滤影响。完整的封包仍需按业务检查答案。
流中没有逐段序号，不能排除中间文本被删除或替换。失败时保留原请求并核实业务状态，服务没有查回本次原结果的接口。
[六版 SDK 核验](evidence/serve-completions-result-20261221/README.md)只覆盖源码，独立 Chat 和 Responses 包不含这组文件。

### 用 Decisions 复核项目登记记录

先从仓库根目录运行 `python3 -IB tools/ci/serve_handoff.py --check --json`。
命令成功后，将输出中的 `publication` 对象作为 `publication` 传入下面的示例。
这份资料反映指定提交的登记状态。实际运行状态另查。使用有权读取这份资料的客户和已核实的模型。
示例只发登记的版本号与服务意图。版本以项目登记为准，模型选择仅作复核。

```python
from tools.serve_responses.write_client import create_decision

def check_version(client, model, publication):
    version = "rev" + str(publication["publication_revision"])
    data = dict(source="q4t registered publication", default_version=version, desired=publication["desired"])
    question = dict(type="choice", name="version",
                    instructions="Select the default version reported in the project record.",
                    choices=[dict(value=v) for v in ("unknown", version, "rev000")])
    result = create_decision(client, dict(model=model, questions=[question], input=[
        dict(role="user", content=[dict(type="input_json", data=data)])]))
    answer = result["answers"][0]
    if answer["type"] != "choice" or answer["choice"] != version:
        raise ValueError("Registration not confirmed")
    return version
```

```javascript
import {createDecision} from './tools/serve_responses/write_client.mjs';

export async function checkVersion(client, model, publication) {
  const version = 'rev' + publication.publication_revision;
  const data = {source:'q4t registered publication', default_version:version, desired:publication.desired};
  const [answer] = (await createDecision(client, {
    model, input:[{role:'user', content:[{type:'input_json', data}]}],
    questions:[{type:'choice', name:'version',
      instructions:'Select the default version reported in the project record.',
      choices:[version, 'rev000', 'unknown'].map(value => ({value}))}],
  })).answers;
  if (answer.type !== 'choice' || answer.choice !== version) throw new Error('Registration not confirmed');
  return version;
}
```

异步 Python 用 `await create_decision_async(client, request)`。[同版助手](SDK_METHOD_COMPATIBILITY.md#单次写入)
在首次 POST 后核对整个结果。答案按原问题顺序返回，拒答保留 `type="refusal"`，
不能作为否定结论。布尔值 `true` 与字符串 `"true"` 是两个候选。评分按从零开始的等级下标加权。
`confidence` 来自完整词表，候选概率只在给定选项间归一化。两者数值可能不同。
选择题按原顺序核对首个最高概率项。若回包概率并列而答案选了后项，保留原记录并停止确认。
若原问题名称和选项完全相同，回包无法独立证明其语义归属。多题建议用不同名称。

缺题、名称或类型不符、分布或用量矛盾时整次拒绝。结果与登记不符时保留原问题并人工核对。
断线没有原结果回执，禁止自动重发。新执行会重新计量。[六版 SDK 对照](evidence/serve-decision-results-20261221/README.md)
区分历史业务与内存模拟。该助手只适用于直接 `POST /v1/decisions`。

### 批量向量和审核结果

当应用按位置把结果关联到多条输入时，用[同版源码助手](SDK_METHOD_COMPATIBILITY.md#单次写入)
一次提交并核对整份 HTTP 200 JSON。传入原始 SDK 客户端、普通 JSON 对象和已经核实的模型 ID。
下面两次调用彼此独立，按需选用。模型别名见下文。

```python
from tools.serve_responses.write_client import create_embeddings, create_moderation

vectors = create_embeddings(client, {"model": model, "input": ["a", "b"]})
reports = create_moderation(client, {"model": model, "input": ["a", "b"]})
flags = [row["flagged"] for row in reports["results"]]
```

```javascript
import {createEmbeddings, createModeration} from './tools/serve_responses/write_client.mjs';

const vectors = await createEmbeddings(client, {model, input: ['a', 'b']});
const reports = await createModeration(client, {model, input: ['a', 'b']});
const flags = reports.results.map(row => row.flagged);
```

异步 Python 分别用 `await create_embeddings_async(...)`、`await create_moderation_async(...)`。
返回普通字典或对象。使用模型别名时，另传实际返回的规范名，Python 用
`expected_model=model_id`，Node 用第三个参数 `{expectedModel: modelId}`。审核可省略模型，
省略时建议给出规范名，便于识别错误服务。向量专用模型只用于向量请求。

* 向量输入 `[1, 2]` 是一条序列，`[[1], [2]]` 是两条。按下标核对项数、维度、编码、
  有限值、归一化和用量。每条最多 8,192 个输入 token，整批最多 300,000 个。文本只能核对总量的可达范围。
  主模型默认 2,560 维，可选 `qwen3-embedding-0.6b` 默认 1,024 维。
  省略编码时按 SDK 习惯请求 base64 并返回数值数组。显式 `base64` 保留字符串，
  显式 `float` 返回数组并保留负零。结果整批读入内存，调用方按可用空间控制批量。
* 审核按下节的输入分组核对数量、13 类的适用输入、分数与标记。字符串数组按顺序与结果配对。
  审核没有逐条 ID。若中间环节对调了相同形状的审核结果或替换了向量内容，仅靠字段无法证明归属。
* 任一项异常均不交付部分结果。保留错误和原输入，不能把缺失审核视为准许，也不能补空向量。
  断线后无原结果回执，自动重试、代理重发和跳转都应关闭。重算会另计用量。
  [对照记录](evidence/serve-batch-results-wire-20261221/README.md)列出六版 SDK 和验证边界。

### 内容审核

`POST /v1/moderations`及官方SDK `moderations.create()`提供原生审核：
字符串数组逐项返回结果，文本/图像内容数组合并审核，返回本地实际
模型的完整13类分数、分类和适用输入。每请求1RPM，各分类步骤累计
计入TPM，失败或取消不发布部分成功。图像使用`--allow-media
--max-seq 1`配置；当前托管包已启用，文本MTP保持。分数为本地模型估计，
实际良性/威胁与图像短验见[业务证据](evidence/serve-moderations-business-20261111/README.md)。

### 核对 Responses 初始输入计数

标准`POST /v1/responses/input_tokens`与SDK
`responses.inputTokens.count()`已通过计数与真实生成usage业务短验。
它按本模型实际模板、分词和媒体展开计数，可读取当前客户端的历史与
加密状态，接受空对象。不会生成最终回答或写入会话。
结果为初始输入，不含额外模型步骤的用量。可用
`personality:"friendly"|"pragmatic"`选择本模型实际提示风格；原生
Responses生成也接受此字段，以保持计数与生成同源。

计数时，新表格摘要、音频转写等模型准备步骤可能消耗 RPM 和 TPM。
计数和生成各自结算。助手只返回初始计数。需要核对准备开销时，在提交前配置
HTTP 客户端的响应回调，读取同一次请求的 `X-Q4T-Preparation-Input-Tokens`、
`X-Q4T-Preparation-Output-Tokens` 和 `X-Q4T-Preparation-Model-Steps` 头。
不要为读取这些头重发请求。见[文件准备与用量](SERVE_FILE_INPUTS_2026-11-10.md#fi03-文件计数语义与实际准备用量实施中2026-11-10)。

预算判断请用[同版源码助手](SDK_METHOD_COMPATIBILITY.md#单次写入)，传入计数接口的请求对象。
省略 `store`、`max_output_tokens` 等生成专用字段。
普通路由省略 `beta`，beta 路由传布尔值 `true`。以下为独立调用示例，每次业务只选一个入口。

```python
from tools.serve_responses.write_client import count_response_input_tokens, count_response_input_tokens_async

tokens = count_response_input_tokens(client, {"input": "hello"})
# 异步 beta 调用
# tokens = await count_response_input_tokens_async(async_client, {"input": "hello"}, beta=True)
```

```javascript
import {countResponseInputTokens} from './tools/serve_responses/write_client.mjs';

const tokens = await countResponseInputTokens(client, {input: 'hello'}, {beta: true});
```

仅在收到完整的 HTTP 200 JSON、类型为 `response.input_tokens` 且计数为非负安全整数时返回数字。
零是有效协议值。断线、错误或回包不完整时保留原错误和请求，不能按零放行。
[回放](evidence/serve-input-count-wire-20261220/README.md)覆盖状态码、重复字段和舍入风险。
计数与压缩都没有查回原结果的回执，重算前要确认历史、身份与配额。

### 上下文压缩

上下文压缩可在 Responses 请求指定
`context_management:[{"type":"compaction","compact_threshold":4096}]`，
或用末尾 `{"type":"compaction_trigger"}` 显式触发。阈值按实际模板/
媒体展开 token 计量，省略时取模型上下文的4/5；实际记忆模型步骤共享
原请求预算、取消和配额，自动记忆最多使用输出上限的一半且不超过512。
`POST /v1/responses/compact` 使用配置默认输出预算，返回保留用户消息
及认证密文的下一输入窗口，可将 `output` 原样作为后续 `input`。
原始持久历史不删除；截断、无法缩短或认证失败均返回具体错误，
无可压缩项不编造模型用量。入口原生支持这两种模式，无需外部网关。

### 压缩后继续工具回合

用同一客户身份把压缩窗口的 `output` 原样放回下一次 `input`。Python 请从同一提交取
[压缩读取器](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_responses/compact_client.py)、[程序工具类型](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_responses/program_client.py)、
[单次写入助手](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_responses/write_client.py)
和[历史校验模块](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_responses/stream_client.py)，保留相对路径。rev794 主备包自带旧版，
八文件 Chat 和 Responses 独立包仅含其中的 `stream_client.py`。以下示例用于已确认无需再执行工具的历史。

```python
from tools.serve_responses.compact_client import compact_window, compact_window_async
from tools.serve_responses.write_client import single_write_client

def continue_from_compact_window(client, model, history, next_question, beta=False):
    window = compact_window(client, {"model": model, "input": history}, beta=beta)
    return single_write_client(client).responses.create(
        model=model,
        input=[*window.to_dict()["output"], {"role": "user", "content": next_question}],
    )

async def continue_from_compact_window_async(client, model, history, next_question, beta=False):
    window = await compact_window_async(client, {"model": model, "input": history}, beta=beta)
    return await single_write_client(client).responses.create(
        model=model,
        input=[*window.to_dict()["output"], {"role": "user", "content": next_question}],
    )
```

同步用 `OpenAI`，异步用 `AsyncOpenAI`。两者的 `beta` 都只选择压缩入口。下一轮使用标准 Responses。
[新请求入口](evidence/serve-python-compact-wire-20261220/README.md)各发送一次压缩请求，
先核对 HTTP 状态、响应头、编码和重复字段，再核对用量、末尾标记、历史及可回填的值。
压缩失败时不要发送下一轮。SDK 的 HTTP 异常保留原状态，原文或窗口校验失败会抛出 `ValueError`。
断线时保留原上下文并核实结果。原始请求和 SDK 客户端可以继续使用，示例不改变其重试策略。
对已核验的旧存档仍可用 `CompactWindow.model_validate(data, strict=True)` 做类型检查。
SDK 解码后的对象已丢失响应头和重复字段，不能据此单独决定续接。
Python 可保留没有 `action` 的历史网页搜索，图片结果的尺寸可能只有一部分。不要把存档中的 `created_by` 手填到公开输入。
只有 `id` 的本地命令结果需能唯一对应原调用，回填时保留该写法，不补写 `call_id`。
[工具历史检查](evidence/serve-compact-tools-20261220/README.md)还会检查并行调用、工具结果、程序调用方和工具发现的对应关系。
[自定义工具历史](evidence/serve-compact-retained-20261220/README.md)需要同版新服务和读取器。
原样回填 `window.to_dict()["output"]`，不要给自定义调用或结果手填 `status`。rev794 请跳过该回合压缩。
已存的异步调用有可能尚未完成。保留末尾的压缩标记及原调用方，不能根据公开窗口省略状态就判定可执行。
父响应失败或取消后，可在同一客户下用 `previous_response_id` 引用该响应。
未单独发布的调用不能提前用 `item_reference` 取回。重新保存后可按原状态核对。
[候选源码](evidence/serve-compaction-input-ids-20261223/README.md)生成摘要时会省略服务为本轮输入新分配的存储 ID。
已验证消息、多代理和[普通函数、自定义工具的调用及结果](evidence/serve-compaction-tool-ids-20261223/README.md)。
条目引用和认证压缩项沿用原身份。
显式传入的 ID 会保留。继续使用原样返回的窗口和调用标识，勿自行删改 ID。rev794 仍请保留未压缩的多代理历史。
即使输入合法，摘要未缩短或模型拒绝时也可能返回 502，分别带 `compaction_not_reduced` 或 `compaction_refused`。
窗口遭拒时保留原始上下文和上次已确认的结果，不执行或补发工具。发生断线时，压缩请求没有按键查回能力，
见[丢失响应后的选择](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)。
若断线发生在会话追加，按[原操作查回并核对结果归属](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)。

[双版本类型验证](evidence/serve-compact-window-identities-20261127/typed-client.json)
和[原生 TLS 续答记录](evidence/serve-compact-window-identities-20261127/business.json)。

#### 按原选择器计数和压缩

用无预设 `OpenAI-Beta` 的客户端。按原记录分别选择查询 `?beta=true` 和头
`OpenAI-Beta: responses_multi_agent=v1`。四种组合都可独立设置。代理署名历史需要多代理头。
这两个操作均不接受正文中的生成配置 `multi_agent`。保留原历史与身份，不要自动重发失去确认的计算。

如果历史含代理署名、`multi_agent_call` 或 `multi_agent_call_output`，压缩和接续都应使用
[已修正的服务端](evidence/serve-compaction-agents-20261221/README.md)。rev794 上保留原上下文，
仅换客户端无法修复服务端拒绝。使用原 ID 接续时仍需多代理头。用户插话若在代理调用与结果之间，
整个回合会保留在独立窗口。用[同版读取器](SDK_METHOD_COMPATIBILITY.md#代理历史压缩)按原顺序回填，不增删任何字段。
在原生 `wait_agent` 回合中，子代理可以先于结果回复。保留子消息和同一调用的结果，
不要把子消息当作结果或追加一条重复指令。

Python 四个助手的关键字参数相同。以下示例只在输入超出预算时提交新的压缩请求。
仅对已确认无需再执行工具的历史使用。压缩后的实际长度须另行核对。

```python
from tools.serve_responses.compact_client import compact_window
from tools.serve_responses.write_client import count_response_input_tokens

def fit_history(client, model, history, budget, *, beta=False, multi_agent=False):
    body = {"model": model, "input": history}
    options = {"beta": beta, "multi_agent": multi_agent}
    tokens = count_response_input_tokens(client, body, **options)
    if tokens <= budget:
        return history
    return compact_window(client, body, **options).to_dict()["output"]
```

异步客户端改用 `await count_response_input_tokens_async(...)` 和 `await compact_window_async(...)`。
Node 新请求从同一份完整源码的 `tools/serve_responses/` 取 `compact_client`、`write_client` 和 `stream_client`
的 `.mjs` 与 `.d.mts` 文件。下面的 `tokens` 始终是原输入计数。报错或断线后由调用者保留未决结果。
[传输和类型核对](evidence/serve-compute-selectors-20261221/README.md)。

```typescript
import type OpenAI from 'openai';
import {compactWindow} from './compact_client.mjs';
import {countResponseInputTokens} from './write_client.mjs';

export async function checkBudget(client: OpenAI, model: string, input: object[],
    beta: boolean, multiAgent: boolean, budget: number, signal?: AbortSignal) {
  const body = {model, input};
  const options = {beta, multiAgent, signal};
  const tokens = await countResponseInputTokens(client, body, options);
  if (tokens <= budget) return {tokens, input};
  const window = await compactWindow(client, body, options);
  return {tokens, input: window.output};
}
```

#### Node 读取压缩窗口

从[同版独立包](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)取
`tools/serve_responses/stream_client.mjs` 和同目录的 `stream_client.d.mts`，将下面的
`.mts` 文件放在一起。另从[源码](SDK_METHOD_COMPATIBILITY.md#单次写入)取 `write_client.mjs` 和
`write_client.d.mts` 放到该目录。使用无自动重发的传输和已经确认无需执行工具的历史。
压缩和续答分别创建一次性副本，阻止 SDK 重试、跳转和 401 后的认证重发。
将尚未等待的 SDK 请求直接交给 `readCompactWindow`，以便检查 HTTP 状态、响应头和原始正文。
示例中的 `beta` 仅作用于压缩。读取器自身不发请求，无法阻止调用方已开启的认证重发。

下例适用于普通历史。若待处理请求已经携带多代理头，改用
`await readCompactWindow(pending, {multiAgent:true})`，后续请求也需保留同一多代理头。
核对这类存档时用 `await inspectCompactArchive(savedResponse, {multiAgent:true})`。
请从原请求记录确定选项，不根据返回内容切换模式重试。

```typescript
import type OpenAI from 'openai';
import {readCompactWindow} from './stream_client.mjs';
import {singleWriteClient} from './write_client.mjs';

export async function continueCompact(client: OpenAI, model: string,
    history: Parameters<OpenAI['responses']['compact']>[0]['input'], beta = false) {
  const body = {model, input: history};
  const once = singleWriteClient(client);
  const pending = beta
    ? once.post('/responses/compact?beta=true', {body})
    : once.responses.compact(body);
  const window = await readCompactWindow(pending);
  const ids: string[] = [];
  for (const item of window.output) {
    if (item.type === 'message' && item.role === 'user') ids.push(item.id);
  }
  const answer = await singleWriteClient(client).post('/responses', {
    body: {model, input: window.output, store: false},
  });
  return {ids, answer};
}
```

两版 SDK 的[类型与发送记录](evidence/serve-node-compact-tools-20261220/README.md)覆盖保留的用户 ID、
带附件的工具结果、程序调用方和搜索结果。读取器核对标记格式，最终由服务核验标记和客户归属。
[新版读取器](evidence/serve-node-compact-history-20261220/README.md)允许本地命令结果省略 `call_id`，此时 `id` 须唯一对应尚未消费的命令。
不要把缺省字段填成 `null`。网页记录可仅含观察，读取图片来源时使用 `item.results?.[0]?.source_website_url`，
先判断 `item.type === 'web_search_call'`。查回会话时仍需原查询的 `include` 选择器。
只把服务公开的完整窗口按原顺序回填。自定义调用和结果不能携带 `status`。
遇到这类[存档字段](evidence/serve-compact-replay-20261220/README.md)，新版 `readCompactWindow` 会拒绝续接。回退到 `2529b55afa00` 后应用需自行拒绝。
只读核对旧存档时，从同一模块导入 `inspectCompactArchive`，将保留原状态码、响应头和正文的未读
Fetch `Response` 交给 `await inspectCompactArchive(savedResponse)`。它读取副本，原响应仍可读取。
存档检查无法确认服务端签记与租户归属，不能将结果发回服务，也不要删除字段后重试。
数字经过 Node 解码再发送时若会改变十进制值，读取器将拒绝该窗口。图像策略可读取 `window.image?.context_compression`。
收到待定调用时先核实原操作，不要根据历史执行工具。示例返回的 `answer` 尚需按新响应独立校验。
恢复时需要[跨轮核对工具调用](SDK_METHOD_COMPATIBILITY.md#跨轮核对工具调用)，保留原始请求和已补交结果的调用 ID。
遇到[结构化回答与同步待办冲突](SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息)，不要重发或执行工具。
任一步发生异常都要保留已确认的上下文，核实已发请求的结果后再处理。

Python SDK 2.8.1 也可以用上面的通用 POST 读取压缩窗口。
读取器会保留历史 MCP 错误的原始表示，包括字符串和结构化对象。
两种历史格式及文件、图像窗口已在四个 SDK 版本核对。[版本与回放记录](evidence/serve-program-sdk-reader-20261127/packaged-readers.json)

#### 核对随包的 Responses 客户端

服务包在引擎目录的 `clients/tools/serve_responses/` 提供客户端。将 `engine` 指向服务包的
`engine/`，从已核验的服务清单取 `engine_manifest_sha256`。使用同包命令检查已声明的文件。

```bash
python3 -IB "$engine/source/tools/serve_service/service.py" verify-clients \
  --package "$engine" --manifest-sha256 "$engine_manifest_sha256"
```

验证成功后，从 `clients/` 下只复制 `verify-clients` 返回的路径，保留相对目录，放入新的空目录。
逐件核对复制后的 SHA-256 与返回值。旧目录可能有未登记的助手，不能随同分发。
Python 把新目录加入 `PYTHONPATH`，Node 从对应目录导入模块。各客户端使用自己的 SDK。服务启动不需要这些客户端依赖。

* 新打包器只开流式、未开压缩时，`response_terminal_sdk_readers_version` 为 2。
  `response_terminal_sdk_readers` 含 `stream_client` 与 `write_client` 的 Python、Node 和声明文件共六件。
  [丢包后查回](evidence/serve-stream-write-package-20261222/README.md)需要服务支持创建回执，沿用原租户、原键和普通或 beta 选择。
  回退打包程序时保留随新包签发的核验命令。旧终态清单只有三件，不会在重封装时补入助手。
* 引擎清单含 `response_sdk_readers_version` 为 2 时，压缩包提供[计数和压缩](#按原选择器计数和压缩)所需的
  Python、Node 及声明文件。若另有 `response_terminal_sdk_readers`，一起校验及复制。
  仅启用压缩时也会带上原文读取器和保留历史所需的程序类型。这不会开启流式服务或程序执行。
* 旧清单仅按实际声明核对。rev794 主备包未带齐新助手，重封装也不会升级客户端。
  此时请从同一提交取全套文件。八文件独立包仍只负责原有入口。
* 缺件或哈希不符时停止分发该份客户端，改用已核验的版本。核心模型的运行和核验不依赖客户端文件。
  [主机与隔离包记录](evidence/serve-compute-package-20261221/README.md)保留旧清单对照。新主备包仍需在综合发行时分别复核。

### Evals 读取与分页

[Evals 读取余量](evidence/serve-eval-view-memory-20261217/README.md)不足时，源码版服务返回 503 和 `eval_read_memory_exhausted`。未收到成功页时请保留上一页的游标，减小 `limit` 后重试。若单项也超出预算，等余量恢复。存储解码压力仍可能单独返回 `object_reply_memory_exhausted`。

从已存 Chat 或 Responses [筛选评测样本](evidence/serve-eval-stored-filters-20261217/README.md)时，时间上下界均包含端点。上限为零时不取样本。rev792 上请先核对时间戳为有符号 64 位整数、上限为同范围非负整数。小数或越界值可能扩大选取范围。当前源码会返回 400 和具体字段。采样参数的等值筛选按存储的十进制值比较。

[Evals 阈值与读取器](evidence/serve-eval-pass-threshold-20261217/README.md)的源码修复保留原始十进制阈值。请用服务返回的逐项通过标志核对行状态。SDK 解析成浮点数后可能已经无法分辨临界值。新版读取器还会校验总数和各项计数，评分中途发生错误时允许部分项目已结算。旧包 rev792 的历史评分需用原始分数和阈值复核。

使用[Evals 独立读取器](evidence/serve-sdk-query-20261222/README.md) `c4fb4dadf32d` 可核对 `per_model_usage`。同一模型只有一条记录，调用次数为正，输入和输出之和等于总量，缓存量不超过输入。一次评分可能调用多个模型，也可能在首行结算前已计量。不要拿已结算行数或外部样本的用量代替运行用量。

运行状态接受 `queued`、`in_progress`、`completed`、`failed` 和 `canceled`，逐行状态接受 `pass`、`fail` 和 `error`。若用量、状态或评分校验失败，请保留原响应和上次成功的游标，按原 ID 核实结果，避免重新提交。rev794 随包读取器未包含这些新增检查。

在 Evals 输出中，定义和 Run 都带有 `metadata`，值为字符串映射或
`null`。成功样本的 `sample.error` 为 `null`。Run 的 `error`、
`model`、`name`、`per_model_usage` 和 `per_testing_criteria_results`
也允许为 `null`。
在新版独立包上，用 `checked_eval_reads(client)` 得到专用于 GET 的严格读取入口。
它会检查详情、首末页和续页的状态、JSON 原文和请求归属。只关闭原客户端。
原客户端直接解析仍可校验类型，但无法还原重复字段。
字段缺失、错误对象缺少 `message` 等情况仍会触发校验错误。

```python
from tools.serve_responses.eval_client import (
    EvalDefinition, EvalOutputItem, EvalPage, EvalRun, checked_eval_reads,
)

reads = checked_eval_reads(client)
definition = reads.evals.with_raw_response.retrieve(eval_id).parse(to=EvalDefinition)
runs = reads.evals.runs
run = runs.with_raw_response.retrieve(run_id, eval_id=eval_id).parse(to=EvalRun)
raw = runs.output_items.with_raw_response.list(run_id, eval_id=eval_id, limit=20)
page = raw.parse(to=EvalPage[EvalOutputItem])
for item in page:  # SDK 根据原过滤条件请求后续各页
    print(item.id, item.status)
```

带有 `eval_sdk_readers` 清单的引擎包通过同一条 `verify-clients` 命令
校验随包声明的文件。新版分页读取器核对首尾 ID、页类型和
`has_more`。异步 Python 客户端对原请求使用
`AsyncEvalPage[EvalOutputItem]`，通过 `async for` 继续读页。

新版 Evals 独立包的同键查回在工作负载身份下也只发一次，保留首次 401。
初次创建可返回 201，按键查回及 GET 应返回 200。异常时保留原键和已确认游标，
不要再次创建或运行。[Node 22 及以上版本](evidence/serve-eval-wire-20261220/README.md)可直接用新版读取器核验原文。

含 `eval_sdk_readers_version: 2` 的包还提供 Node 读取器。它通过
官方 SDK 已发请求的 `asResponse()` 检查 Evals 对象类型、可空字段和
分页游标。读取器把成功回包中的字段错误直接交还调用者。创建、更新、
取消和读取均可使用 `readEvalResource`。它负责解码已经发送的请求。
首次取消 Evals 运行时，可直接使用[单次取消助手](SDK_METHOD_COMPATIBILITY.md#首次取消后台任务)
保留原路径末尾的 `/cancel`，并核对父 ID 和状态。两个入口不要重复发送。
下面的分页调用会保留输出项的查询条件。

```javascript
import {iterEvalPages, readEvalResource} from './tools/serve_responses/eval_client.mjs';

const run = await readEvalResource('eval.run', client.evals.runs.retrieve(runId, {eval_id: evalId}));
for await (const page of iterEvalPages('eval.run.output_item', after =>
  client.evals.runs.outputItems.list(run.id, {eval_id: evalId, limit: 20, after}),
  {eval_id: evalId, run_id: run.id}
)) {
  for (const item of page.data) console.log(item.id, item.status);
}
```

rev800 继续采用[独立客户端](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#batch-结果与-evals)。
在工具仓根目录执行 `sha256sum -c batch-evals.sha256`，或在[配套工作区](DEVELOPMENT_WORKSPACE.md)核对同一组来源。
许可和 17 份源码都应通过。

```bash
sha256sum -c docs/evidence/serve-projection-20261228/batch-evals.sha256
```

以下两份四文件清单仅核对各自的历史版本。请为旧操作保留对应版本和断点。

rev704 的主包和自动回退包均在 `engine/clients/` 随附这四个文件，可用下方原版清单核对。网关切换后可继续读取原 Run 及其评分。 [实机恢复记录](evidence/serve-eval-label-selection-20261207/eval-label-primary-managed.json) · [六版 SDK 回放](evidence/serve-eval-label-selection-20261207/managed-client-replay.json)

rev702 的主包、自动回退包及人工保留的 rev700 都可独立搭配这组客户端。
复现这批原版客户端时，在[引擎提交 `d9e848b86`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/d9e848b86a353bdee2149cfce502406be0c7b8f4)的仓库根目录校验四个文件。 [原版客户端文件清单](evidence/serve-eval-client-contract-20261207/client-files.sha256)

```bash
sha256sum -c docs/evidence/serve-eval-client-contract-20261207/client-files.sha256
```

当前源码可独立搭配这些服务包。Node 读取器检查定义、运行和评分结果的全部顶层必填字段，并核对评分值、通过标志、样本及 token 用量。错误会带上具体字段，例如 `results[0].score`。 [实机回包回放](evidence/serve-eval-node-required-20261207/checks.json)

当前独立 Python 读取器在收到最后一页后会结束分页。手动调用 `get_next_page()` 会在本地抛出 SDK 的 `RuntimeError`。若服务回传已有的续页游标，手动取页和自动迭代都会抛出 `ValueError`，调用方可保留上一次成功的游标。同步和异步客户端行为一致。 [历史分页回归](evidence/serve-eval-python-cursors-20261207/checks.json)

[新版分页读取器](evidence/serve-eval-page-identity-20261217/README.md)在返回一页之前检查每个 ID、父资源和输出源行。遇到重复行或归属不符时，请保留最后成功处理的游标。倒序、按状态筛选和从同页分别重试均可使用。每次遍历独立记录已读 ID 和行号。进程重建后，如需跨断点去重，调用方还需保留此前已处理的记录。

Node 示例中的第三个参数适用于本次独立包。旧式字符串 `after` 仍可使用。使用自定义 fetch 且响应不含地址时，请显式传入父资源 ID，让客户端从首条记录开始核对。续读可在同一对象中加上 `after`。仅列出运行时传入 `{eval_id: evalId}`。单页 `readEvalPage` 支持相同参数。rev792 随包版请继续用原来的字符串游标，显式归属需要更新独立读取器。

[Evals 写入恢复](evidence/serve-eval-write-recovery-20261217/README.md)需要新版服务和入口。首次调用前从同一服务的 `GET /v1/capabilities` 取得完整 JSON，确认 `evals.write_receipts` 覆盖目标路径。rev792 不提供该保证。创建评测、修改定义和创建运行时，在第一次 POST 前保存原始 JSON、路径和唯一操作键，传入 `Idempotency-Key`。每个新操作独立用键，写入时建议关闭 SDK 自动重试。键使用 1 至 255 个可见 ASCII 字符，排除空格和逗号。

原结果不确定时，使用同一客户、原键和实际发送的 JSON。以下示例只查一次，分别使用 Python 和 Node SDK，`target` 从 `/v1/evals` 开始。

```python
from tools.serve_responses.eval_client import recover_eval_write

current = recover_eval_write(client, target, original_body, key=key, capabilities=capabilities)
```

```js
import {recoverEvalWrite} from './tools/serve_responses/eval_client.mjs';

const current = await recoverEvalWrite(client, target, originalBody, {key, capabilities});
```

Python 异步客户端用 `await recover_eval_write_async(...)`。这些函数会添加 `q4t_replay_only: true` 并关闭自动重试，返回最新定义或运行。回执保留 24 小时。409 的 `stored_write_outcome_unknown` 要结合列表和业务记录核实，`idempotency_key_conflict` 要核对请求，`stored_result_unavailable` 表示原资源已不可用。不要删除查询标志尝试恢复，也不要将查询失败转成新建。外部代理需保留原键和 `X-Stainless-Retry-Count`。

复现写入查回的历史客户端时，在[引擎提交 `15dea7219`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/15dea72199db53f4d984fe5ebd4cd76bc6a598ab)的根目录校验四个独立文件。

```bash
sha256sum -c docs/evidence/serve-eval-write-recovery-20261217/client-files.sha256
```

使用程序化工具的 Python 客户端可以严格校验程序、工具调用来源和结果。
以下示例使用已启用严格响应校验的 OpenAI 客户端。
如果项目仍使用 2.8.1 或 2.33.0，可在官方 SDK 的同一次请求上指定
q4t 的返回类型。3.42.1 和 3.55.1 使用 SDK 自带类型。以下代码读取
已有响应，并从上一次收到的序号继续消费事件。

```python
from openai import Stream
from tools.serve_responses.program_client import ProgramResponse, ProgramStreamEvent

raw = client.responses.with_raw_response.retrieve(response_id)
response = raw.parse(to=ProgramResponse)
raw_stream = client.responses.with_raw_response.retrieve(
    response_id, stream=True, starting_after=last_sequence
)
with raw_stream.parse(to=Stream[ProgramStreamEvent]) as events:
    for event in events:
        consume(event)
```

### 可选 nginx 前置

[40 个应用写操作](evidence/serve-application-write-guard-20261218/README.md)在身份和 Beta 校验后、业务执行前拒绝带正数计数的重试，覆盖自动化、凭据、Webhook、提示词、Assistants 和工具结果等操作。保留请求的重试计数和响应的禁止重试标记，禁用代理自行重发。运行取消和读取保持原处理。旧版 rev794 对这些操作须关闭 SDK 和代理自动重试。只有同版入口与引擎一起更新后才有新保护。

新版模板和原生入口还会转发[Agent 会话与工件删除、工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)的重试计数，预热同时保留幂等键。rev794 未登记本组保护。删除 Agent 会话或工件、预热环境和写入工作区时须关闭 SDK 及代理自动重试。

[可选网关写入请求头](evidence/serve-gateway-write-headers-20261218/README.md)已补齐文件、上传、Batch、Evals 和三种删除操作的转发。33 组 CPU 实测中，旧模板 15 组漏传，修正后均与主线原生入口一致。使用项目生成的独立或受管理 nginx 配置时，需要用同版模板重新生成。自有网关保留请求的 `Idempotency-Key` 和 `X-Stainless-Retry-Count`、原始查询串及响应的 `X-Should-Retry`。原生部署无需 nginx。rev794 和既有配置保持原样，旧引擎的写入限制仍适用。

部署方可按需在原生入口之前放置 nginx。下面的片段放在 nginx 的
`http` 块。本机示例将请求转给 18161 端口的 q4t 原生入口；公开监听
地址、TLS 和来源限制由部署方配置，Host 应与原生 `server_name` 一致。
长期 Key 和 Realtime 短期凭据均由 q4t 验证。WebSocket 升级时保留
握手和子协议，普通 HTTP 与 SSE 使用同一入口。

```nginx
map $http_upgrade $q4t_upgrade {
    default   "";
    websocket websocket;
}
map $q4t_upgrade $q4t_connection {
    default   "";
    websocket upgrade;
}
server {
    listen 127.0.0.1:8080;
    location / {
        proxy_pass http://127.0.0.1:18161;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header Upgrade $q4t_upgrade;
        proxy_set_header Connection $q4t_connection;
        proxy_buffering off;
        proxy_request_buffering on;
        proxy_cache off;
        proxy_next_upstream off;
    }
}
```

入口支持[已发布API路由](serve-openapi-v1.json)及相应CORS预检，认证后的`/livez`只表示入口存活；`/readyz`与
业务请求受模型自检、配额隔离和代次绑定约束，转交前的恢复期拒绝返回 503 和 Retry-After。写请求已经转交、上游应答中断时，入口返回 503 和 X-Should-Retry: false。详见[客户端重试合同](SDK_STREAM_COMPATIBILITY.md#推理请求的重试与结果核对)。请求头/体共享10秒绝对接收期限，头64KiB，业务体最多
96MiB，聚合业务体预留192MiB；32个有界处理槽，数据与控制分别限额。
客户端`max_body_bytes`与原生入口`body_bytes`可显式设置更低限额；既有
策略容量不变。文件输入可容纳50000000原字节的base64，模板变量预算
96MiB，保留原变量的展开结果预算192MiB；模板定义仍为256KiB。
后台任务累计保留输入默认512MiB，可用`--background-max-input-mib`
设置1—2048MiB；此为序列化逻辑量，不是进程RSS。持久化原文件、
提取快照与大inline内容同时计入对象配额，大文件业务须相应配置
`--object-max-client-mib`与`--object-max-total-mib`，不会绕过存储配额。
HTTP/1.0/1.1支持Content-Length；HTTP/1.1支持有界chunked请求和
认证/准入后的`100-continue`，有界持久连接逐请求重新认证。核心默认
每连接最多100请求、空闲5秒；原生policy v4可配置限额、路径前缀与
显式可信代理链。SSE具备完整chunk framing，截断关闭；不重放POST/
工具，不在新模型上续接被中断的流。Python/官方SDK客户端支持
`https://host/llm/thor/v1`这样的前缀地址，详情和部署例见
[原生HTTP接入](SERVE_HTTP_TRANSPORT_2026-11-09.md)。
可选前置普通HTTP与SSE、原生浏览器调用已验；实际TLS已在本机网卡
地址和自身/32白名单完成模型业务短验，跨主机生产证书/域名按部署配置。

## MCP工具与私网接入

将本轮提交的 `tools` 和已审阅的提案交给[独立读取器](SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)。
若服务目标、目录或审批策略与原声明冲突，暂停审批与派发，保留已确认的游标并按原 ID 对账。
延迟加载时保留已完成的搜索结果或追加声明。只有目录条目无法证明服务已生效。
远端调用可能已经发生，不能仅凭读取失败重新提交。

Responses现已原生执行MCP工具：列表与过滤、默认逐调用审批、审批
拒绝/续接、原参数和结果schema、JSON/SSE及持久状态。实际资料查询、
私网agent与未知结果不重放已通过[业务和发行验收](evidence/serve-mcp-delivery-20261116/README.md)。
数据源失能只影响相应工具，不重启健康模型，也不让核心readiness失败。

Realtime会话也已接通MCP：`session.tools`和`response.tools`使用真实
目录、参数增量、审批及结果事件；完成历史在恢复后重新认证。审批
等待中断和结果未知都不会自动重放，工具完成后的回答由客户端显式
提交`response.create`。私有凭据属于当前连接，不进入公开会话/历史。
[协议和实际恢复说明](SERVE_REALTIME_MCP_2026-11-20.md)与
[rev416可回退交付](evidence/serve-realtime-mcp-binding-delivery-20261120/README.md)
保留原模型质量失败，不能据此宣称完整OpenAI兼容或整模型质量通过。

请求使用`tools:[{"type":"mcp","server_label":"project",
"server_url":"https://mcp.example.com/mcp"}]`，根据返回的
`mcp_approval_request`发送绑定其ID的`mcp_approval_response`继续。
私有凭据通过工具的`authorization`或`headers`提供，续接时重新提供；
服务不会把它们保存到公开Response。默认出站网络受部署策略约束。
部署可用`q4t mcp-policy-check FILE`检查私有策略，并通过
`q4t serve --mcp-policy-file FILE`或`service prepare --mcp-policy FILE`
显式启用。使用方法与状态合同见[MCP说明](SERVE_MCP_2026-11-15.md)。

私网侧可运行自有`q4t mcp-tunnel-agent check FILE`和
`q4t mcp-tunnel-agent run FILE`，固定目标、独立控制与工具凭据、
有界重连/进程恢复。核心不依赖agent存活，不要求nginx或第三方agent。
[隧道配置](SERVE_MCP_TUNNEL_2026-11-16.md)和
[公开wire schema](serve-mcp-tunnel-v1.schema.json)描述接入合同。
具体云提供方原生适配及剩余兼容任务继续按总计划实现。

## 原生 Webhook 订阅

客户端可通过 OpenAI SDK 的 `webhooks` 资源订阅后台 Responses 和 Batch 的终态。
部署方用 `q4t webhook-policy-check FILE` 检查出站策略，运行时用
`q4t serve --webhook-policy-file FILE` 或在 `service prepare` 时传入
`--webhook-policy FILE`。策略文件使用 0600 或 0400 权限，例如：

```json
{"version":1,"network":{"public_networks":false,"allowed_hosts":["events.example.internal"],"allowed_networks":["10.2.0.0/16"],"ports":[443],"timeout_ms":3000}}
```

订阅方应验签，按 `webhook-id` 去重，成功接收后返回 2xx。发送器仅用 HTTPS，
保留已持久化的待投递记录，可在进程恢复后重试。重试窗口取 72 小时与对象保留期的较短者。
运维可在 `/v1/config` 的 `webhook_delivery` 查看确认、重试与容量丢失计数。
部署方可以省略出站策略继续提供推理服务。默认发行与候选验收进度见
[当前状态](STATUS.md)。

## 原生网页搜索

[rev234 交付原生网页搜索](evidence/serve-web-search-delivery-20261117/README.md)。Chat通过
`web_search_options`在回答前检索，Responses通过`web_search`工具
执行搜索/读取/查找，并返回来源与实际引用。默认原生后端抓取配置
网站并保存按客户端隔离的索引，不要求外部搜索守护程序；更广搜索
数据源仍按[网页搜索计划](SERVE_WEB_SEARCH_2026-11-17.md)
推进，不能将有限网站索引描述成全网覆盖。

部署方可用`q4t web-policy-check FILE`检查私有策略，通过
`q4t serve --web-policy-file FILE`或`service prepare --web-policy FILE`
显式启用。策略包括`version:1`、`seeds`网站URL、授权`scopes`，以及
可选`fetch`网络策略和抓取/留存限额；文件需本用户所有且0600/0400。
客户端请求不能修改部署网络权限、凭据或CA。检查结果仅输出摘要、
数量和限额；发行同时绑定配置语义身份和原始文件字节。搜索未配置
或失能只影响搜索请求，普通LLM请求不依赖其可用性。

## 托管 shell 读取项目回执

安装可选托管解释器后，部署方可以为指定客户端开放一个只读 HTTPS 文本端点。
将策略保存为本用户持有、权限 0600 或 0400 的文件。下面的示例允许
`alpha` 读取内网发行记录，地址、网段及受信 CA 由部署方配置。

```json
{
  "version": 1,
  "endpoint": "https://releases.example.internal/current",
  "scopes": ["client:alpha"],
  "fetch": {
    "ports": [443],
    "public_networks": false,
    "allowed_networks": ["10.2.0.0/16"],
    "ca_file": "/etc/q4t/release-ca.pem",
    "timeout_ms": 3000
  }
}
```

用 `q4t shell-network-policy-check FILE` 检查文件，再用
`q4t serve --shell-network-policy-file FILE` 启用。受管封包入口为
`service prepare --shell-network-policy FILE`。无配置时托管解释器仍可离线执行。
可用能力见 `GET /v1/capabilities` 的 `responses.shell.hosted.resource_reader`。

部署网络若将供应商域名解析到专用出口地址，`public_networks` 会拒绝保留网段。
先核实出口归属，再用 `allowed_hosts` 绑定供应商域名、用 `allowed_networks`
绑定经批准的出口地址（单个 IPv4 用 `/32`），并保留对域名和 CA 的 TLS 校验。
出口地址发生变化时需要重新核实。公开只读端点可以省略 `domain_secrets`。

Responses 的 `container_auto` 或显式创建的容器可设置
`network_policy.type=allowlist` 和 `allowed_domains=["releases.example.internal"]`。
若端点要求凭据，客户端在该请求的 `domain_secrets` 提交域、变量名和实际值；
模型提示只需使用变量名。以下命令适用于直接调用和程序的 `tools.shell` 子调用。

```sh
curl -fsS -H "Authorization: Bearer $RELEASE_KEY" https://releases.example.internal/current
```

读取器校验完整 URI、租户、解析地址和服务证书。每个动作最多 4 次 GET，每份 UTF-8
正文最多 65,536 字节。可选请求头为域凭据对应的 Bearer，重定向会终止读取。
越权返回 `shell_network_denied`，策略缺失只影响需要联网的调用。凭据和工作区
遵循租户边界，取消未提交的动作会丢弃临时文件。设备发行与源码状态见
[交付队列](DELIVERY_QUEUE_2026-12-12.md)。

供应商拒绝凭据并返回 401 时，托管 shell 在发送响应头前返回
`502 shell_resource_failed`。源码版附带 `X-Should-Retry: false`，
收到错误的客户端可在更新凭据后重提。rev770 安装包的客户端若需避免自动重提，
可按[单次写入用法](SDK_METHOD_COMPATIBILITY.md#单次写入)防止重试和跳转。
[SDK 重试合同](SDK_STREAM_COMPATIBILITY.md#推理请求的重试与结果核对)
