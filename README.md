# Qwen4-Thor

[部署和验收范围](docs/DELIVERY_QUEUE_2026-12-12.md) · [文档导航](docs/README.md) · [工程治理](docs/ENGINEERING_GOVERNANCE.md)

在 NVIDIA Jetson AGX Thor (SM110a, Blackwell) 上为
[Qwen3.8-Flash-Next](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream)
构建的原生 C++23 (host + device, CUDA 13.3) 推理引擎与应用服务。
可直接运行 `q4t serve`，也可用 `q4t service` 管理带原生入口、进程监护和回退的服务包。

[构建](#构建) · [直接运行与参数](#使用) · [托管服务](#原生服务入口与可选前置) ·
[设备登记](docs/STATUS.md#当前实际默认) · [接口矩阵](docs/APPLICATION_SERVICE.md#api-兼容矩阵) ·
[客户端版本](docs/SDK_METHOD_COMPATIBILITY.md) · [待办与验收](docs/DELIVERY_QUEUE_2026-12-12.md)

**PLE SSD Stream** 在主干第 2 层（从 0 计为 1）使用 51.2 GB FP8
n-gram 嵌入表。Linux `io_uring` 按需读取本地 NVMe 页面，避免主动常驻
约 47.68 GiB 的整表。主机等待读取和行重排完成后，再异步上传到 GPU。
文件页缓存、页池、pinned staging 和 GPU scratch 都占统一RAM；
读取是否被已提交GPU工作掩盖取决于实际调度，不保证固定重叠比例。


## 能力概览

| 入口 | 能做什么 | 使用前核对 |
|---|---|---|
| 原生引擎 | 文本生成、图像与视频理解、工具调用、结构化输出 | `serve` 默认只监听 127.0.0.1:8000，视觉输入需 `--allow-media` |
| 应用接口 | Chat、Responses、文件与检索、Batch、Assistants、Agents、实时会话等 | [发行 OpenAPI](docs/serve-openapi-bundle-v1.json)列出接口声明。[SDK 记录](docs/SDK_METHOD_COMPATIBILITY.md)列出实测组合。音频、检索和外部工具各有配置条件 |
| 托管服务 | 原生鉴权、可选 TLS、配额、故障恢复、版本回退 | [登记包和回退包](docs/STATUS.md#当前实际默认)分别核验。控制面需要 Python，nginx 与 systemd 可选 |

模型上限、开发测试容量和设备配置分别记录。模型配置上限为 262144 token，
下文的 208896 是单流测试配置。部署时以[实际选中的服务包](docs/STATUS.md#当前实际默认)
和容量配置为准。
[已验范围与保留限制](docs/DELIVERY_QUEUE_2026-12-12.md#当前有限队列)包括尚缺后端的媒体方法、
整服务物理内存上限和待实跑的 24 小时长稳。

[注册音色](docs/evidence/serve-voice-delivery-20261119/README.md)已进入默认：
真实授权与样本核验、Speech/Chat输出、历史、客户隔离与撤销，并验证
原生入口及整包恢复。已有音色可[仅启用Base合成](docs/evidence/serve-voice-consumer-business-20261119/README.md)，
沿用原对象存储和客户ID，不要求注册用ASR/VAD/speaker；新登记需启用
这些后端。[参考音频 ICL 与实时转录](docs/evidence/serve-icl-realtime-delivery-20261119/README.md)
已有发行记录，语音听感与相似度仍待人工验收。

独立 Guardian 与原生服务入口已完成[有界验收交付](docs/SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)：
默认包无需nginx/systemd即可提供Bearer鉴权、JSON/SSE及模型/控制器/
入口恢复；辅助监控故障保留健康业务，恢复预算和停止意图持久化。
原生恢复151项不同CPU与3启动/18Chat真实短验通过，nginx仅可选前置。
后续[原生TLS/浏览器交付](docs/SERVE_NATIVE_ACCESS_2026-11-08.md)新增
71项不同CPU及1启动/6Chat；支持IPv4/IPv6、证书轮换、mTLS与CORS。
本机托管入口为 `build/q4t service`，状态目录为 `build/service-native-state`。
`build/q4t serve` 直接运行模型。[原生生命周期](docs/SERVE_NATIVE_LIFECYCLE_2026-11-09.md)
提供容量配置、check/status/reload/stop 与持久发布/续接/旧代回退。
默认程序、包和元数据由发布事务共同选择；开发构建使用独立
`.q4t-work/` 目录，避免覆盖已管理的 `build/q4t`。Python控制面依赖仍保留，
长稳由用户实跑；其余兼容/恢复任务持续按总计划推进，旧包可回退。

当前默认程序（身份见[STATUS](docs/STATUS.md)）已包含工具/推理输出解析、JSON/SSE、带ID工具
历史、按序system/developer、参与者name及refusal回填和
`/v1/capabilities`能力/模板身份查询。消息profile为
`qwen3.8-openai-v4`，无需人为补充user消息；实现与真实SDK验收见
[消息输入交付](docs/SERVE_CHAT_INPUT_2026-11-08.md)。完整OpenAI协议
的剩余任务继续按总计划实现。

Responses 的 `truncation:auto` 已接入实际模板、分词与容量规划，
保留当前任务和工具调用组，持久历史保持完整；前台 JSON/SSE、后台
及真实文档工具闭环已验，见[实现与交付](docs/SERVE_RESPONSES_ADVANCED_2026-11-09.md)。
`reasoning.summary` 的 concise/detailed/auto 已由本机模型独立生成真实摘要，
提供 summary item/SSE、持久回放与后台执行；共用剩余输出预算和取消，
额外模型输入/输出计入 usage/TPM，外部请求只计一次 RPM。没有实际推理
时不伪造摘要。认证加密状态已交付；实际压缩/compact 的业务已验，
发布身份及后续 Prompt/缓存/策略任务继续以该计划和 STATUS 为准。
本地版本化 Prompt 已通过针对性 CPU 和真实业务并交付；客户端可通过
`prompt:{id,version,variables}`引用，省略版本时在请求提交时固定当前默认。
原生注册接口与使用边界见上述计划，当前已交付默认身份以 STATUS 为准。

[标准生成参数](docs/SERVE_SAMPLING_2026-11-08.md)已交付：temperature/
top_p、seed、presence/frequency penalty、logit_bias、n=1..128及真实
logprobs/top_logprobs；多choice共用请求/配额并逐项执行，JSON/SSE
可重组。Chat默认temperature=1，显式temperature=0且无附加采样约束
时保留greedy/MTP。采样使用目标logits的CPU实现，未作性能优化主张；
[prediction](docs/SERVE_PREDICTION_2026-11-08.md)目标验证、回滚与
accepted/rejected usage已交付；其余接口与组合按总计划继续实现。
[Chat样式与流式合同](docs/SERVE_CHAT_CONTRACT_PARITY_2026-11-16.md)已交付：
`reasoning_effort`支持none/minimal/low/medium/high/xhigh/max/null，缺省/null
为medium；none关闭原生thinking。`verbosity`的low/medium/high/null映射
实际提示，不承诺固定答案长度或计算量。流式delta默认带obfuscation，
可用`stream_options.include_obfuscation: false`关闭；padding不计token，
正文、工具参数及usage由客户端正常重组。
[标准输入归属合同](docs/SERVE_INPUT_ATTRIBUTION_2026-11-16.md)已交付：Chat
`safety_identifier`支持string/null且限128个Unicode字符，只按客户端
作用域记录摘要，不改变鉴权或提示；`service_tier`返回实际执行的default。
Responses新请求省略/null推理级别为medium，旧queued任务恢复保留原有效
级别和归属；具体默认及回退身份以STATUS为准。
[Chat 提示缓存](src/server/prompt_cache_policy.cpp)默认采用隐式模式。
需要精确控制时，在请求顶层传 `"prompt_cache_options":{"mode":"explicit"}`，
在内容块上加 `"prompt_cache_breakpoint":{"mode":"explicit","ttl":"30m"}`。
显式模式没有断点时不读写提示缓存。Chat 请求级 TTL 为 30m，断点可选 30m 或 12h。
从 1024 token 起匹配，查找最近 80 个合格边界，每次最多写入 4 处。
缓存按客户端和键隔离，usage 报告实际恢复量。
[媒体状态复用](docs/evidence/serve-media-state-cache-delivery-20261117/README.md)
还核对内容、完整视觉块及位置。原生 `prefix_cache_scope` 不能与标准控制混用。
[工具选择与增量流](docs/SERVE_TOOL_STREAM_2026-11-08.md)支持
allowed_tools和严格/多调用的逐片参数；仅成功终态及EOF后执行工具。
`messages`默认解析；`parse_response: false`保留原始输出，`prompt`
始终为raw。none / required / named、禁止多调用、strict工具参数和
有限JSON Schema已验，受约束请求仍普通解码，完整校验后发布SSE内容，
已验证的停止串与缓存组合见下文。单槽媒体可与文本MTP共同加载，有视觉token的请求
使用目标模型普通解码，见[托管视觉交付](docs/evidence/serve-managed-vision-delivery-20261116/README.md)。
范围见[应用兼容矩阵](docs/APPLICATION_SERVICE.md)。
固定12KiB严格复制输出的真实TCP取消/写截止及后续恢复已验，见
[限定结果](docs/SERVE_STRICT_TRANSPORT_RESULT_2026-11-03.md)；生成仍可能因
token预算不足而失败，canonical分词长度不构成生成上限。

启动增加metadata前、模型分配前、ready前的可用内存检查；默认2GiB
余量、绕过方式及[Thor四类分配计量](docs/SERVE_STARTUP_MEMORY_RESULT_2026-11-03.md)
均有实际证据。可用量快照不是预留，cgroup限制不覆盖全部CUDA物理RAM。

助手历史同时带有 `reasoning` 和 `reasoning_content` 时，一个为字符串、另一个为
`null` 的组合在 rev782 可能被审核或 Evals 漏读。旧包请只回传有值的字段，或使用新版
Python、Node 源码客户端构造下一轮。rev784 的两份包均包含该修复。 [验证记录](docs/evidence/serve-history-alias-projection-20261214/README.md)

`reasoning_field`可选择`reasoning`或默认`reasoning_content`；
`include_reasoning: false`隐藏已解析的推理正文，计算和usage不变。
这两个选项只支持parsed messages。历史推理字段别名、流式字段稳定、
真实只读工具回填及安装HTTP通过，见[本批结果与回退](docs/SERVE_STAGE_B2A_RESULT_2026-11-03.md)。
`thinking_token_budget`现支持parsed messages的精确整数/null，耗尽后以真实
控制token闭合并转入答案；总输出预算优先，usage分别记录自然与强制token。
预算、MTP回退、工具/schema及缓存恢复见[本批交付](docs/SERVE_THINKING_HTTP_RESULT_2026-11-03.md)；
接口示例见[messages客户端](docs/AGENT_TOOL_CLIENT_2026-11-02.md)。
`stop`支持字符串或最多4串，每串256 UTF-8字节；null/[]禁用。
跨token与MTP批的停止串/尾部不会发布，JSON/SSE共用匹配，usage计至触发
停止的token。可与工具或 JSON 约束、私有和共享缓存组合使用。截断后可见值仍须通过
终态校验，残缺的工具调用不会交给客户端执行。
[组合验收与回退](docs/evidence/serve-stop-combinations-delivery-20261117/README.md)。
`POST /v1/chat/preflight`只读返回实际token数量、输出预算和合格槽位，
`GET /v1/config`提供有效配置与来源；预检不会预留资源或保证生成成功。
媒体展开预检见[视觉v1](docs/VISION_SERVICE_V1.md)；原文本包装格式与[真实验证证据](docs/SERVE_PREFLIGHT_RESULT_2026-11-03.md)已公开。
`--max-inflight-requests`配置chat/preflight共同准入上限，
`--max-queued-requests`配置slot等候上限。准备完成后按容量适配FIFO授予
槽位，队列满时拒绝等待，空闲小槽仍可供不阻碍先来请求的小请求使用；
[真实队列、取消/工具恢复与回退证据](docs/SERVE_ADMISSION_RESULT_2026-11-03.md)。
接收拒绝与首次写失败分别用固定原因计数并关联trace日志；body额度
耗尽返回`body_capacity_exhausted`。写超时、取消与断连可分别定位，
计数范围及[真实HTTP/工具恢复证据](docs/SERVE_OBSERVABILITY_RESULT_2026-11-03.md)已公开。
最新验收限完整head，旧subset证据不自动扩张到新候选。
内存准入默认在全局MemAvailable低于2048MiB或读数失效时拒绝新工作，
达到2560MiB恢复，readyz同步；进行中的生成继续。可配置门限与恢复
余量，详见[限定业务验收与边界](docs/SERVE_MEMORY_ADMISSION_RESULT_2026-11-03.md)。
这是提前准入，不是物理RAM硬限额或OOM保证。
登记时的运行意图见[设备状态](docs/STATUS.md#当前实际默认)。可用资源和实际运行状态需在使用时核对。

- **文本推理**: 48 层完整 forward (36 linear_attention + 12 full_attention),
  MoE 专家使用 NVFP4 W4A4，其他路径含 BF16/FP32；Paged KV cache、greedy 与实际采样生成
- **多模态**: 27 层 ViT、独立HF数值参考、3D MRoPE；`image_url`、私有
  `video_frames` 及 MP4、MOV、WebM、MKV 文件输入。直接 serve 使用
  `--allow-media --max-seq 1`；当前托管包已启用，文本保留MTP，视觉请求
  走目标模型普通解码。实际视频、工具、冻结历史和自动恢复已验；
  正交旋转/镜像、像素比例、仿射和有限透视已校正，视频high细节可用；
  图像/视频私有缓存已交付，其余格式/后端继续补齐，硬解码和视觉并发未扩展。
  [几何校正与回退](docs/evidence/serve-video-affine-delivery-20261117/README.md) · [MKV 验收](docs/evidence/serve-matroska-input-20261214/README.md)
- **MTP 推测解码**: 默认开启 T>1 batch verifier（k=3），`--no-mtp` 回退；
  默认使用完整草稿 head，`--mtp-subset-head DIR` 显式启用已验收的
  65536 行 BF16 独立草稿 head；当前合同、质量与性能边界见 STATUS
- **历史 suffix 草稿**: `--mtp-suffix` 显式启用固定 k3 历史匹配，适用于
  greedy 文本，可与两种草稿 head 配合；支持单流及已验收的1长＋3短agent
  配置。重复场景净收益、保护负点与本次用户接受范围见
  [长短agent接受决定](docs/MTP_SUFFIX_AGENT_ACCEPTANCE_2026-10-27.md)
- **完整会话缓存**: 显式`--session-cache-dir DIR`加请求`session_id`，保存
  完整目标/草稿状态到有界SSD缓存；工具等待期间释放执行槽，槽位被其他
  请求使用后可恢复原前缀。同进程长会话范围与成本见
  [会话缓存交付](docs/SESSION_CACHE_RESULT_2026-10-27.md)
- **专家SSD卸载**: 默认全部专家驻留，非零`--moe-resident-slots`
  显式启用配置的device槽位与SSD后备读取。Thor主机内存和GPU共用
  DRAM，CPU缓存不构成容量卸载；中转、缓存与工作集均计入统一RAM。
  与PLE是不同机制，offload研究不等于默认MTP验收，见
  [SSD offload合同](docs/SSD_OFFLOAD_CONTRACT.md)
- **连续批处理**: token 级打包、多请求调度；已完成有界槽位和生命周期
  验证，不能据此保证所有路径均不存在状态污染
- **长上下文**: 流式 top-k QSA；当前正式单流评估覆盖 1K、4K、8K、44K、
  200K，历史 262K 运行记录不代替当前发布验收
- **资源管理**: 启动内存预算、auto-length、运行时 preflight，以及由
  配置/张量形状推导的设备预留与所有权核对；受测热缓存启动已完成
  [有界可靠性交付](docs/STARTUP_DELIVERY_2026-10-21.md)。不保证任意
  配置或异常输入不 OOM，媒体解压等预算仍待完善
- **HTTP API**: OpenAI 风格 chat/completions 流式/非流式接口，以及模型、
  健康、指标和取消接口；支持采样、多choice和token概率，剩余OpenAI
  参数/接口按总计划继续实现
- **验证边界**: 已有数值缺陷修复、状态/故障测试和五档 HTTP 性能参考。
  [首版私有文本部署](docs/RELEASE_TEXT_V1_2026-09-28.md)已验收；
  公网多租户与业务SLA另行验收。当前结论见 [STATUS](docs/STATUS.md)，
  已知缺陷与未覆盖项见[交付队列](docs/DELIVERY_QUEUE_2026-12-12.md)

## 原生服务入口与可选前置

原生服务现已支持[密钥轮换/撤销、动态客户端限额和重启用量交接](docs/SERVE_ACCESS_CONTROL_2026-11-09.md#操作入口)。
配置修改区分持久提交与运行中实际生效；辅助文件失能保留已生效策略，
正常停止可精确交接，未知交接等待完整配额窗口。兼容包切换保留当前
密钥、限额和用量，迁移后不能恢复旧静态Key包。默认服务保持停止，
TLS和外部前置按部署需要选择；[实际交付证据](docs/evidence/serve-access-delivery-20261109/README.md)
与其余未完成总任务分别记录。

受管默认包已支持[实测轻量配置的自动降级与恢复](docs/SERVE_ADAPTIVE_PROFILES_2026-11-11.md)：
可靠RAM压力下关闭MTP，保持原上下文、媒体、工具、schema和专用嵌入能力；
恢复需持续余量、冷却及持久预算。`service profiles-status`查询当前选择。
NVML/日志/指标失能不触发切档，原设备故障保护保持。

受管包已支持[已验旧服务版本的有界自动回退](docs/SERVE_VERSION_RECOVERY_2026-11-11.md)：
确认的代码致命退出经整树清理、独立设备探测和资格核对后，最多
回退一次；固定 Guardian 保持原启动预算、客户端用量及停止意图。
`service version-status`查询当前周期、实际 payload 和已用额度。
辅助依赖失能不触发版本切换，回退版再失败进入持久保护。可回退发布
及人工整包回退见[当前交付](docs/evidence/serve-root-delivery-20261116/README.md)。
人工回退根也保留原生outer及该根最后持久化的恢复周期；往返不重置
消费、故障和预算。`service status/observe`显示当前恢复等待角色、原因
和剩余时间。冷启动/资源与宿主组合仍按总计划继续。

### 核对实际执行的服务管理代码

发行包中的 `bundle/engine/q4t service` 从 `bundle/manifest.json` 验证并加载管理代码。默认程序先查找其实际可执行文件目录下的 `service/manifest.json`。独立管理程序使用相邻的 `service-tools/current/manifest.json`。`--package` 选择操作的目标包，管理代码的来源由调用的可执行文件位置决定。

配额策略升级前，可用原主包和回退包的记录复核两份管理程序。将下列变量设为 rev748 与 rev750 的配对目录、待核验的服务包及其发行清单摘要。同一条命令可分别检查主包与回退包。[包身份与实机升级回执](docs/evidence/serve-quota-profile-migration-20261211/installed-managers.json)

```bash
python3 -IB docs/evidence/serve-quota-profile-migration-20261211/verify.py "$rev748_pair" "$rev750_pair" \
  --manager-package "$service_package" --manager-sha256 "$manifest_sha256"
```

默认包已包含[原生保留管理](docs/SERVE_NATIVE_MAINTENANCE_2026-11-17.md)：
`service maintenance-status --state build/service-native-state`查询发布意图、
发布目录和版本登记的容量及受保护记录。维护须STOPPED，显式选择1—4项，
先生成计划，再按计划SHA256归档或恢复；原始包/证据不删除，恢复预算不重置。
两代已审查历史计划可由新入口原样恢复。[实际交付与回退证据](docs/evidence/serve-native-maintenance-delivery-20261117/README.md)。

新`service prepare`默认选择原生入口，显式提供`--native-ingress`
所指的`q4t-ingress`及构建来源回执；不探测、复制或启动nginx。
`--ingress-mode nginx --nginx PATH`仅保留显式旧网关模式。直接运行
`build/q4t serve`保持原含义，服务封装由Guardian管理入口与模型生命周期。
默认保持loopback策略；原生TLS/LAN、mTLS/本地CRL、换证和CORS已
完成针对性验收，按部署配置选择启用。标准API与其他接入缺口继续按
[当前总计划](docs/SERVE_MASTER_PLAN_2026-11-08.md)实现。当前控制器/
journal仍使用Python，必要的CUDA、系统与模型依赖不变。
日志阻塞隔离见[R01交付](docs/SERVE_OBSERVATION_IO_2026-11-08.md)，
原生入口既有能力见[交付说明](docs/SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)。

首次v4接入包、实际模型TLS短验、凭据管理与回退见
[原生接入交付](docs/SERVE_NATIVE_ACCESS_2026-11-08.md)。
TLS与认证加密状态使用系统OpenSSL 3，不复制nginx代码，也不随包携带nginx。
构建默认启用`Q4T_ENABLE_NATIVE_TLS=ON`，需要匹配的OpenSSL 3开发头
文件及系统运行库；可用`-DQ4T_ENABLE_NATIVE_TLS=OFF`构建明文入口。
运行时TLS入口按需加载libssl/libcrypto；引擎的加密状态、密钥操作和
Uploads可选MD5按需加载libcrypto，普通Chat/Responses不依赖其可用性。
原生文件获取在独立子进程内按需加载同一系统libssl，
不调用外部下载服务；文件输入已通过针对性CPU和真实PDF/表格/历史业务并交付，
见[文件输入发行](docs/evidence/serve-file-inputs-delivery-20261110/README.md)。

当前发行提供`serve --file-input-policy-file FILE`及纯CPU
`q4t file-input-policy-check FILE`；文件需当前用户所有、0600或0400，
最小配置为`{"version":1}`，可覆盖获取策略、各解析域预算及表格准备
输出上限。`service prepare --file-input-policy FILE`将策略封入发行包，
`/v1/config`的`file_inputs`报告实际数值与SHA，不泄露私有地址或路径。
请求不能覆盖部署策略；网络或codec故障只失败依赖该功能的请求。
完整参数、累计预算与发行回退说明见上述文件输入计划。
关闭TLS仍需OpenSSL开发头以构建加密状态功能。缺库或坏证书不会
回退明文、停止或重启健康模型。OpenSSL按其Apache-2.0许可使用，
项目依据其官方API实现传输与AES-256-GCM，未移植其他服务器源码。

PDF解析通过独立受限进程调用系统
[Poppler](https://poppler.freedesktop.org/)的`pdfinfo`、`pdftotext`和
`pdftoppm`，使用标准输入输出提取文字与全部页面图像。q4t不链接或
随包分发这些GPL工具；本机组件版本24.02.0，许可随系统包保存在
`/usr/share/doc/poppler-utils/copyright`。只在PDF请求时启动，缺失、
超时或异常只失败该请求；普通文本服务不依赖它们。需要Linux
Landlock ABI4及seccomp支持，不能用无隔离执行作为回退。实际PDF文本/页图API与跨版本业务已验，见
[文件输入发行](docs/evidence/serve-file-inputs-delivery-20261110/README.md)。

Office容器底座在独立worker内按需加载系统libarchive 13/libxml2 2，
构建需`libarchive-dev`与`libxml2-dev`头文件。原生适配采用内存ZIP
读取及禁用外部实体的XML读取，进入纯内存沙箱后解析；不解压到主机
目录。系统包分别保留BSD与MIT等原始许可（见其copyright文件），
q4t没有复制这些库源码或随包分发库。OpenXML/ODF内容和原生RTF解析
已做针对性CPU验证；RTF代码页仅在解析子进程通过系统libc的iconv
预加载，实际未使用的代码页缺失不影响其他文档。

原生网页搜索复用同一系统libxml2，在网页解析子进程预加载
HTML接口后进入现有纯内存seccomp沙箱，再读取网页字节。禁止打开
文件、建立网络、创建进程及可执行内存；不执行网页脚本，不添加
外部常驻程序。库不可用只失败相关网页请求。持久索引和 Chat、Responses
接入已交付，部署需[显式配置网页搜索策略](#原生网页搜索)。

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
[测试来源与MPL许可](tests/fixtures/file_adapters/README.md)。

WebP静态图片使用隔离子进程按需加载系统libwebpdecoder 3与zlib 1；
构建需要`libwebp-dev`、`zlib1g-dev`头文件。主进程仅校验容器和预算，
不链接这两个解码运行库；子进程采用固定系统路径、纯内存沙箱和既有
超时/取消/退出回收合同。原件、实际RGB PNG、库版本与SHA共同保存，
历史回放不重新依赖codec。缺库或解码失败只失败对应图片请求。
按[libwebp官方API](https://developers.google.com/speed/webp/docs/api)与
[RIFF容器规范](https://developers.google.com/speed/webp/docs/riff_container)
实现适配，未复制解码器代码；系统libwebp保留BSD及专利许可，zlib保留
zlib许可（本机`/usr/share/doc/libwebpdecoder3/copyright`和
`/usr/share/doc/zlib1g/copyright`）。WebP实际流式输入及相邻文件入口已通过
[针对性业务短验](docs/evidence/serve-prepared-source-business-20261116/README.md)。

HEVC Main 可通过 MP4（hvc1）和带 `ftyp` 的 QuickTime MOV（hev1）输入，AV1 已验证 WebM 和 MP4。通过 Responses 的 `input_file` 提交文件或文件 ID。能力端点 `/v1/capabilities` 的 `file_inputs.native_video` 列出编译支持，每个请求另行检查本机 GStreamer 软件插件。HEVC 使用 `h265parse` 与 `libde265dec`，AV1 使用 `av1parse` 与 `av1dec`。Thor 上缺失对应插件或 Main Intra 配置无法协商时，该请求返回 503 `file_video_dependency_unavailable`。 [容器与解码对照](docs/evidence/serve-video-software-codecs-20261211/cpu.json) · [原生业务](docs/evidence/serve-video-software-codecs-20261211/device.json)

rev782 两份包可从末帧的可靠时间区间确定已录完的 VP8、VP9 WebM 时长。继续使用 rev780 时，文件需要带封装总时长。缺少可靠末帧结束时间的输入会返回 400。[使用边界和读回](docs/evidence/serve-webm-timeline-20261214/README.md)

rev784 两份包和源码版可把已录完的 MKV 作为 Responses 的 `input_file` 提交。先检查 `file_inputs.native_video.containers` 中有 `mkv`，使用 `video/matroska` 上传文件或传入内联数据。仅含音频的 MKV 和未知 EBML 类型返回 400 `invalid_file_video`。rev782 尚未声明该能力，这两类文件在旧包上可能等到超时。[已验证的编码与输入方式](docs/evidence/serve-matroska-input-20261214/README.md)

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
[可回退发行](docs/evidence/serve-video-geometry-delivery-20261116/README.md)
保留媒体主轻及整树版本恢复；正交旋转/镜像和非方形像素已有原件
JSON/SSE与恢复后的冻结视频验收。rev244补齐有界缩放、斜切及非直角
旋转和v4冻结历史。视频文件或帧入口可显式选择`detail=high`，每帧
至少65536像素，预算不足拒绝；auto/low保持原参考数值。原小尺寸
默认模式的质量失败仍保留，不能保证所有视频都能正确回答。
[本次交付](docs/evidence/serve-video-affine-delivery-20261117/README.md)
覆盖真实JSON/SSE、主轻及保留控制组合；rev254进一步补齐非单位齐次比例与有限透视，
[原生整数像素变换/v5冻结重放](docs/evidence/serve-video-projective-delivery-20261117/README.md)
已经实际验证并可回退交付。多轨、裁剪画布和其余格式继续实现。
详见[原生视频计划](docs/SERVE_NATIVE_VIDEO_INPUT_2026-11-16.md)。

Responses可通过`include:["reasoning.encrypted_content"]`取得本服务
签发的密文状态，用于无状态续聊或持久会话；绑定客户端、模型和模板。
原Qwen推理明文投影仍可见，这不等于整段响应或磁盘加密。
本机服务UID可用`q4t state-keys inspect|initialize|rotate
--object-store-dir ABS_DIR`管理密钥；轮换要求`--expected-revision N`，
旧密钥仅通过`--retire KEY_ID`显式退役，无需重启模型。
详见[加密状态与管理边界](docs/SERVE_RESPONSES_ADVANCED_2026-11-09.md#a073-原生密钥运维接入)。

应用状态的原生留存管理使用 `q4t state-retention inspect
--object-store-dir ABS_DIR`。自动过期清理保护未结束任务及仍被引用的
状态；永久孤立条目默认保留，可明确用 `--item-created-before UNIX_SECONDS`
选择创建时间更早的条目。确认计划后，以相同条件运行 `collect
--expected-plan SHA256`；每批最多128个同客户端对象，变化返回冲突，
丢回执时重新inspect，不盲目重试。无需重启模型；`--offline`只用于
可独占的停服目录。详见[留存治理](docs/SERVE_APPLICATION_RETENTION_2026-11-10.md)。

原生Files提供`POST/GET /v1/files`、`GET/DELETE /v1/files/{id}`和
`GET /v1/files/{id}/content`，兼容官方SDK multipart上传与原字节下载，
按客户端隔离并持久保存。单File协议上限512MiB（batch输入200MiB），
部署文件/普通body与存储限额分别生效；上传不整文件缓存到RAM。
较大文件需显式配置私有客户端策略v4的`max_file_body_bytes`及原生
入口策略v5的`file_body_bytes`，未升级配置保持原容量，不隐式扩大。
Files默认batch留存30天，其余永久，可用`expires_after`明确覆盖。
用法/安全旧包迁移见[客户端容量](docs/SERVE_ACCESS_CONTROL_2026-11-09.md)，
[业务及发行证据](docs/evidence/serve-files-delivery-20261110/README.md)。
Uploads已提供原生创建、分块、顺序/MD5完成及取消，生成标准File；重复Part保持原字节，取消有独立准入/内存，见[交付证据](docs/evidence/serve-uploads-delivery-20261110/README.md)。默认部署容量保持，较大Part需显式配置。
模型原生file_id/file_data/file_url内容消费已完成实际PDF/表格和历史
复用验收，见[交付记录](docs/evidence/serve-file-inputs-delivery-20261110/README.md)。
原生Batch提供创建、查询、列表、取消及完整JSONL结果文件，当前
Chat Completions、Completions、Responses和Moderations四类执行已交付；后台
Responses等待原任务终态和资源排空，在线/Batch使用独立分钟配额。
结构化失败与取消保存实际用量，重启不重放已开始且结果不明的行。
新审核任务回退使用已登记的61649847包，保留审核执行器、原任务和
结果；[最新交付记录](docs/evidence/serve-moderations-delivery-20261111/README.md)
列出身份。其余四类Batch后端及完整多模态接口仍按总计划继续实现。

`POST /v1/moderations`及官方SDK `moderations.create()`提供原生审核：
字符串数组逐项返回结果，文本/图像内容数组合并审核，返回本地实际
模型的完整13类分数、分类和适用输入。每请求1RPM，各分类步骤累计
计入TPM，失败或取消不发布部分成功。图像使用`--allow-media
--max-seq 1`配置；当前托管包已启用，文本MTP保持。分数为本地模型估计，
实际良性/威胁与图像短验见[业务证据](docs/evidence/serve-moderations-business-20261111/README.md)。

标准`POST /v1/responses/input_tokens`与SDK
`responses.inputTokens.count()`已通过计数与真实生成usage业务短验。
它按本模型真实模板/分词和媒体展开计数，可读取当前客户端的历史与
加密状态，接受空请求；不生成、不写会话、不消耗生成RPM/TPM。
结果为初始输入，不包含后续摘要/审核等派生步骤。可用
`personality:"friendly"|"pragmatic"`选择本模型实际提示风格；原生
Responses生成也接受此字段，以保持计数与生成同源。

上下文压缩可在 Responses 请求指定
`context_management:[{"type":"compaction","compact_threshold":4096}]`，
或用末尾 `{"type":"compaction_trigger"}` 显式触发。阈值按实际模板/
媒体展开 token 计量，省略时取模型上下文的4/5；实际记忆模型步骤共享
原请求预算、取消和配额，自动记忆最多使用输出上限的一半且不超过512。
`POST /v1/responses/compact` 使用配置默认输出预算，返回保留用户消息
及认证密文的下一输入窗口，可将 `output` 原样作为后续 `input`。
原始持久历史不删除；截断、无法缩短或认证失败均返回具体错误，
无可压缩项不编造模型用量。入口原生支持这两种模式，无需外部网关。

Python 客户端压缩历史后，可用同一客户身份把整个窗口传给下一次
Responses 调用。下面的函数使用既有的 OpenAI 客户端和完整对话历史。

```python
def continue_from_compact_window(client, model, history, next_question):
    raw = client.responses.with_raw_response.compact(model=model, input=history)
    window = raw.http_response.json()
    return client.responses.create(
        model=model,
        input=[*window["output"], {"role": "user", "content": next_question}],
    )
```

官方 Python SDK 2.33.0 和 3.55.1 的内置严格返回类型遇到窗口中保留的
用户消息会报类型错误。上述函数直接读取 HTTP JSON，保留消息 ID、文件和
已处理的工具决定。需要逐字段类型校验的客户端可使用仓库里的
[CompactWindow 类型](tools/serve_responses/compact_client.py)，通过
`client.post("/responses/compact", cast_to=CompactWindow, body=...)`
读取，并将 `window.to_dict()["output"]` 用于后续请求。
[双版本类型验证](docs/evidence/serve-compact-window-identities-20261127/typed-client.json)
和[原生 TLS 续答记录](docs/evidence/serve-compact-window-identities-20261127/business.json)。

从 SDK 2.8.1 的客户端也可以用上面的 `client.post` 调用读取压缩窗口。
读取器会保留历史 MCP 错误的原始表示，包括字符串和结构化对象。
两种历史格式及文件、图像窗口已在四个 SDK 版本核对。[版本与回放记录](docs/evidence/serve-program-sdk-reader-20261127/packaged-readers.json)

含 `response_sdk_readers` 清单的服务包在 `engine/clients/` 中提供对应
Python 模块。将下列路径替换为实际服务包目录和随包登记的引擎清单摘要，
验证后可把 `clients/` 目录复制到客户端，并加入其 `PYTHONPATH`。
只有使用读取器的客户端需要安装 OpenAI Python SDK。

```bash
python3 -IB "$engine/source/tools/serve_service/service.py" verify-clients \
  --package "$engine" --manifest-sha256 "$engine_manifest_sha256"
```

在 Evals 输出中，定义和 Run 都带有 `metadata`，值为字符串映射或
`null`。成功样本的 `sample.error` 为 `null`。Run 的 `error`、
`model`、`name`、`per_model_usage` 和 `per_testing_criteria_results`
也允许为 `null`。
开启严格响应校验的 Python 客户端可以用以下类型读取这些字段。
字段缺失、错误对象缺少 `message` 等情况仍会触发校验错误。

```python
from tools.serve_responses.eval_client import EvalDefinition, EvalOutputItem, EvalPage, EvalRun

definition = client.evals.with_raw_response.retrieve(eval_id).parse(to=EvalDefinition)
runs = client.evals.runs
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

含 `eval_sdk_readers_version: 2` 的包还提供 Node 读取器。它通过
官方 SDK 已发请求的 `asResponse()` 检查 Evals 对象类型、可空字段和
分页游标。读取器把成功回包中的字段错误直接交还调用者。创建、更新、
取消和读取均可使用 `readEvalResource`。下面的分页调用会保留输出项的查询条件。

```javascript
import {iterEvalPages, readEvalResource} from './tools/serve_responses/eval_client.mjs';

const run = await readEvalResource('eval.run', client.evals.runs.retrieve(runId, {eval_id: evalId}));
for await (const page of iterEvalPages('eval.run.output_item', after =>
  client.evals.runs.outputItems.list(run.id, {eval_id: evalId, limit: 20, after})
)) {
  for (const item of page.data) console.log(item.id, item.status);
}
```

rev704 的主包和自动回退包均在 `engine/clients/` 随附这四个文件，可用下方原版清单核对。网关切换后可继续读取原 Run 及其评分。 [实机恢复记录](docs/evidence/serve-eval-label-selection-20261207/eval-label-primary-managed.json) · [六版 SDK 回放](docs/evidence/serve-eval-label-selection-20261207/managed-client-replay.json)

rev702 的主包、自动回退包及人工保留的 rev700 都可独立搭配这组客户端。
复现这批原版客户端时，在对应源码版本的仓库根目录校验四个文件。 [原版客户端文件清单](docs/evidence/serve-eval-client-contract-20261207/client-files.sha256)

```bash
sha256sum -c docs/evidence/serve-eval-client-contract-20261207/client-files.sha256
```

当前源码可独立搭配这些服务包。Node 读取器检查定义、运行和评分结果的全部顶层必填字段，并核对评分值、通过标志、样本及 token 用量。错误会带上具体字段，例如 `results[0].score`。 [实机回包回放](docs/evidence/serve-eval-node-required-20261207/checks.json)

当前独立 Python 读取器在收到最后一页后会结束分页。手动调用 `get_next_page()` 会在本地抛出 SDK 的 `RuntimeError`。若服务回传已有的续页游标，手动取页和自动迭代都会抛出 `ValueError`，调用方可保留上一次成功的游标。同步和异步客户端行为一致。在当前源码根目录用下面的清单校验四个独立文件。 [分页回归](docs/evidence/serve-eval-python-cursors-20261207/checks.json)

```bash
sha256sum -c docs/evidence/serve-eval-python-cursors-20261207/client-files.sha256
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

入口支持[已发布API路由](docs/serve-openapi-v1.json)及相应CORS预检，认证后的`/livez`只表示入口存活；`/readyz`与
业务请求受模型自检、配额隔离和代次绑定约束，转交前的恢复期拒绝返回 503 和 Retry-After。写请求已经转交、上游应答中断时，入口返回 503 和 X-Should-Retry: false。详见[客户端重试合同](docs/SDK_STREAM_COMPATIBILITY.md#推理请求的重试与结果核对)。请求头/体共享10秒绝对接收期限，头64KiB，业务体最多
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
[原生HTTP接入](docs/SERVE_HTTP_TRANSPORT_2026-11-09.md)。
可选前置普通HTTP与SSE、原生浏览器调用已验；实际TLS已在本机网卡
地址和自身/32白名单完成模型业务短验，跨主机生产证书/域名按部署配置。

## MCP工具与私网接入

Responses现已原生执行MCP工具：列表与过滤、默认逐调用审批、审批
拒绝/续接、原参数和结果schema、JSON/SSE及持久状态。实际资料查询、
私网agent与未知结果不重放已通过[业务和发行验收](docs/evidence/serve-mcp-delivery-20261116/README.md)。
数据源失能只影响相应工具，不重启健康模型，也不让核心readiness失败。

Realtime会话也已接通MCP：`session.tools`和`response.tools`使用真实
目录、参数增量、审批及结果事件；完成历史在恢复后重新认证。审批
等待中断和结果未知都不会自动重放，工具完成后的回答由客户端显式
提交`response.create`。私有凭据属于当前连接，不进入公开会话/历史。
[协议和实际恢复说明](docs/SERVE_REALTIME_MCP_2026-11-20.md)与
[rev416可回退交付](docs/evidence/serve-realtime-mcp-binding-delivery-20261120/README.md)
保留原模型质量失败，不能据此宣称完整OpenAI兼容或整模型质量通过。

请求使用`tools:[{"type":"mcp","server_label":"project",
"server_url":"https://mcp.example.com/mcp"}]`，根据返回的
`mcp_approval_request`发送绑定其ID的`mcp_approval_response`继续。
私有凭据通过工具的`authorization`或`headers`提供，续接时重新提供；
服务不会把它们保存到公开Response。默认出站网络受部署策略约束。
部署可用`q4t mcp-policy-check FILE`检查私有策略，并通过
`q4t serve --mcp-policy-file FILE`或`service prepare --mcp-policy FILE`
显式启用。使用方法与状态合同见[MCP说明](docs/SERVE_MCP_2026-11-15.md)。

私网侧可运行自有`q4t mcp-tunnel-agent check FILE`和
`q4t mcp-tunnel-agent run FILE`，固定目标、独立控制与工具凭据、
有界重连/进程恢复。核心不依赖agent存活，不要求nginx或第三方agent。
[隧道配置](docs/SERVE_MCP_TUNNEL_2026-11-16.md)和
[公开wire schema](docs/serve-mcp-tunnel-v1.schema.json)描述接入合同。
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
[当前状态](docs/STATUS.md)。

## 原生网页搜索

[rev234 交付原生网页搜索](docs/evidence/serve-web-search-delivery-20261117/README.md)。Chat通过
`web_search_options`在回答前检索，Responses通过`web_search`工具
执行搜索/读取/查找，并返回来源与实际引用。默认原生后端抓取配置
网站并保存按客户端隔离的索引，不要求外部搜索守护程序；更广搜索
数据源仍按[网页搜索计划](docs/SERVE_WEB_SEARCH_2026-11-17.md)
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
[交付队列](docs/DELIVERY_QUEUE_2026-12-12.md)。

供应商拒绝凭据并返回 401 时，托管 shell 在发送响应头前返回
`502 shell_resource_failed`。源码版附带 `X-Should-Retry: false`，
收到错误的客户端可在更新凭据后重提。rev770 安装包的客户端若需避免自动重提，
可对该请求设置 Python `max_retries=0` 或 Node `maxRetries: 0`。
[SDK 重试合同](docs/SDK_STREAM_COMPATIBILITY.md#推理请求的重试与结果核对)

## 目标模型

- 架构: `qwen4_exp` (48 层: 36 linear_attention + 12 full_attention)
- MoE: 512 专家/层, top-10 路由 + shared expert, NVFP4 W4A4 量化
- 注意力: GQA 24Q/2KV, head_dim 256, MRoPE (interleaved)
- PLE: 每 token 16 次确定性查找, FP8 行 160 字节, 51.2 GB sidecar
- MTP: 1 层 full_attention 推测解码
- 视觉: 27 层 ViT (图像/视频输入)
- 模型配置最大上下文: 262144 token；当前正式 HTTP 矩阵最大名义档为 204800

## 硬件目标

| 项 | 值 |
|---|---|
| GPU | NVIDIA Thor, SM110a, 20 SM |
| 内存 | LPDDR5X 统一内存，本机 Linux 报告的 MemTotal 约 122.9 GiB |
| CPU | 14 核 ARM Neoverse V3AE |
| 存储 | NVMe SSD |
| 工具链 | CUDA 13.3, CMake 4.0+ (pip 装 4.4.3), g++-14 (apt) (aarch64) |

## 构建

下面的开发构建及直接运行示例使用 `.q4t-work/dev-build`。在已部署设备上，
`build/q4t` 可能链接到正在管理的版本，不能用开发构建覆盖。开发验证按
[设备互斥约定](AGENTS.md#硬性约定)让整个阶段持有同一租约。

```bash
# 要求: CMake >= 4.0 (CMAKE_CUDA_STANDARD 23 仅在 4.x 映射 nvcc --std=c++23)
#   pip install --user --break-system-packages cmake==4.4.3
# 要求: g++-14 (nvcc 的 --std=c++23 需 host 编译器支持, GCC 13 会静默忽略)
#   sudo apt-get install g++-14 pkg-config liburing-dev libicu-dev \
#     libssl-dev libarchive-dev libxml2-dev libreofficekit-dev libwebp-dev zlib1g-dev
# custom grammar构建另需rustc >= 1.65（本机使用固定1.90.0）；不要求cargo
cmake -S . -B .q4t-work/dev-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CUDA_HOST_COMPILER=g++-14 \
  -DQ4T_CUDA_ARCHITECTURES=110a -DQ4T_ENABLE_XGRAMMAR=ON
cmake --build .q4t-work/dev-build --parallel

# 开发测试（默认SKIP也非零退出；发布范围与入口见tools/release）
python3 tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/manual-tests/lease -- \
  ctest --test-dir .q4t-work/dev-build --output-on-failure
```

## 使用

以下示例分别运行，均使用上一步构建的程序。开发验证时用
[GPU 独占工具](tools/evalscope/README.md#跨会话-gpu-独占2026-10-16)
包住整个阶段的驱动程序，覆盖启动、请求和停止。直接运行服务不会启动 Guardian。

构建参数 ON 复现当前默认的工具控制 / 结构化输出能力，并拉取固定
XGrammar C++ 及 regex-syntax 0.8.8 源码依赖（归档和源码摘要校验）。
后者由 rustc 静态编译，只在已有隔离工作器内准备 custom regex/Lark；
不需要部署 Rust 工具链或增加外部服务。许可随包保留于
[依赖声明](third_party/licenses/structured_output/README.md)。
CMake 选项自身默认 OFF，公共 host 构建不联网；
OFF 构建遇到需要约束的请求会明确拒绝，不降级为普通生成。

```bash
# 版本与硬件探测
./.q4t-work/dev-build/q4t version
./.q4t-work/dev-build/q4t probe

# 独立 CLI 生成路径；不属于下述 HTTP MTP 验收范围
./.q4t-work/dev-build/q4t generate "用一句话解释统一内存。" --max-tokens 32

# 文本单流测试配置。默认加载 MTP k=3
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896
# 普通 decode 回退：在上述 serve 命令末尾添加 --no-mtp
# 显式启用历史 suffix：在上述 serve 命令末尾添加 --mtp-suffix

# 显式使用已交付的 65536 行 BF16 独立草稿 head；仍为单流 MTP k=3
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896 \
  --mtp-subset-head .q4t-work/sha2-startup-20261023/delivery-package/artifact

# agent：1个长槽＋3个短槽；完整head，显式开启suffix
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 --mtp-suffix
# 子集head：在该命令末尾添加上面的 --mtp-subset-head DIR
```

以上命令从仓库根运行。子集示例使用本机保留的交付产物；该目录包含
`head.bf16`、`token_ids.bin` 和 `manifest.json`，不随 Git 克隆下载。
其他机器需准备与模型及 tokenizer 匹配的产物，并将参数替换为实际目录；
产物生成方法和固定候选边界见[转换工具说明](tools/mtp_subset/README.md)。

`serve` 默认加载 MTP。Chat 默认 `temperature=1`，会走采样路径。
要使用推测解码，选择纯文本、`temperature=0`、无惩罚、无 logit_bias、
不请求 logprobs 的普通生成。视觉、结构化约束和 prediction 等请求使用目标模型。
[请求分支](src/server/chat_generation.cpp)还会检查运行时资源。

下表列出[直接启动的默认值](include/q4t/server/server_options.h)与[参数限制](src/server/server_options.cpp)。

| 参数 | 默认值 / 行为 |
|---|---|
| `--host` / `--port` | `127.0.0.1` / `8000`；host 接受数字 IPv4 |
| `--max-seq` | `1` |
| `--max-inflight-requests` | 省略为max(32,2×有效槽数)；显式1..4096，共享chat/preflight，含准备/等待/输出 |
| `--max-queued-requests` | 省略为max(0,有效inflight−有效槽数)；显式0..4096且不超过inflight，0表示不等待 |
| `--seq-capacities` | 默认等长槽；显式逗号列表为每槽输入＋输出容量，须与max-seq/max-len匹配，预算不足时拒绝；推荐agent布局见上例 |
| `--max-prefill` | `0` 表示使用模型默认 `2048`；可显式设至 `8192` |
| `--max-len` | `0`，默认预算开启时自动推导有效长度 |
| `--max-tokens` | 请求省略输出上限时使用 `256` |
| `--mtp` / `--no-mtp` / `--mtp-k` | MTP 默认开，k 默认 `3`；serve 接受 k=1..16，验收仅覆盖 k=3 |
| `--mtp-subset-head DIR` | 默认不启用，草稿使用完整 head；指定产物目录启用固定 65536 行 BF16 子集，要求 MTP 开启且 k=3 |
| `--mtp-suffix` | 默认关闭；要求文本、greedy、MTP k=3、有效max-len≤262144，可配合完整或子集 head；交付覆盖单流及上述4槽布局 |
| `--session-cache-dir DIR` | 默认关闭。开启后用 `session_id` 选取私有会话，同进程最多 8 项、24 GiB SSD、30 分钟 TTL。显式缓存目录的组合限制见[完整会话缓存](#完整会话缓存) |
| `--prefix-cache-dir DIR` | 覆盖前缀缓存目录。省略时仍尝试打开应用对象目录加 `-prompt-cache` 后缀的目录。标准提示缓存和原生共享前缀共用 8 项、8 GiB 的池 |
| `--prefix-cache-checkpoints N,...` | 默认8192,32768,65536；1～4个严格递增的1024～131072边界，请求用prefix_cache_write_tokens选择最多一个写点 |
| `--request-deadline-ms` | `1200000`（20分钟）；含等待槽位和生成，显式范围1000～10800000；客户端超时需匹配 |
| `--allow-media` | 直接启动默认关闭。开启时要求单槽、启用预算、无专家卸载或路由追踪。可共同加载文本 MTP，含视觉 token 的请求使用普通解码 |
| `--embedding-model-dir` | 可选固定Qwen3-Embedding-0.6B资产绝对路径；原生执行，32～1024维、每条最多8192 token，独立延迟加载/健康，不要求外部推理服务 |
| `--mem-fraction` | `0.90`，启动分配估算占总内存的比例，不是物理预留 |
| `--cuda-allocation-limit-mib` | `auto`，生产wrapper请求字节额度为mem_fraction×MemTotal；0显式关闭，正整数指定MiB，独立于`--no-budget`。不覆盖DSO内部/host堆/driver/文件缓存/CUDA池保留，不是整机RAM硬限额；交付状态见STATUS |
| `--cuda-async-pool-limit-mib` | 默认 `0`，沿用设备分配策略。正整数（MiB）限制 q4t 链接的 `cudaMallocAsync` 私有池，例如 `1024` 表示 1 GiB。可在 `/v1/config` 中核对生效值。 [分配范围与监护配置](docs/SERVE_CUDA_QUOTA_INTEGRATION_2026-11-04.md#服务异步内存池) |
| `--require-cuda-mps` | 外部使用 CUDA MPS 时可显式要求连接。q4t 在加载权重前向 CUDA 驱动核实本进程的连接，缺失则退出。生效时 `/v1/config` 返回 `require_cuda_mps: true`。受管容量可用同名布尔字段绑定经验证的程序。设备分配限额由 MPS 单独配置，整服务物理内存上限仍待验。[Thor 实测和部署边界](docs/SERVE_RESOURCE_DOMAIN_2026-11-12.md#cuda-mps-客户端与主机内存) |
| `--owned-cuda-mps-limit-mib N` | 受管容量可写 `{"version":2,"owned_cuda_mps_limit_mib":98304}`。服务使用系统的 NVIDIA MPS 创建私有实例，按 MiB 设置本模型的 CUDA 客户端限额。原生程序需要随包启动器传入的私有连接。正常停止或模型退出后，监护者清理自己的驱动进程再释放租约。需要一次性预留设备内存的启动计划若超过此额度或 q4t 已配置的 CUDA 申请额度，会在首笔分配前报告所需字节及两项额度。主机内存另行计量。 [Thor 业务与故障验收](docs/evidence/serve-owned-mps-20261213/README.md) |
| `--owned-cuda-mps-next-client-limit-mib N` | 受管容量可同时指定 `"owned_cuda_mps_limit_mib":98304` 和 `"owned_cuda_mps_next_client_limit_mib":1`。首个模型保留原额度，随后每个客户端最多使用 N MiB，N 为正整数且不超过首个额度。省略时沿用原额度。当前 Thor 上 1 MiB 会拒绝新连接的进程。已连入的模型 PID 可以创建额外上下文，多个上下文共用该进程原有的额度。rev790 主备包均含这两个选项。整服务物理内存硬上限仍待验证。 [后续客户端](docs/evidence/serve-mps-aggregate-20261213/README.md) · [同进程上下文](docs/evidence/serve-mps-driver-budget-20261213/README.md) |
| `--startup-memory-headroom-mib` | `2048`，大分配前要求真实MemAvailable容纳估算总量及余量；元数据前/ready前复查余量，0禁用，`--no-budget`同时绕过此估算检查 |
| `--min-available-memory-mib` | `2048`，运行时全局内存准入门限；0显式禁用，独立于`--no-budget` |
| `--memory-recovery-margin-mib` | `512`，正数；关闭后需达到门限+余量才恢复；门限0时忽略 |
| `--moe-resident-slots` | `0`，所有专家驻留；非零启用按需驻留 |
| `--startup-plan` | 默认`auto`；`off`保留旧分配路径，`required`要求支持并启用预留计划 |

`--model-dir DIR` 可覆盖代码中的本机默认模型路径。完整参数解析见
[src/server/server_options.cpp](src/server/server_options.cpp)。当前 main 使用
T>1 batch verifier；`--mtp-verifier` 已移除，sequential 实现在历史提交
`7f6a69c` 中保留。当前交付与基线见 [STATUS](docs/STATUS.md)。

### 原生项目资料检索向量

显式配置`--embedding-model-dir /absolute/path/to/assets`后，
`/v1/models`增加`qwen3-embedding-0.6b`。固定资产提交、SHA和许可见
[专用嵌入说明](docs/SERVE_NATIVE_EMBEDDING_BACKEND_2026-11-11.md)。
`POST /v1/embeddings`使用该模型名即可；支持文本/文本数组、raw token
及矩阵，`encoding_format`为`float`或`base64`，可选`dimensions`为32～1024。
文本使用其训练分词器并追加EOS，raw token保持调用者输入；检索查询
需显式提供`Instruct: <检索任务>\nQuery: <问题>`，文档直接提供原文。
`/v1/batches`也支持该模型。默认生成模型的原始向量接口继续保留。

资产缺失或损坏只使专用嵌入端点降级；修复后5秒冷却期结束，下一
请求可在同进程恢复。Chat与readiness不依赖该资产，真实CUDA故障
仍触发设备保护。配置/健康分别见`/v1/config`的`native_embedding`
和`native_embedding_health`；资产及工作区计入Thor统一RAM。
真实检索、取消和重启证据见[业务短验](docs/evidence/serve-native-embedding-business-20261111/README.md)。

### 原生资料入库与 Responses 检索

配置上述专用嵌入资产及持久应用存储后，可通过标准 Files、Vector
Stores 和 Responses 接口完成资料查询。索引与查询在本机执行，无需
外部向量数据库；TLS 可使用原生入口。用独立 API Key 区分客户端，
文件、索引和结果均按客户端隔离。

```python
import os
from openai import OpenAI

client = OpenAI(base_url=os.environ["Q4T_BASE_URL"],
                api_key=os.environ["Q4T_API_KEY"])
with open("docs/SSD_OFFLOAD_CONTRACT.md", "rb") as source:
    document = client.files.create(file=source, purpose="user_data")
store = client.vector_stores.create(name="项目资料")
client.vector_stores.files.create_and_poll(
    vector_store_id=store.id, file_id=document.id)
response = client.responses.create(
    model="qwen3.8-flash-next", reasoning={"effort": "none"},
    max_output_tokens=256, max_tool_calls=1,
    tools=[{"type": "file_search", "vector_store_ids": [store.id]}],
    tool_choice={"type": "file_search"},
    include=["file_search_call.results"],
    input="按项目文档说明专家容量应卸载到哪里，并引用依据。")
print(response.output_text)
```

`Q4T_BASE_URL` 包含 `/v1`；私有 CA 按客户端证书配置使用，保持证书
校验。入库完成后再查询；`file_search_call.results` 返回实际检索片段，
回答中的 `file_citation` 绑定源文件。JSON/SSE、结构化答案及持久历史
使用同一执行链，历史回填不会再次执行已完成检索。当前交付、资源
上限与可回退证据见[原生检索说明](docs/SERVE_NATIVE_FILE_SEARCH_2026-11-12.md)。

Assistants 客户端可以从工具步骤增量读取检索 ID，从消息增量读取
`file_citation`。按 Unicode 字符截取消息的 `[start_index, end_index)`
即为引用正文。rev772 的主包和独立回退包已通过[受管业务验证](docs/evidence/serve-citations-provider-release-20261213/registration/managed.json)。
在四个已核验的 Python SDK 中，`on_tool_call_done` 会对同一 ID
重复回调。需要一次性处理结果时，可在 `on_run_step_done` 内取
`status == "completed"` 且 `step_details.type == "tool_calls"`
的步骤，再按调用 ID 处理。 [六版客户端与回调示例](docs/evidence/serve-assistant-search-citations-20261213/README.md)

### 独立草稿 head 与启动校验

`--mtp-subset-head` 是进程启动参数，不是 HTTP 请求参数。不能与
`--no-mtp` 或非 3 的 `--mtp-k` 同用。产物缺失、摘要或映射不合法时
明确启动失败，不静默改用完整 head。

移除该参数并重启即可回到完整草稿 head，MTP 仍开启；若要回到普通
decode，移除该参数后加 `--no-mtp`。这些切换不需要更换程序。
回退整个程序版本另见[两级回退包](docs/MTP_SUBSET_MAIN_MERGE_2026-10-23.md#两级回退包)。

子集只裁剪草稿投影，主模型完整 head 继续驻留，新增权重和映射
320.25 MiB；加载中转和文件页缓存另占统一 RAM。BF16 保持，但草稿
候选和投影舍入可能变化，不承诺任意输入输出无损。受测收益、质量
和资源边界见[有界验收](docs/MTP_SUBSET_RESUME_2026-10-23.md)。

SHA2 校验加速无需启动参数：支持时自动使用 ARM SHA2 指令，否则走
软件实现；源权重、tokenizer 和派生产物的完整 SHA-256 校验保留。
它减少子集加载时的校验耗时，不省略校验，也不改变 head 的默认选择。
实测启动成本见[SHA2 验收](docs/SHA2_STARTUP_2026-10-23.md)。

### 固定 k3 历史 suffix 草稿

在上面的完整 head 或子集 head 服务命令末尾添加 `--mtp-suffix`，即可
尝试从本请求已提交历史中取三个草稿 token。选定匹配至少32 token，
须通过数字格式过滤且首候选与已计算的d0一致；否则继续使用神经草稿。
候选使用完整词表的全局ID，不要求都属于65536行子集；仍经过目标模型
四行验证及接受前缀状态更新。索引不跨请求保存。

移除 `--mtp-suffix` 后重启即关闭该功能，不改变 head 选择。它不能与
`--no-mtp`、非3的k、`--allow-media` 或超过262144的容量
同用，不支持的组合启动失败。输出或上下文不足时沿用普通decode尾部。
`generate` 不接受该开关，其验收范围不随HTTP扩展。

每请求索引动态内存上限2MiB，共享按需token属性缓存上限256KiB，另计
对象、tokenizer临时分配和allocator成本。1长＋3短重复代码/文本的
E2E吞吐收益为完整head约1.98%/1.83%、子集约1.12%/1.05%；decode收益
分别约5.44%/5.22%、2.99%/2.85%。子集未达原3%decode目标，用户接受
本次实测收益与小幅保护负点；统计总体非劣未建立。旧单流短重复收益
属于旧程序身份的证据，不替代这些并发长输入测量。

上述4槽配置按输入加最大输出选择最小可用合适槽：最多一个活动请求
超过65536 token预算，其余三个最多65536（输出也占容量）。prefill暂存
以4096 token分块消费。执行槽仍为4个，解析/排队/生成请求总数上限32；
16/32突发只验证了短请求，不保证32个长请求的完成时限。单请求body
上限96MiB、全局body预算192MiB，超限仍会拒绝。长prefill会影响其他请求
TTFT，客户端须为排队留足超时。使用、回退及健康检查见
[长短agent交付记录](docs/MTP_SUFFIX_AGENT_DELIVERED_2026-10-27.md)。

### 完整会话缓存

为需要跨工具等待复用的长会话显式启用缓存：

```bash
install -d -m 700 .q4t-work/agent-session-cache
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 \
  --mtp-suffix --session-cache-dir .q4t-work/agent-session-cache
# 子集head另加：
# --mtp-subset-head .q4t-work/session-cache-20261027/delivery-package/artifact
```

需要私有缓存时，主代理和各子代理各自用 `secrets.token_hex(32)` 生成并保存
`session_id`（64 个小写十六进制字符）。同一会话串行复用这个 ID，每轮在请求
顶层传入，并提交包含新增工具结果的完整 `prompt` 或 `messages`。
普通短请求可省略 ID，此时不使用私有会话缓存，标准提示缓存
仍按自身策略生效。正常响应结束后释放执行槽。保存成功时，其他请求使用原槽
后，下一轮可以恢复到任意容量足够的槽。长于65536的请求仍只能使用长槽。

要稳定命中，客户端需保留原始模板文本及生成历史。本轮收益使用预渲染
`prompt`测量；`messages`恢复前也逐token检查，但模板会trim文本、重建
thinking和工具调用。带thinking的整段输出直接放回`content`可能被重复
包裹，结构化接入需保留响应选定的`reasoning_content`或`reasoning`、`content`和`tool_calls`。
历史被改写、压缩或模板选项改变时可能未命中并重新prefill。当前没有针对
某个agent SDK的即插即用适配验收。

检查响应的`usage.prompt_tokens_details.cached_tokens`；流式请求需同时传
`"stream_options":{"include_usage":true}`。大于0表示实际恢复的目标前缀
token 数，0 表示本次重新计算。此计数也可来自提示缓存。上述 k=3 请求走 MTP 时，
缓存保存最后一个完整 MTP 边界，最多 4 个旧
尾部输出token仍会重算。跨轮状态正确性以独立接受前缀参考和实际HTTP为准，
不承诺任意输入与fresh prefill位级相同。

首版同进程内最多8份快照、SSD总预算24GiB、30分钟TTL；淘汰/过期/进程
退出后正常重新prefill。目录需本用户私有0700、非tmpfs且支持O_DIRECT和
O_TMPFILE，匿名文件不会显示为普通缓存文件。新增RAM预算预留32MiB，
并不释放已分配GPU槽位内存。保存/恢复会占模型锁并影响其他请求等待。
显式指定任一缓存目录时不能同时启用路由追踪或专家卸载。开启 MTP 时还要求
k=3 和显式 `--seq-capacities`。关闭 MTP 或请求走普通解码时可使用目标模型快照，
其中媒体状态只能在完整视觉块边界复用。上例的 `--mtp-suffix` 仅适用于文本。
移除 `--session-cache-dir` 并重启即可关闭私有会话缓存，客户端同时停止传 ID。

受测1长＋3短两轮事务（含首次保存、其他请求占槽、恢复）的净耗时降低
27.5%～27.8%，恢复TTFT降低约95%；首轮写盘增加约8.8～9.4秒。数据是两种
head各一个代码/文本描述性配对，不保证任意agent工作流收益。完整结果、
保护负点、统计限制和回退见[会话缓存验收](docs/SESSION_CACHE_RESULT_2026-10-27.md)。

对于反复恢复、续写再保存的长会话，在启动命令前加
`Q4T_SESSION_INCREMENTAL=1`可显式减少重复快照写入；程序默认关闭，
公共池不受该开关影响，客户端参数不变。两head受测生命周期吞吐分别
+5.01%/+9.43%，再存约3.4秒、重复写入−96.97%；首次仍全量，首次事务
保留−1.97%/−1.83%/−0.62%观察值。见[增量保存交付与回退](docs/SESSION_INCREMENTAL_DELIVERED_2026-10-29.md)。

### 跨会话公共prefix共享

要同时启用suffix、完整会话缓存和公共prefix共享，按1长主agent＋3子代理
实际接入，见[完整启动与客户端示例](docs/AGENT_CACHE_INTEGRATION.md)。
其中包含可运行的5请求Python流程：主保存→三子并发只读→主等待后恢复，
以及token容量检查、ID生命周期、流式usage/EOF、取消和messages适配说明。

主 agent 和子代理需要复用完全相同的系统提示、工具定义或共同历史时，
可以显式选择共享池目录和可写入的前缀长度。以下是两种缓存并用的示例。

```bash
install -d -m 700 .q4t-work/agent-session-cache .q4t-work/agent-prefix-cache
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 \
  --mtp-suffix --session-cache-dir .q4t-work/agent-session-cache \
  --prefix-cache-dir .q4t-work/agent-prefix-cache \
  --prefix-cache-checkpoints 8192,32768,65536
# 子集head另加：
# --mtp-subset-head .q4t-work/prefix-seed-20261028/delivery-package/artifact
```

为同一可信共享组生成并保存`secrets.token_hex(32)`作为
`prefix_cache_scope`；不同组使用不同scope，各会话的`session_id`仍分别
生成。客户端仍发送完整历史，各agent专属角色提示放在公共token前缀之后。
这个scope是共享缓存的能力凭据，应像私有session ID一样保护。

源请求在顶层明确指定一个种子边界，例如：

```json
{
  "prefix_cache_scope": "同组共享的64个小写十六进制字符",
  "prefix_cache_write_tokens": 8192
}
```

子请求使用同一个scope，省略`prefix_cache_write_tokens`或设为0，只读复用。
示例scope需替换为实际生成的值；上述字段加入正常chat请求体即可。
源请求成功结束后才发布种子，提前到达的子请求可能未命中而正常prefill。
没有指定正边界的请求不会自动写公共缓存，已有相同种子不重复覆盖。
私有会话恢复优先；已跨过所选边界时跳过补种子，不为了保存重新计算。

公共长度可以配置，不锁死业务场景。`--prefix-cache-checkpoints`允许1～4个
1024～131072之间的边界；请求的正边界必须在此列表中，且小于实际输入
长度，否则400。业务输入长度仍由槽位/上下文容量约束，不必等于边界。
当前收益验收点是8K和32K，其他配置不自动取得相同收益保证。命中取最长
精确token前缀；相同可见文字在模板或token发生变化后可能miss。
通过`usage.prompt_tokens_details.cached_tokens`检查实际恢复长度，流式需
`"stream_options":{"include_usage":true}`。

公共池最多 8 项、8 GiB SSD、32 MiB RAM 预算（含 8 MiB staging）。
原生共享前缀 TTL 为 30 分钟，标准提示缓存另按请求策略处理。公共池和私有池
分别有界，同进程有效，重启、过期或淘汰后重新预填充。目录要求与
私有池一致。恢复复制完整状态到独立槽，不释放预分配槽内存，也不是GPU
KV页物理共享。保存/恢复占模型锁，未测混合负载的等待时间不作保证。
停止传递 `prefix_cache_scope` 和 `prefix_cache_write_tokens` 即可退出原生共享组。
移除 `--prefix-cache-dir` 和 `--prefix-cache-checkpoints` 只会恢复默认目录与边界。
若要让一次 Chat 请求跳过标准提示缓存，选择 `explicit` 且不设置断点。
私有 `session_id` 独立生效。

受测1长主agent＋3子代理、两种head的事务净耗时：共享8K缩短3.85%～6.90%，
共享32K缩短21.72%～23.19%，包含第一次种子保存。8K种子约368MB、保存
0.358～0.384秒；32K约1.125GB、保存1.103～3.706秒。五档保护仍有小幅负向
观察，总体统计非劣未建立；完整数值、RAM成本、接受边界及回退见
[显式种子验收](docs/PREFIX_SEED_RESULT_2026-10-28.md)。不自动打开缓存，
也不承诺任意agent SDK接入、任意前缀长度或32个长请求的延迟收益。

### 其他入口与验收范围

启动计划在`auto`下仅对明确不支持的模式在计划开始前选择旧路径；
元数据、预留或交付失败直接停止。支持范围与本次1K可靠性验证见
[正式交付记录](docs/STARTUP_DELIVERY_2026-10-21.md)，不代表新增长输入、
并发或性能优化结论。

`generate` 是另一套调用路径：输出上限默认 64，默认尝试加载 MTP，
接受 `--mtp`、`--mtp-k`、`--mtp-subset-head DIR`、`--max-prefill`、
`--model-dir`、`--max-tokens`，指定子集时同样要求 k=3，
**目前不接受 `--no-mtp`**；不能将 serve 的参数或验收直接套用到它。

冻结验收范围为本机 Thor、既定 checkpoint、纯文本 greedy、单流 k=3、
`--max-seq 1 --max-prefill 8192 --max-len 208896`，以及上述显式1长＋3短
agent配置。其他 CLI、媒体、并发布局或 k 值不随此矩阵取得验收。
T>1 与普通 decode 的舍入路径不同，遵守
[EVALUATION](docs/EVALUATION.md) 的 N=4 ULP 近 tie 合同；不承诺跨路径
逐位一致。默认监听 127.0.0.1。

性能评估使用 [tools/evalscope](tools/evalscope/README.md) 的真实 HTTP E2E；
bench 不作为性能验收依据。归并方案、共用正确性修复与回退点见
[MTP 归并边界](docs/MTP_MERGE_BOUNDARY_2026-10-15.md)。

`POST /v1/chat/completions` 使用 OpenAI 风格请求体，content 可为字符串或
parts 数组; 图像用 `image_url` (base64 data URL), 视频用 `video_frames`
(base64 帧数组)，仅在 `--allow-media` 下可接入。另有 `GET /healthz`、
`GET /v1/models`、`GET /metrics` 与 `POST /v1/requests/cancel`。

流式响应的每个SSE事件均为完整UTF-8。成功须有正常finish、按请求选项
返回的usage、`[DONE]`和完整EOF；HTTP 200或单独finish不能替代完整响应。
每次逻辑发送最多等待30秒，取消终态共用250毫秒预算；请求deadline是
合作式取消，在途GPU工作完成后才释放资源。已知发送失败不发布新缓存。

指标口径：`q4t_ttft_seconds`仅计流式首个非空内容完成本地发送；原首目标
token就绪时点保留为`q4t_target_ready_seconds`，完整本地响应为
`q4t_response_seconds`。这些指标不代表客户端已消费。可靠性结果、
旧指标迁移和回退见[Serve交付记录](docs/SERVE_RELIABILITY_2026-10-30.md)。

**长上下文注意**: `--max-len` 按需最小 (如 44K 用 49152), 单请求场景
显式 `--max-seq 1`; 未 pin `--max-len` 时按 `--mem-fraction` 自动推导
(auto-length)。预算器可对部分超预算配置执行 CAPPED 回退；这不覆盖
系统其他进程、运行时异常输入或全部主机内存分配。

## 文档

- [AGENTS.md](AGENTS.md) — 开发入口, 面向 agent 的项目导航
- [docs/](docs/README.md) — 开发记录文档体系 (状态、架构、阶段计划、日志)
- [参考项目说明](docs/REFERENCE.md) — 本机 `reference/` 只读，不随 Git 分发，不参与构建

## 参考项目

| 项目 | 用途 |
|---|---|
| [qwen35-thor](https://github.com/thomas-hiddenpeak/qwen35-thor) | 同硬件 Qwen3.5 推理引擎, 架构模式参考 |
| [sglang-ssd-stream](https://github.com/garnermccloud/sglang-ssd-stream) | PLE SSD Stream 机制参考 |
| [vllm](https://github.com/vllm-project/vllm) | qwen4_exp 完整实现, MTP/QSA 权威参考 |
| [OpenAI tunnel-client](https://github.com/openai/tunnel-client) | Apache-2.0；参考固定版本的MCP隧道wire合同，原生broker/agent已交付，不引入其程序作为核心依赖，见[接入说明](docs/SERVE_MCP_TUNNEL_2026-11-16.md) |
| [Qwen3 Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | Apache-2.0专用嵌入权重及架构/分词合同；原生后端已完成针对性业务短验，权重不随代码仓库分发，见[实现与验收](docs/SERVE_NATIVE_EMBEDDING_BACKEND_2026-11-11.md) |
| [thor-probe](https://github.com/thomas-hiddenpeak/thor-probe) | 硬件探测方法 |
| [thor-bench](https://github.com/thomas-hiddenpeak/thor-bench) | 硬件性能基线 |
| [KVMem](https://github.com/kvmem/kvmem) | 会话身份、完整状态保存/恢复、存储租约与失败处理；借鉴到 SSD 会话缓存 |
| [NInfer](https://github.com/Neroued/ninfer) | MTP 执行组织、精确元数据与 scratch 复用、独立草稿 head；本项目采用显式 65536 行 BF16 子集 |
| [Strata](https://github.com/Niko1221/Strata) | suffix proposal（本项目固定 k3）、混合模型会话边界与槽位管理思路 |
| [Megatron-LM / Inference](https://github.com/NVIDIA/Megatron-LM) | MoE 固定 IDs/当前分数诊断、上传源所有权、数值负控与调度生命周期 |
| [ActKV 社区实现](https://github.com/melis2023/kvmem-actkv)、[actkv-open（非官方）](https://github.com/Maurya30/actkv-open) | LRFU、置信度预算与 KV 淘汰/搬移的源码研究；评分及近似淘汰未移植 |

本轮五个参考项目的学习已收尾；研究不等于整套移植或运行时依赖。
实际审阅版本、已吸收能力、验收边界与暂缓项重启条件见
[阶段收尾](docs/REFERENCE_LEARNING_CLOSEOUT_2026-10-29.md)，其他参考见
[参考项目说明](docs/REFERENCE.md)。

## 原生 Completions 与模型目录

`POST /v1/completions`直接执行原始文本或 token ID，支持批量提示、
`n`、`best_of`、`echo`、真实提示/输出 `logprobs`、`suffix` 和 JSON/SSE。
`max_tokens=0`可只回显与计分提示；默认输出预算为16。
模型目录提供`GET /v1/models`和`GET /v1/models/{model}`，模型id按一个
URL路径参数编码。只读基础模型的删除返回403，未知模型返回404。

`q4t serve --served-model-name private/base --model-alias org/alias`可配置
公开名称和别名；`tools/serve_recovery/service.py prepare`与
`tools/serve_service/service.py prepare`也接收这两个参数并保存在启动
配置中。鉴权、配额、TLS与CORS均可使用原生入口，外部nginx仍可选。
字段/schema、当前验收边界和SDK示例见
[Completions合同](docs/SERVE_COMPLETIONS_2026-11-08.md)及
[官方SDK接入示例](tools/serve_completions/sdk.mjs)。

通过 `GET /v1/capabilities` 的 `model` 和 `model_aliases` 确认 Chat 可用名称。
旧回包只有主名时，使用该主名。模型列表还可以包含独立的语音和嵌入模型。
rev782 随包的 Node 客户端可读取 v4 模板，默认服务没有额外别名。旧版 rev780 需搭配新版源码客户端读取 v4。
持久项目任务切换主包或回退包时，先核对[主名协议的迁移方向](tools/project_tasks/README.md#双包切换前检查)。[版本适用范围与调用示例](docs/SDK_METHOD_COMPATIBILITY.md#chat-名称与能力发现)

## 原生音频

原生转录、词时间戳、完整segment统计、SRT/VTT、VAD切片和说话人
标注已在[rev296可回退交付](docs/evidence/serve-speaker-delivery-20261118/README.md)。
支持multipart、JSON/text/SSE、实际usage/logprobs、language/prompt、
取消及显式资源预算。双SDK、原生TLS、主轻与整包恢复后的实际多段
对齐均有[业务证据](docs/evidence/serve-audio-auxiliary-service-20261118/README.md)。
原数值差分及驱动失败保留；不作完整模型质量、性能或长稳主张。

ASR资产通过`--asr-model-dir DIR`按部署启用；固定revision/权重在
加载时核验，不要求vLLM或Transformers运行服务。默认预算为30秒
音频、4096上下文token、1024输出token、1024MiB workspace，可用
`--asr-max-audio-seconds`、`--asr-max-context-tokens`、
`--asr-max-output-tokens`、`--asr-workspace-mib`调整。

Chat语音输入已进入[rev306可回退交付](docs/evidence/serve-chat-audio-delivery-20261118/README.md)。
启用ASR后，`/v1/chat/completions`支持user消息中的
`input_audio: {data, format}`，其中data是标准base64，format为
`wav`或`mp3`。真实转录按原片段位置送入主模型，支持文本回答、
工具/结构化输出、多choice、JSON/SSE和Batch；存储保留原音频。
例如使用OpenAI Python客户端：

```python
import base64
import os
from pathlib import Path
from openai import OpenAI

client = OpenAI(base_url=os.environ["Q4T_BASE_URL"],
                api_key=os.environ["Q4T_API_KEY"])
reply = client.chat.completions.create(
    model="qwen3.8-flash-next",
    messages=[{"role": "user", "content": [
        {"type": "text", "text": "请概括这段录音的内容。"},
        {"type": "input_audio", "input_audio": {
            "data": base64.b64encode(Path("recording.wav").read_bytes()).decode(),
            "format": "wav"}},
    ]}],
    modalities=["text"], max_completion_tokens=128,
    extra_body={"enable_thinking": False},
)
print(reply.choices[0].message.content)
```

每请求最多8段、解码前源字节合计25MiB；所有片段共享配置的音频
时长和转录输出预算，不静默截断。准备阶段与主回答共用deadline、
RPM/TPM和取消；`usage.q4t_audio_preparation`报告真实准备量，
多choice只计一次。此输入路径识别语音内容，非语言声学理解仍待补齐。
续聊时，助手消息的 `audio` 字段只传 `{"id":"audio_…"}`。
rev782 随包及源码客户端的 `make_request` 和 `makeRequest` 可从已完成的助手消息
提取引用。rev780 随包客户端直接使用已保存历史时，请先转换为 ID。
[语音续聊与工具回填](docs/SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)

语音输出及 assistant 音频历史已交付。rev426 已验证同一
Realtime conversation的真实音频输入、手动commit、VAD自动回答/
打断、混合输入及空闲。原生WebSocket/TLS、PCM/G.711、音色/语速、
播放取回/截断、函数工具与持久Prompt沿用同一核心与客户配额；取消
按实际文字/音频用量结算。已完成[真实恢复与可回退交付](docs/evidence/serve-realtime-duplex-delivery-20261120/README.md)。
前序rev396已[重新签发初始凭据](docs/evidence/serve-realtime-duplex-credential-reissue-20261120/README.md)，
后续rev416/rev426继承更正后的初始化凭据，客户配额和用量保持，旧包保留作历史证据。
原错误答案与模型质量FAIL独立保留，默认采样未改。Realtime MCP也已
交付；[原生追踪](docs/SERVE_REALTIME_TRACING_2026-11-20.md)已随rev426
可回退交付，辅助存储/采集恢复不重启健康核心。
[Live及剩余兼容](docs/SERVE_LIVE_2026-11-21.md)继续按总计划实现，
正常播放听感仍待用户安排。

Live 支持 `client.live.create({session, transport: {type: "webrtc", sdp: offer}})`。
将返回的 `transport.sdp` 设置为对端描述，保留 `session.id`。浏览器音轨协商
Opus、PCMU 或 PCMA，前端数据通道的权限在 `session.client.data_channel` 指定。
部署时将可选媒体程序 `q4t-live-webrtc` 放在 `q4t` 同目录，提供 GStreamer
WebRTC、NICE 与对应编解码插件。ICE 默认绑定回环，受控内网可用
`q4t serve --live-webrtc-address IPv4` 指定客户端可达的本机接口。
此入口需要已配置的原生 ASR 与语音模型。[通话验收及边界](docs/evidence/serve-live-media-create-20261123/README.md)。

只部署软件音频插件时，在启动 q4t 或 Guardian 的环境中将 `GST_PLUGIN_PATH_1_0` 设为实际插件目录，并显式设置 `GST_PLUGIN_SYSTEM_PATH_1_0=''`，即可限定插件扫描范围。`GST_REGISTRY_1_0` 指定服务用户可写的注册表缓存文件。部署预先生成并验证的缓存时，可设置 `GST_REGISTRY_UPDATE=no`。Guardian 在模型重建和网关切换后传递相同配置。Thor 在 jtop 与相机服务停用的情况下完成了软件 WebRTC 通话。 [托管通话实测](docs/evidence/serve-live-media-discovery-20261201/managed.json)

后端用创建通话的具名客户端凭据，在官方 JS SDK 的 `openai/resources/live/sideband/ws` 模块中通过
`new SidebandWS(client, {session_id: id, graceful_close: true})` 接入进行中的 WebRTC 会话。
旁路先回放最近三秒，再接收实时事件。后端可读取静音前的输入 PCM 和带会话时间戳的输出 PCM，
应将这项凭据保存在服务端。每个客户端最多两个旁路连接，实例最多四个。旁路断开后浏览器仍可通话。
[接入、回放及资源实测](docs/evidence/serve-live-sideband-20261123/README.md)。

SIP 来电信令进程 `q4t-live-sip` 使用可选的 Sofia-SIP（LGPL-2.1-or-later）。电话媒体进程 `q4t-sip-media` 使用系统 libSRTP2 和 GStreamer。真实通话已覆盖接听、工具回填、版本播报和挂断。[电话验收](docs/evidence/serve-tool-enum-padding-20261123/README.md)

外呼能力在 `GET /v1/capabilities` 的 `live.sip_outbound` 中声明拨号方式和期限。发起通话时，客户端在 `POST /v1/live/sessions` 的 `transport.trunk` 中提供 `sips:` 中继。来电使用部署时配置的中继文件。振铃最多 180 秒，接通后最多 7200 秒。 [外呼与录音验收](docs/evidence/serve-live-outbound-sip-20261201/connected-audio.json)

从源码准备发行目录时，编译启用的媒体目标后，运行
`cmake --install .q4t-work/dev-build --component q4t-live-workers --prefix /absolute/path/to/staging`。
该组件只安装本次构建生成的 q4t 媒体程序。将其与引擎置于同一目录，由部署环境为启用的功能提供相应运行库和插件。[迁移验证](docs/evidence/serve-live-worker-install-20261123/README.md)

Ubuntu 24.04 arm64 的运维方可从已验收的引擎决定生成可选组件包。用发行决定中固定的
SHA 运行以下命令，再用 apt 安装生成的本地包。apt 会解析 GStreamer NICE、
Sofia-SIP 和 SRTP 等运行依赖。安装后的程序位于 `/usr/lib/q4t/live-workers`，
可传给 `q4t service prepare --live-workers-dir`。普通文本服务独立运行。

```bash
python3 tools/serve_live/package_workers.py --workers "$WORKER_DIR" \
  --decision "$ENGINE_DECISION" --decision-sha256 "$DECISION_SHA256" \
  --version "$PACKAGE_VERSION" --output "$PWD/q4t-live-workers.deb"
sudo apt install --no-install-recommends ./q4t-live-workers.deb
```

部署 SIP 时可以先检查已签名组件在本机能否加载。命令只检查选中的组件，
输出缺失的共享库名称。入呼拒接验收在启动模型之前执行同一检查。

```bash
python3 -m tools.serve_live.worker_runtime --engine "$ENGINE_DIR" \
  --worker q4t-live-sip --worker q4t-sip-media
```


Live 提供按会话录制。启动 `q4t serve` 或托管 `prepare` 时使用
`--live-recordings` 开放权限，具名客户端在 `session.start` 中传入
`store: true` 启用本次录制。部署关闭录音权限时，历史录音的下载也返回 404。收到 `session.closed` 后，同一 API Key 对应的客户端可调用
`client.live.sessions.downloadRecording(session.id)`。下载为双声道 16 位 PCM WAV，
左声道是接受的输入，右声道是发出的音频，采样率沿用会话协商值。
录音保留 30 天，占用应用对象存储配额。存储出错会在会话内报告
`param=session.store`，语音仍可继续。默认发行版本见 [当前状态](docs/STATUS.md)。

真实时间戳由独立Qwen3-ForcedAligner-0.6B提供，通过
`--aligner-model-dir DIR`启用；默认30秒、4096上下文token、512词、
1024MiB workspace，分别用`--aligner-max-audio-seconds`、
`--aligner-max-context-tokens`、`--aligner-max-words`和
`--aligner-workspace-mib`配置。VAD使用Silero固定16k模型，通过
`--vad-model-dir DIR`启用，`--vad-max-chunks`限制切片数（默认64）。
托管服务prepare同样接收这些选项；主轻及回退资格绑定实际身份和
预算，不能在回退时悄悄删除能力。独立客户端上传/输入/输出额度仍
生效；codec/ASR/对齐/VAD故障只降级相应能力，共享设备故障保留保护。

音频codec在隔离worker复用系统GStreamer音频库/固定插件，核心不
链接或加载它们，不启动外部解码程序；插件按系统包保留LGPL等许可。
Speech 的压缩输出复用同一隔离机制。MP3 用 LAME、AAC 用
VisualOn AAC、Opus/FLAC使用对应系统插件；PCM/WAV保持原生。
这些库只在选择压缩格式时由子进程加载，其缺失/失败不影响健康
核心或原生PCM/WAV，不增加nginx、FFmpeg命令行或Python服务依赖。
真实Speech HTTP及生成流式已完成针对性验收；4倍语速保留直接
ASR质量限制，并按用户确认做速度归一化内容复核，正常听感仍待验。
原生对齐与VAD不增加PyTorch/ONNX运行依赖。Qwen3-ASR和ForcedAligner
的固定来源及Apache-2.0许可见[声明](third_party/licenses/qwen3-asr/README.md)，
Silero的MIT许可见[声明](third_party/licenses/silero-vad/README.md)。
日/韩分词已实现，实际语言业务与人工时间精度尚未验收。

上传录音需要英文译文时，可通过 `POST /v1/audio/translations` 提交
`multipart/form-data`，包含 `file` 和 `model`。`whisper-1` 与
`qwen3-asr-0.6b` 选择同一条本地 Qwen ASR 和 Chat 翻译路径。默认返回
JSON；`text`、`verbose_json`、`srt` 和 `vtt` 可通过 `response_format`
选择。字幕时间取自源语音，需配置 `--aligner-model-dir`。
[官方 SDK 双配置验收](docs/evidence/serve-audio-translation-20261124/profiles.json)

原生说话人后端通过`--speaker-model-dir DIR`启用，同时配置ASR、
对齐和VAD资产。`POST /v1/audio/transcriptions`使用
`response_format="diarized_json"`和`chunking_strategy="auto"`，
返回实际声音聚类与词时间戳对应的说话人片段，支持JSON/SSE；
`known_speaker_names`和`known_speaker_references`可提交最多4人的
2—10秒音频参考，仅在当前请求内匹配，不接外部身份数据库。
窗口长度/步长默认3000/750毫秒，可用`--speaker-window-ms`和
`--speaker-step-ms`调整；`--speaker-max-windows`、
`--speaker-max-speakers`、`--speaker-workspace-mib`限制窗口、人数和
工作区（CLI默认256/16/128）。rev296已验托管配置明确使用8个窗口，
超限返回容量错误。speaker资产失效不拖停健康Chat/ASR，真正设备
故障仍保留保护。使用与资产准备见[说明](tools/native_speaker/README.md)。

实现参考SpeechBrain ECAPA-TDNN及其Fbank合同；固定来源、作者和
Apache-2.0许可见[声明](third_party/licenses/speechbrain/README.md)。
权重按部署启用，开发专用转换/参考工具不成为服务运行依赖。

重叠语音已在rev316接入固定SpeechBrain SepFormer两源分离图，沿用上述
Apache-2.0声明；权重仅为显式部署资产，CPU转换/参考不成为运行
依赖，见[实施合同](docs/SERVE_NATIVE_OVERLAP_2026-11-18.md)。
离线质量诊断参考[Demucs的移位平均思路](https://github.com/facebookresearch/demucs/blob/main/demucs/apply.py)
（Meta，MIT），采用独立实现；本次候选未改善信号，不进入生产，
不引入Demucs或其Python运行依赖。

原生语音合成按[实施计划](docs/SERVE_NATIVE_TTS_2026-11-18.md)推进；
固定Qwen3-TTS配置与权重头的Apache-2.0来源见[声明](third_party/licenses/qwen3-tts/README.md)。
原生合成、六格式Speech、Chat音频输出及私有音频历史已在
[rev316可回退交付](docs/evidence/serve-tts-delivery-20261118/README.md)。
主轻配置、原生TLS和整包恢复均验证实际收音/发声、完整音频与用量；
TTS 资产通过 `--tts-model-dir DIR` 显式启用。
CPU参考工具和Python模型框架不进入生产运行依赖；压缩格式复用
已有隔离媒体worker，PCM/WAV由原生代码生成。

```python
with client.audio.speech.with_streaming_response.create(
    model="qwen3-tts-12hz-1.7b-customvoice",
    voice="ryan",
    input="Hello, this is a native speech test.",
    instructions="Speak calmly.",
    response_format="mp3",
) as speech:
    speech.stream_to_file("speech.mp3")
```

部署可通过 `--tts-max-text-tokens`、`--tts-max-prefill-tokens`、
`--tts-max-frames`、`--tts-workspace-mib`、`--tts-max-output-mib`
配置预算。已验默认分别为512、512、160、2048MiB、16MiB；
文本与音频codes共同计入请求用量，客户端输出额度也须覆盖它们。
rev316显式将alpha客户端输出上限从256扩至2817，RPM/TPM原额度
与已使用量保持。输入后端和TTS权重分组互斥驻留，切换时从已核验
SSD资产按需冷加载；所有驻留与中转计入统一RAM。

指定混音中保留句意的hurt→hurts已按用户决定接受，原WER=1/7
和失败证据保留；漏句、额外说话人及丢失重叠仍不能接受。
[音色注册](docs/evidence/serve-voice-delivery-20261119/README.md)和
[实时转录](docs/evidence/serve-icl-realtime-delivery-20261119/README.md)已有交付记录。
[音频计划](docs/SERVE_NATIVE_AUDIO_2026-11-17.md)保留语速、风格和多接口组合的阶段记录。
听感与相似度还需人工验收。
当前设备的长稳命令和检查点见[长稳入口](docs/DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。
计划预检和短验不提供 24 小时运行结论，实跑由用户安排。

实时语音会话设计已纳入[Orator参考记录](docs/evidence/serve-orator-reference-20261119/README.md)，
固定来源为[Orator d456d838](https://github.com/thomas-hiddenpeak/Orator/tree/d456d8381e76787d7907f31d8cdd8f59450fe717)
（AGPL-3.0-or-later）。当前仅研究时间轴、流水线及终态设计，未移植其
源码，也不构成发行或运行依赖。

## 许可证

Evals 的英文 METEOR 指标使用 Princeton WordNet 3.0 同义词与词形数据，以及 NLTK 3.9.2 的 Porter 词干算法。评分复用隔离的 CPython 工作进程，词库随发行提供。[WordNet 来源与许可](third_party/licenses/wordnet/README.md) · [NLTK 来源与许可](third_party/licenses/nltk-porter/README.md)

MIT (项目代码)。模型权重遵循其发布方条款。

原生程序调用使用QuickJS 2026-06-04核心（MIT，Fabrice Bellard /
Charlie Gordon）；保留[来源和逐文件身份](third_party/quickjs/SOURCE.json)及
[原始许可](third_party/licenses/quickjs/LICENSE)。只在隔离worker内运行，
不携带qjs/Node或OS模块；实现与验收见[实施计划](docs/SERVE_PROGRAMMATIC_TOOLS_2026-11-13.md)。

技能包导入的独立工作进程按需使用系统 libarchive 和 LibYAML 0.2.5。项目保留 LibYAML 的公开头文件用于构建；解析器不可用时，仅本次技能包导入返回错误。[LibYAML 许可](third_party/libyaml/COPYRIGHT)

Responses/Conversations的item与Realtime消息/事件/会话形状合同派生自OpenAI Node
SDK 7.47.0类型声明，遵循Apache-2.0，保留[原始许可与来源说明](third_party/licenses/openai-node/README.md)。
提取器使用固定TypeScript5.9.3，仅为开发工具；发行程序不携带或
运行Node、TypeScript或SDK服务。类型合同不代表对应业务接口已交付，
实际能力仍以[当前状态](docs/STATUS.md)与针对性验收为准。

本次原生服务入口复用q4t自有POSIX HTTP解析器及进程/JSON组件，未移植
nginx源码。可选隧道头转发参考了
[nginx 1.30.6头变量合并实现](https://github.com/nginx/nginx/blob/release-1.30.6/src/http/ngx_http_variables.c)，
据此编写独立配置与真实进程测试，没有复制其实现代码。
nginx仅用于可选前置互操作测试及显式旧网关模式；默认新包
不携带它。后续若引入第三方源码，将列明固定版本、来源、使用范围并
保留其许可要求的版权声明。

schema v2的格式回归使用
[JSON-Schema-Test-Suite固定测试数据](tests/fixtures/schema_formats/README.md)，
保留原始MIT许可。隔离worker按需调用系统
[libidn2](https://www.gnu.org/software/libidn/#libidn2)的IDNA2008接口
（LGPL-3.0-or-later库接口），不复制库或启动外部程序。该格式能力
仅用于hostname/email，缺失时局部报依赖不可用，不停止健康模型。
[schema v2](docs/SERVE_SCHEMA_V2_2026-11-08.md) 已有针对性业务验收与发行记录。
实际交付及剩余组合任务见[当前状态](docs/STATUS.md)。


### 可选原生 Responses 访问策略

`access_programs.cyber`支持标准选择及模型/客户端分离授权。可用
`--access-program-policy-file`配置本地模型策略，发行prepare用
`--access-program-policy`封装私有副本；不依赖nginx或云端服务。
本地执行以`q4t_access_program.authority=q4t-local`标识，不能当作
OpenAI Daybreak批准或私有模型。配置、恢复边界与验收进展见
[原生执行策略](docs/SERVE_RESPONSES_EXECUTION_POLICY_2026-11-10.md#原生策略可选配置)。

实时噪声抑制基础模块的频域处理方向参考
[SpeexDSP固定源码](https://github.com/xiph/speexdsp/tree/7a158783df74efe7c2d1c6ee8363c1e695c71226)，
q4t独立实现固定缓冲FFT/谱估计/Wiener处理，未复制或链接该项目。
[参考记录与使用边界](docs/evidence/serve-noise-reference-20261119/README.md)
区分基础模块与后续真实语音/接口验收，不增加运行依赖。
