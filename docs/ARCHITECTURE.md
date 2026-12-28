# ARCHITECTURE.md — 当前实现与设计边界

2026-12-16 复核推理、缓存、应用服务与托管边界。
[设备发行](STATUS.md#当前实际默认)、[业务验收](APPLICATION_SERVICE.md)与
[待验能力](DELIVERY_QUEUE_2026-12-12.md)分别记录。
旧设计记录见[历史版本](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/7356f235e972b5e1be201923a4ba27b214b31e12/docs/ARCHITECTURE.md)。

## 模型身份与部署位置

源码的本机监护和 v30/v13 主备格式分三层核对，详见[操作说明](SERVE_ACCESS.md#停机迁移相同模型)。

| 对象 | 身份和责任 | 搬移相同内容时 |
|---|---|---|
| 程序 | 本机活动与前一版的程序摘要，或主备清单及独立双向资格 | 沿用原程序、容量、客户配置和恢复版本 |
| 模型 | `q4t-model-content-v1` 绑定主模型所有受管文件的相对名称与完整 SHA-256。辅助模型保留各后端的固定摘要、别名、限制与加载检查 | 相对布局和内容须一致。标准 NVFP4 与 SSD-Stream 是不同身份 |
| 部署 | 本机选择中的路径与文件清单，或独立管理员核准的 `q4t-model-deployment-v1` | 仅停机变更这一层。原有隔离、文件身份检查和恢复账本继续生效 |

内容摘要为按相对名称排序的紧凑 ASCII JSON 对象的 SHA-256，对象的值是各文件的十六进制摘要。
新建、离线资格检查和改位置时按文件描述符完整流式读取。读取前后复核文件身份，再遍历一次目录。
运行期对受保护的只读副本执行有界检查，依赖管理员维持文件不可变，无法保证检测任意原地改写。
自监护状态目录属于本机服务的信任边界。正式主备另有管理员控制的程序核准与部署记录。
程序清单保留模型内容约束，位置与 inode 不参与新版主备故障分类键。旧格式继续按原条件核对。

## 生产依赖边界

项目以原生 C++/CUDA 实现生产能力。操作系统、C/C++ 标准运行库、目标硬件必需的
CUDA 接口构成平台基础。独立工具不随服务部署。过去为复用验收、恢复策略和
状态迁移而把验证脚本用于生产管理，导致解释器消失后连启动与停止都受影响。
新入口将这些生命周期操作迁到 C++。生产路径的其余依赖仍按
[迁移跟踪单](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)逐项解决。

2026-12-27 [首版范围更正](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491#issuecomment-8121624756)。
首个正式版先清除生产构建、部署、服务和恢复路径中 **C/C++ 之外的语言依赖**。
经核验的第三方 C/C++ 库可暂留。发行后再用项目自有代码逐项替换，最终实现
平台基础之外的零外部依赖。两阶段都保留 TLS、实时媒体、文档、托管执行、
故障恢复和回退能力，按既有标准验收。

- [主备实测依赖](evidence/native-runtime-audit-20261228/README.md)覆盖用户代码、原生 Shell、TLS、媒体与文档工作进程。设备已安装系统 NICE 插件。[原生托管 WebRTC](evidence/native-pair-recovery-20261228/README.md)验证了两包默认发现和跨客户挂断隔离。
- OpenSSL 和 libopus 可沿用，GStreamer 按实际加载的插件逐项核对。核查版本、
  来源、许可、传递依赖和失效影响。首版无需为了实现语言更换 TLS 提供方。
- 仅隔离执行用户提交的程序时允许 CPython 3.12、QuickJS 和相应标准库。工作区、
  评分调用及程序回放由 [C++](evidence/native-workspace-20261227/README.md) 实现。
  内核隔离前只装入固定的标准库模块，隔离后才解析 Python 工作区与源码。
  [程序工作进程](../src/server/program_vm.cpp)只将用户程序交给 QuickJS 求值。
- 源码默认的[托管 Shell](evidence/native-shell-promotion-20261227/README.md)
  仅在一次性进程内解析，虚拟命令、文件、变量与正则等动态分配共用 32 MiB。
  超限后拒绝整次写回。协议快照、编解码临时缓冲和栈由进程限制另行约束。
  只有显式配置 `Q4T_ENABLE_LEGACY_SHELL=ON` 的旧版对照构建会编入
  `workspace_shell.js` 并读取固定的 `hosted-shell/shell.js`。
  保留的 rev796 继续保留旧实现。两个版本分别登记实际编译的协议源码。
- 外部程序和服务另行核查。静态打包、按需加载或关闭功能均不能代替消除依赖。
  `q4t_strict_engine_links` 继续报告超出平台范围的链接和通话程序的动态加载入口。
  首版还须按实际主备包核验依赖清单、业务和双向恢复资格，严格检查的原始结果保留。

| 检查层面 | 当前事实与剩余工作 |
|---|---|
| 构建与静态代码 | CMake、编译器和二进制工具用于构建检查。[正则与 Schema 语言运算](evidence/native-regex-20261224/README.md)使用项目 C++ 和 Unicode 16 数据，[语法编译、工具校验和词元掩码](evidence/native-grammar-20261224/README.md)使用项目 C++，已移除 XGrammar 和 DLPack，[PNG、JPEG 和静态 GIF 解码](evidence/native-image-20261224/README.md)已移除 stb_image。程序化工具执行仍编入 QuickJS，文档处理仍有外部头文件需求。 |
| 直接链接 | [链接检查](../cmake/NativeLinkAudit.cmake)限制 Guardian 和原生托管网关仅链接系统与 C++ 运行库。引擎直接依赖限于平台运行库及 CUDA 接口。普通构建与严格目标均拒绝重新引入 liburing 或 ICU。 |
| 动态加载 | 冷启动用独立 NVML 进程确认设备空闲。NVML 不可用时保留安全等待。运行中监控失效保留健康模型。[域名和邮箱校验](evidence/native-idna-20261224/README.md)已移除 libidn2。[语音统计与 PNG 编码](evidence/native-deflate-20261224/README.md)使用内置 DEFLATE。[静态 WebP 解码和预览](evidence/native-webp-20261224/README.md)由隔离子进程原生完成。[技能清单](evidence/native-skill-20261224/README.md)使用项目 C++ 解析，[ZIP 容器与常规压缩](evidence/native-zip-20261224/README.md)使用项目实现，[PPMd、随机化 BZip2 和 XZ 过滤器](evidence/native-codecs-20261224/README.md)由同一隔离进程原生解码，已移除 libarchive。[Office XML 与网页 HTML](evidence/native-markup-20261224/README.md)在各自的沙箱内原生解析，已移除 libxml2。[加密状态、通知签名、WebSocket 和分块校验](evidence/native-crypto-20261224/README.md)已移除应用层 libcrypto 加载。部分旧字符集通过系统 libc 的 iconv 转换。媒体、文件处理、TLS 和部分执行环境仍会加载系统库或 CPython。 |
| 进程与部署 | 本机配置复用同版 Guardian 启动原生控制器、账本、采集器和模型。[两种入口在编译时分离](evidence/guardian-split-20261224/README.md)。默认构建排除托管配置读取与脚本账本命令。保留的 rev796 仍有固定 Python 控制面，原生本机管理器已支持多客户策略和[分钟用量交接](evidence/native-usage-20261224/README.md)。[固定密钥网关](evidence/native-gateway-20261224/README.md)已可独立恢复。[在线换钥](evidence/native-access-20261224/README.md)已支持现有客户。[动态限额](evidence/native-limits-20261224/README.md)支持追加客户及跨代恢复。[三程序升级和回退](evidence/native-release-set-20261224/README.md)保留当前客户状态。[内存压力保护](evidence/native-memory-20261224/README.md)已接入本机管理器。[应用存储设置](evidence/native-objects-20261224/README.md)已接入原生启动、核对和回退。[新建本机实例的主模型身份](evidence/native-assets-20261224/README.md)对齐托管文件清单。[托管主轻档资格](evidence/native-profiles-20261224/README.md)可由源码版只读核对。[主轻档预算和事务](evidence/native-selection-20261224/README.md)已实现原生读写，生产命令只读。[独立账本进程](evidence/native-profile-io-20261225/README.md)在隔离控制器内完成有界重试、回收和启动前复查。[运行中切换判断](evidence/native-profile-health-20261225/README.md)已在隔离测试接入双路内存观测和真实账本进程。[资源组身份与采集](evidence/native-resource-20261225/README.md)由[有界独立进程](evidence/native-sampling-20261225/README.md)核验，隔离控制器已消费真实样本。[独立资源组管理](evidence/native-resource-admin-20261225/README.md)已由单独的 C++ 程序处理安装、续建和撤销。[本机服务进入独立资源组](evidence/native-resource-entry-20261225/README.md)已在 Thor 真实进程树中通过。[托管重启账本](evidence/native-managed-ledger-20261225/README.md)已支持原生只读核对，私有写端在隔离副本验证。[外层监护计次](evidence/native-outer-20261225/README.md)可与核心联合核对，在隔离目录验证了跨启动检查点和过期重放保护。[进程树回收](evidence/native-custody-20261225/README.md)已用真实隔离进程验证原监护者持锁退役，进程模式的托管入口已接管。[默认程序核对](evidence/native-deployment-20261225/README.md)已在登记安装验证双账本、实际链接和文件身份，私有持有者在计次前和退役时复查。[明确停机和跨次监管](evidence/native-intent-20261225/README.md)已验证原持有者补写停机和持锁冷却。[登记服务查询和停机](evidence/native-managed-control-20261225/README.md)已有 C++ 命令。在线客户端保留两把上层锁及登记身份核对，允许原监护者取得退役所需的部署账本写锁。[主轻档模型命令](evidence/native-managed-command-20261225/README.md)已按 v28 构造并经过当前服务参数解析器预检。[托管用量账本](evidence/native-managed-usage-20261225/README.md)复用原提交格式，独立读写进程已在隔离测试中验证。[模型侧用量交接](evidence/native-usage-handoff-20261225/README.md)已在 C++ 管理库和隔离 CPU 进程间核对扣账、冻结、封存与恢复。[托管限额](evidence/native-managed-limits-20261225/README.md)可只读核对，隔离控制器已将限额确认与用量恢复联动。[托管密钥](evidence/native-managed-access-20261225/README.md)由独立读取进程交给原生管理库，已验证真实网关换钥和撤销。[新网关角色](evidence/native-gateway-role-20261225/README.md)已编入源码版 Guardian，按请求核对上级许可和实际模型代次。隔离环境由兼容版 Guardian 监管，后端为独立 CPU 进程，rev796 仍调用原管理器。[模型接流](evidence/native-generation-20261225/README.md)已由 C++ 管理库核对一次自检、限额与恢复回执，首次实机验证由测试驱动提供授权。[托管会话](evidence/native-managed-session-20261226/README.md)已通过 Guardian 与原生 v28 写入器完成授权、子进程登记、放行执行、绑定、就绪与退役。两代真实模型验证使用独立测试启动器。[启动输入](evidence/native-managed-input-20261226/README.md)已能从获准的 v28 包和固定目录生成网关配置与每代模型凭据。[登记选择](evidence/native-managed-selection-20261226/README.md)在启动准备与重开时核对同一登记和运行目录，每次尝试在发布、部署和容量账本读锁下检查选档。按预检确定目标档，待升档时仅在预检明确要求 resume_light 时沿用轻量档，推迟时复用同代凭据并释放锁。[接流后的核心健康](evidence/native-managed-health-20261226/README.md)每两秒在 1.5 秒总时限内检查所属进程的 /healthz 和 /readyz。核心探测不确定时关闭新准入，只有完整的健康响应与严格三字段就绪合同同时通过才能同代重开。明确的 PLE 与 CUDA 故障保留到退役，辅助监控不作为故障证据。[明确故障记账](evidence/native-managed-faults-20261226/README.md)以获准的引擎、替换为实际运行档位后的设置、模型资产和原因复现 v28 故障标识。跨代重复隔离由原账本裁决，CUDA 故障后的普通预检不能替代设备探测。[退役后的 CUDA 探测](evidence/native-managed-probe-20261226/README.md)在当前 Guardian 内按代消耗一次许可。核对包内 C++ 程序、运行结果和回收状态后，原控制器才能再申请普通授权。监控缺失本身不会触发。[托管启动预检](evidence/native-managed-preflight-20261226/README.md)在档位账本读取进程回收后重新检查主机内存，绑定选中的档位与启动许可，执行前再次检查。[托管启动观察](evidence/native-managed-guard-20261226/README.md)在同一尝试中核对租约、NVML、配置的资源域和两个核心端口。监控缺失推迟新启动，已确认设备故障交由 Guardian 隔离。[生产托管入口](evidence/native-managed-owner-20261227/README.md)已接通进程模式的原生监督器、Guardian 与控制器。[跨开机续跑](evidence/native-managed-resume-20261227/README.md)用原实例锁和双账本恢复未完成的退役，在新时钟上延续原预算。[逐请求进度](evidence/native-managed-progress-20261227/README.md)在模型执行许可发完后关闭下行方向，反向只收有界进度包，分别判定超时与故障解除。[独立资源组托管](evidence/native-managed-domain-20261227/README.md)把本次绑定写入调度账本，外层监护与业务分组，启动和运行时采样都验证绑定。[原持有者丢失后的恢复](evidence/native-managed-reclaim-20261227/README.md)在同次开机核验原绑定、内核空组和原进程身份，跨开机核对续期与清理票据。组内还有成员时保留现场。独立进程安装已支持停机选代与回退，已接通核准周期迁移、[修复登记和部署入口](evidence/native-repair-20261227/README.md)。参考设备已完成 [rev800 停机登记与短验](evidence/nvfp4-device-20261229/README.md)。 |
| 研发工具 | [独立仓库](https://github.com/thomas-hiddenpeak/qwen4-thor-tools)承载可独立运行的参考实现、夹具生成器和[四套已验客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。[缓存分组、视觉查询、项目日志、Files 分页与旧函数转换](SDK_METHOD_COMPATIBILITY.md#工具仓源码客户端)也可独立取用。发行记录查询在客户机上用 Python 处理本地收据，Node 也走该路径。[多轮 Node SDK 查询](SDK_METHOD_COMPATIBILITY.md#用-node-sdk-查询项目资料)同样在应用端运行。[配套工作区](DEVELOPMENT_WORKSPACE.md)按固定工具提交恢复租约、验收、历史程序和设备相关客户端的原路径。引擎仓保留构建配置、原生程序、原始数据和历史提交。 |

构建后执行 `cmake --build .q4t-work/dev-build --target q4t_strict_direct_links`
可对引擎、Guardian、原生托管网关、资源管理和进入程序执行严格 ELF 直接链接检查。资源管理与进入程序还检查进程创建和库加载函数。进入程序降权后只用 fexecve 执行固定摘要的引擎。已知未消除的库也会使此检查失败。
单独检查 ELF 无法覆盖静态代码、按需加载、子进程或网络服务。消除依赖时仍需提供
原能力等价性、负面用例和适用的真实设备结果。

## 运行入口与模块

- [命令入口](../src/main.cpp)将 `generate`、`serve`、`service` 分开派发。
  `generate` 使用独立单序列路径。`serve` 直接启动模型服务，默认加载 MTP
  k=3，`--no-mtp` 可关闭。默认[本机管理入口](../src/service/native_cli.cpp)
  管理独立的回环服务。源码版 `managed-run` 另通过固定摘要的
  [监督器](../src/service/native_managed_owner.cpp)持有服务锁和 GPU 锁，
  在核心、外层修订同时匹配时一次性激活。显式[后台模式](evidence/native-managed-daemon-20261227/README.md)
  在分叉前取得运行锁。等候进程关闭两把锁的副本，私有通道只报告首次业务就绪。
  丢失回执时已启动的服务继续运行。原始监督器在子进程实际退出并对账后
  才能申请下一次启动。[控制器](../src/service/native_managed_controller.cpp)
  负责启动、核心检查、用量交接与容量切换。运行期 NVML 独立采集，
  失联不触发模型替换。[原 v28 管理程序](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/src/service/service_cli.cpp)
  核验包清单和解释器，调用控制面管理部署及恢复。另有探测、策略检查和诊断命令。
  性能验收使用[真实 HTTP E2E](EVALUATION.md)。
- 源码版[登记写入器](../src/service/native_registration.cpp)用私有初始化意图固定服务
  身份、首个时钟和原始预算。[停机发布](../src/service/native_publication.cpp)
  持有 GPU、发布、部署、监护和各账本的写锁，用同一请求协调发布和部署两份日志。
  先准备两边，再迁移容量绑定、选择描述符与默认链接，最后按相反顺序完成提交。
  在任一中间状态，普通读端拒绝启动。客户账本、核心账本和外层预算保持原样。
  [跨版本迁移](../src/service/native_version_transfer.cpp)在同一停机屏障内锁定
  版本日志，校验两份登记和历史结果，保存来源检查点后按实际载荷迁移容量。
  版本日志提交并核对目标检查点后才能更换描述符。迁移只推进修订，不创建修复周期。
- [版本周期](../src/service/native_managed_version.cpp)把控制根和实际载荷分开。
  外层持锁核验主备对、资格、业务凭据与最多 18 份登记，用独立的运行目录固定两套输入。
  外层发放票据后，Guardian 的私有 C++ 写入器在继承的实例锁下接手版本日志。
  [故障决策](../src/service/native_version_policy.cpp)只接受同一周期的合法后继。
  切换意图落盘即消耗一次机会，容量迁移按切换请求生成唯一事务。三类角色完成换代、
  绑定和就绪核验后提交接管确认。原核心账本仍负责启动、退役、限额与隔离。
  写入器失能禁止新授权，已经确认的健康业务继续接流。
- [引擎封装器](../src/service/native_engine_pack.cpp)在构建时独立固定引擎、SIP 信令、
  电话媒体和 WebRTC。与控制包共用[私有目录写入与复核](../src/service/native_image_pack.cpp)，
  清单仍采用 `q4t-live-workers-v1`。`q4t_strict_engine_links` 增加三个通话程序的直接
  依赖检查，并拒绝通话程序导入动态加载器。[当时的试验包](evidence/native-sip-audio-20261227/README.md)没有登记资格。
- [独立托管包](../cmake/native-control/CMakeLists.txt)直接链接管理分发器。
  独立资源入口固定该管理程序，原资源入口仍固定引擎。构建时记录七个程序摘要，
  [C++ 封包工具](../src/service/native_control_pack.cpp)分别核验输入和新目录，
  仅在全部一致时发布新名称。控制包不编入 QuickJS，不需要推理、文档或媒体构建图。
  TLS 网关仍有 OpenSSL 构建和按需加载依赖。
- [托管程序组装](evidence/native-bundle-20261227/README.md)对齐两份构建清单。
  新格式 v29/v12 用 `images.json` 绑定七个控制程序、引擎和三项通话程序，
  控制器摘要取自 Guardian。主备共用控制和通话程序，分别固定引擎身份。
  组装不产生容量、业务或部署批准。保留原有 v28/v11 读端与批准摘要。
- [原生候选封包](evidence/native-live-proof-20261228/README.md)由外置 C++ 程序
  核验两组实机试验、原包历史和固定的容量记录。在私有新目录形成 v29/v12 主备包，
  两端读取器核对完整内容并比较双向合同。旧版脚本和解释器字段不进入候选。
  托管业务和批准摘要独立于封包。[rev798 设备交接](evidence/native-device-20261228/README.md)使用管理员只读核准。
  v29 和 v30 的管理、启动、监护和自动切换由包内原生程序执行。
  [rev800](evidence/nvfp4-device-20261229/README.md) 采用 v30/v13。程序中固定模型内容，
  管理员在包外独立核准程序和[实例位置](SERVE_ACCESS.md#托管主备的模型部署记录)。
  标准 NVFP4 权重重新核验容量与业务。原 v28/v29 在本机缺少旧权重，保留作历史记录。
- [发行资格](../src/service/native_release.cpp)只读两个同格式封包和各自发行回执。
  对两套容量、模型资源、传输、客户策略和中断恢复证据做双向检查，分别推导自动迁移
  许可和资格摘要。登记与启动各自复算所用方向并核对独立批准值。推导结果本身没有发布权限。
- [修复登记](../src/service/native_repair.cpp)在停机屏障内创建 v28 兼容的首份登记，
  先写不可变意图，再发布版本标记，核验后才能启动。修复事务用规范参数摘要绑定安装，
  新主程序须与原主程序不同并通过固定主备资格。新登记保留上个周期的完整版本日志头，
  已有控制根必须迁移检查点。
  停机重放先核对版本与容量两份暂存。自动迁移须匹配已持久化的切换标识和核准容量。复核新控制根、容量和默认链接后才解除写入标记。
  [满额处理](../src/service/native_deployment_capacity.cpp)只移动核准计划中的历史项，
  用受保护的历史、活动引用、文件身份和摘要核对双向操作，失配时拒绝继续。
- [HTTP 分发](../src/server/chat_http.cpp)连接生成请求和应用资源。
  [对象存储](../src/server/object_store.cpp)保存按客户隔离的持久记录，
  供会话、工具执行和历史读取等路径使用。运行中的模型状态与应用记录
  有不同的生命周期，恢复任务时按[已验组合](SDK_METHOD_COMPATIBILITY.md)接续。
- `src/server/`实现自有HTTP socket服务、请求解析、chat模板、资源预算
  接入和调度；默认数字IPv4 127.0.0.1:8000。Chat/Completions/Responses
  已有真实生成、采样、多choice、logprobs、工具和结构化输出；Chat默认
  temperature=1，符合条件的显式greedy保留MTP。Chat/Responses新请求
  reasoning缺省为medium，旧queued有效值独立保持。Chat归属摘要按
  鉴权客户端隔离，JSON/SSE/存储报告实际default档位；这些字段不提供
  身份权限。标准字段/后端及组合仍按Serve总计划补齐，不将子集视为完整兼容。
- `chat_scheduler.cpp`提供批处理/多序列调度与MTP批量步骤。实现存在
  不代表所有并发配置已获验收；托管包的默认档为单槽媒体及文本 k=3，轻量档关闭 MTP，
  有视觉token的请求使用普通解码；并发扩展仍须对应证据。
  普通贪心解码的两步归约在同一流上接续前向，借用模型的 `d_ws`，
  与 logits 和输出 ID 分开。调度器持有模型锁直至回读排空，模型负责释放工作区。
  [生命周期验证](evidence/serve-scheduler-argmax-20261220/README.md)覆盖分配失败对照和图重放。
- `src/model/`实现48层主模型：36层linear attention、12层full attention，
  含QSA、HyperConnection、MoE和第2层PLE（0-indexed layer 1）。
- [MTP](../src/mtp/mtp.cu) 实现一层草稿与 T>1 批量验证。草稿维护独立
  KV、索引缓冲和位置表，用自己的查询选择 QSA 分组。旧 sequential verifier 不在
  当前源码中。N=4 ULP近tie合同不等于所有状态或跨路径逐位相同。
- `src/quant/`实现NVFP4专家权重/激活原语、GEMM/GEMV和可选专家驻留。
  不是整个模型都为W4A4：其余权重/激活与状态包含BF16、FP32。
- `src/vision/`实现ViT与图像/视频预处理；直接serve需显式--allow-media，
  当前托管包已启用单槽媒体。文本MTP可共同加载，有视觉token的请求
  走原目标模型普通解码。文件视频在隔离worker中校正正交方向和
  像素比例，分配前检查显示尺寸预算；v3快照保留来源几何，旧快照
  仍可读。媒体主轻、显示几何与整树恢复证据见STATUS。
- `src/ple/`实现ngram hash、页去重读取和FP8转换；`src/io/`负责权重/
  JSON 配置，`src/text/` 负责原生 NFC、预分词和 BPE。

## PLE实际数据流

每token计算16个row ID，每行160字节，因此FP8查表数据为2560字节/token。
51,200,245,760字节sidecar不主动整表常驻，读取产生的文件页缓存仍占RAM。
不能将这个文件大小当作运行时
工作内存，也不能把全部约47.68 GiB都描述为无额外成本的节省。

```text
主模型到达PLE层
  → host计算row IDs
  → PlePageReader::Gather：4 KiB页拆分/去重，io_uring分波提交并等待完成
  → scatter到pinned host staging
  → 在调用者CUDA stream上H2D到GPU FP8 scratch
  → 同一stream执行FP8→BF16、scale及PLE层融合
  → 后续主模型层
```

`PleEmbedding::GatherRows`返回前完成host读取和scatter；GPU上传/转换可
异步完成，但再次覆盖staging前须等待上一轮upload_complete事件。
错误退出会排空已提交工作，事件失败后embedding不可继续复用。
这些所有权边界是2026-10-16 PLE修复的一部分，不能因同一CUDA stream
就省略CPU覆盖源内存前的等待。

当前实现没有专属ConvertStream对象，也不等同于上游“提前一层发起
prefetch”的执行器。I/O可能与此前已入队的GPU工作重叠，实际程度受
同步/调度影响，不保证SSD延迟完全被掩盖。

主要容量来自`PleEmbedding::Create`与page_reader配置：

| 缓冲 | 容量关系 |
|---|---|
| pinned FP8 staging | capacity_tokens × 16 × 160字节 |
| GPU FP8 scratch | 与staging同大小 |
| pinned row IDs | capacity_tokens × 16 × sizeof(int64_t) |
| page pool | 默认 32 MiB。注册固定缓冲区遇到 ENOMEM、EPERM 或 EAGAIN 时改用普通 io_uring 读取，其他注册错误导致创建失败 |
| 其他 | reader元数据、ring、模型持有的BF16输出等另计 |

## 专家驻留与内存预算

PLE sidecar流式读取和MoE专家按需驻留是两个机制。serve默认
moe_resident_slots=0，全部专家驻留；非零显式启用配置的GPU槽位与SSD
后备。**SSD是唯一容量卸载目标**：host/device/managed共用DRAM，
放到CPU内存仍是RAM驻留。既有staging/L2/mirror只是占用该RAM的
中转或缓存，不构成独立容量层，也不代表已满足低RAM目标。该路径
的研究结论不能替代默认全驻留MTP验收。

当前专家miss经buffered pread/preadv读checkpoint，可能命中文件页
缓存；host合并/swizzle scale后H2D到device槽。驱逐不写回原模型。
PLE的io_uring也读host页池，二者均未接入cuFile/GDS。
数据流、容量和I/O术语遵循[SSD offload合同](SSD_OFFLOAD_CONTRACT.md)。

统一物理内存不等于零拷贝：CPU/GPU仍有各自分配、H2D/D2H和同步，
不能把重叠的驱动、进程、cgroup计数简单相加为物理总量。
`src/runtime/memory_budget.cpp`结合权重和状态/workspace容量估计，
以mem_fraction（默认0.90）决定可行配置；未指定max_len时自动推导，
部分请求可被CAPPED，实际容量写入服务启动日志。不承诺所有配置无OOM，
不覆盖其他进程、媒体解码及任意异常输入。

旧“84 GB权重/14.2 GB固定成本/96 GB峰值”等数字依赖当时配置，不是
当前所有模式的内存常量。模型配置上限262144也不是任意并发容量保证；
当前正式单流矩阵最大名义档204800，冻结max_len=208896。

## 启动设备资源计划

当前源码的文本服务在预算器确定有效容量后，从配置和真实张量形状
生成设备分配计划。`StartupReservation`先按字节数稳定降序预留，
再按模型原有逻辑顺序交付；pinned权重加载位于预留之后。ready之前
必须完成全部交付，服务资源先析构，预留所有者最后核对及回收。

`--startup-plan auto`为默认选择，`off`保留旧分配路径，`required`
拒绝不支持组合。auto只在计划开始前对明确不支持的功能选择旧路径；
元数据、分配或交付错误不会静默降级。media、router capture、FP8
shadow和MTP多槽等组合的支持范围由代码中的能力门确定。

正式路径不依赖研究逐API追踪或临时文件锁页；它解决受测启动顺序
的可靠性问题，不代表物理RAM硬上限、驱动页池根因修复或性能收益。
当前二进制交付状态与受测范围见[正式交付记录](STARTUP_DELIVERY_2026-10-21.md)。

## 状态与PD分离边界

ModelSequence维护position/history/stage及请求生命周期；模型的KV、
SSM、conv、PLE等状态按槽位管理。Paged KV使用页表间接寻址，page size
为16；具备页表和prefill/decode分开调用，不等于已经实现跨设备传输、
动态共享页池或跨设备会话迁移。

[启动逻辑](../src/server/chat_server.cpp) 分别管理两个同进程状态缓存池。
两池各最多 8 项，使用匿名 SSD 文件，每池 RAM 预算 32 MiB，含 8 MiB 中转区。

| 池 | 启用条件和容量 | 如何复用 |
|---|---|---|
| 私有会话 | 显式 `--session-cache-dir`，24 GiB，最短前缀 8192 token | 客户端传 `session_id` 与完整历史，按客户和会话复用 |
| 提示前缀 | 默认尝试打开对象目录名加 `-prompt-cache` 的路径，可用 `--prefix-cache-dir` 覆盖。8 GiB，最短 1024 token | Chat 默认隐式匹配。标准提示缓存与原生 `prefix_cache_scope` 共用池，各自有写入规则 |

[请求规划](../src/server/prompt_cache_policy.cpp)选择边界与寿命。
[生成路径](../src/server/chat_generation.cpp)区分目标模型快照和 MTP 快照。
前者可保存完整视觉块的身份及 RoPE 偏移，后者还保存草稿 KV、索引和续算所需状态。
命中时核对前缀、布局及媒体信息，再恢复到目标槽。常规生成可在缓存不可用时继续，
显式预热和指定会话等请求另有校验。文本 k=3 的原会话验收中，
最后完整 MTP 边界后最多重算 4 个输出 token。

缓存释放的是执行槽，预分配的GPU槽内存仍保留；不跨进程/重启，不支持
任意token中途抢占。受测配置、SDK序列化限制和收益/成本见
[会话缓存合同](SESSION_CACHE_PLAN_2026-10-27.md)与
[验收交付](SESSION_CACHE_RESULT_2026-10-27.md)。

多设备PD部署、独立prefill/decode池与跨设备状态交接仍是设计目标。
历史“PD-ready”“零风险”等措辞不能作为已交付或无状态污染的承诺。

## 外部依赖与可选前置接入

WebRTC 媒体进程单独链接系统 GStreamer WebRTC、SDP 和 App 库，使用 ICE、DTLS/SRTP、SCTP 与音频编解码插件。它只服务已选择该传输的会话；核心可执行文件未链接这些库。Live HTTP 创建、双向 Opus、会话归属及同身份旁路已通过实际客户端短验。
rev790 主备包均带有可选媒体程序，实际启用取决于所选传输、模型资产、系统库和插件。
[托管通话](evidence/serve-live-media-discovery-20261201/managed.json)与
[组件部署](SERVE_LIVE_2026-11-21.md#托管包的可选媒体程序)。[创建与媒体](evidence/serve-live-media-create-20261123/README.md)、[旁路验收](evidence/serve-live-sideband-20261123/README.md)。

源码版[语音 FLAC 输出](evidence/native-flac-20261227/README.md)在既有隔离进程内使用原生帧编码器，
不加载系统音频插件。完整与流式工作进程共用同一实现，父进程核对实现、PCM 与输出摘要。
FLAC 输入解码、其他压缩语音格式和实时通话的依赖单独计算。

源码版按通话启动的[电话媒体进程](evidence/native-srtp-20261225/README.md)使用项目 C++ 处理 SDES 协商下的 SRTP 和 SRTCP。[电话媒体](evidence/native-sip-audio-20261227/README.md)的 SDP、RTP、RTCP、抖动缓冲、按键、G.711 和重采样均由项目 C++ 处理。Opus 仍使用系统 libopus。rev796 电话媒体进程仍需要 GStreamer 和系统 libSRTP2。部署提供本地地址和可信媒体对端地址，密钥只经私有套接字与加密信令传递。[媒体进程实测](evidence/serve-sip-secure-media-20261123/README.md)。

入站电话按部署启用。[源码版 SIP 信令进程](evidence/native-sip-20261227/README.md)使用 C++ 处理呼入、呼出、事务与对话，TLS 与摘要计算仍链接系统 OpenSSL。rev796 保留 Sofia-SIP。原生 serve 管理客户与来电的归属。通知通过独立进程投递，签名密钥和网络访问策略来自服务账号的私有文件。[电话配置与回执](SERVE_LIVE_2026-11-21.md#在原生-serve-中启用入站电话)。

2026-11-08用户明确：项目设计应尽量减少外部依赖，兼容nginx前置，
但不能强制绑定。原生入口及后续TLS已完成CPU和真实模型短验，
本机包的登记身份和当时的服务意图见[设备登记](STATUS.md#当前实际默认)。
旧包与证据作为回退保留。原生客户端治理、发布事务、实测轻量配置恢复及
已验版本回退均已交付，完整 OpenAI 兼容与其他总任务继续实现。

- 默认发行应独立提供原生API、鉴权、准入、健康及有界自恢复，
  无需安装、携带或启动nginx；systemd继续作为可选外层管理器。
- 原生TLS/LAN、证书生命周期、CORS、客户端治理与标准API兼容也是
  必须补齐的能力。N01—N03已交付原生TLS/IPv4/IPv6、证书轮换及
  CORS，默认保持本机策略、按需启用；密钥和客户端限额已原生治理，
  标准API与剩余能力继续推进。
  当前配置或未完成能力不能因为
  nginx可选就把能力本身移出目标。实施和验收见
  [Serve总计划](SERVE_MASTER_PLAN_2026-11-08.md)的A/N/R/Q任务。
- 外部网关通过标准HTTP接入q4t，按需承担TLS终止或统一接入策略。
  原生服务合同不依赖nginx特有模块、私有准入子请求或网关进程身份。
  网关退出只影响经过它的流量，不触发健康模型重启。
- 身份、配额、自检完成与否、恢复期准入仍由q4t守住；前置存在
  不应改变JSON/SSE、取消、工具响应及请求不自动重放的合同。
  公共调用者提供的内部身份头和转发头不能自动成为可信身份。
- 新增依赖须说明解决的问题、已有能力为何不足、启用范围及失效
  影响。必要的系统/推理依赖与可选接入、观测及开发工具分别登记；
  辅助依赖失能只降低相关能力，真实设备故障的保护继续保留。
- 当前 TLS 复用原生 HTTP 与系统 OpenSSL。应用数据使用标准 AES-256-GCM
  与 HMAC-SHA256，单独校验兼容性。TLS/mTLS 等配置可选择启用，支持能力本身必须完成。
  外部代理与原生入口遵守同一身份、取消、错误和流式合同。

当前实现与验收边界：

| 环节 | 当前代码 | 解耦要求 |
|---|---|---|
| 原生推理入口 | 直接`serve`保持；新`q4t-ingress`独立于模型，模型/控制器恢复期间返回503/Retry-After | 真实文本恢复通过；非通用Web代理 |
| 客户端鉴权 | C++入口验证Bearer并拒绝伪造内部身份；后端`ClientAdmission`继续执行RPM/TPM、公平准入 | 前置只需标准HTTP；每个内部凭据只绑定一个模型代次 |
| 恢复准入 | 读体前/转发前经PID限定的Unix IPC核对Guardian准入；两次绑定必须相同 | CPU覆盖读体中换代/配额等待、失联；仍等模型自检及完整分钟窗口 |
| 恢复封装 | 默认复制`q4t-ingress`，启动原生入口工作进程，不需要nginx；旧包保留 | 当前交付STOPPED；显式nginx模式保留 |
| 已验版本恢复 | 固定Guardian核对真实致命退出、整树退休及独立CUDA探测，一次切换到本周期核准的备包 | 保留原Key/用量/预算/profile历史；回退再次失败保护，辅助失能不触发切换 |
| TLS/浏览器 | 系统OpenSSL按需加载，凭据独立有界读取/轮换；IPv4/IPv6、mTLS/本地CRL和CORS | 原生CPU/浏览器及真实TLS业务通过，坏证书保持有效旧上下文，模型不重启 |
| 音频服务 | [语音识别](../src/server/asr_service.cpp)、[翻译](../src/server/chat_audio_translation.cpp)和[语音合成](../src/server/tts_service.cpp)按资产启用。压缩音频在隔离进程按需使用系统编解码器 | [音频 API 与实测](../README.md#原生音频)覆盖转录、翻译、Speech 和 Chat 等组合。听感和相似度仍待人工验收 |
| 原生网页搜索 | [抓取与索引](../src/server/web_index.cpp)供 [Chat](../src/server/chat_web_search.cpp) 和 [Responses](../src/server/responses_web_execution.cpp) 使用 | 按部署策略限定来源，未配置时不影响普通文本请求 |
| 可选 Python 执行 | [隔离进程](../src/server/native_python.cpp)按需加载系统 CPython 3.12 | 显式托管 Python 代码仍需解释器。源码版 [METEOR](../src/server/eval_meteor.cpp) 在原有隔离与预算内由 C++ 执行。保留的 rev796 的这两项功能均使用 CPython。 |

实现入口：[原生HTTP](../include/q4t/server/chat_server.h)、
[鉴权与配额](../src/server/client_policy.cpp)、
[托管控制](../src/service/native_managed_owner.cpp)、
[原生封包](../src/service/native_service_pack.cpp)、
[独立入口](../src/service/ingress_main.cpp)、
[原生准入](../src/service/native_ingress.cpp)。Guardian既有GATEWAY
角色在新包管理原生入口；它不表示nginx依赖。外部前置不访问这条
私有IPC，也不控制q4t模型或Guardian生命周期。

当前版本恢复已完成针对性CPU、实际整树回退/工具业务，以及停机
发布回退再升级，见[R06交付](evidence/serve-version-delivery-20261112/README.md)。
[整根回退](SERVE_ROOT_ROLLBACK_2026-11-16.md)已在rev182补齐：现代保留根
执行原生outer，切根恢复该根最后持久化的版本状态；只递增全局revision，
不重建seed返还fallback/故障额度。核心/客户端/outer/profile独立保留。
Guardian等待诊断是实际预算结果的投影，不授予额外恢复权限。
NVML失能时首次加载的独立独占部署控制仍在R07实现，不能将既有
连续租约内的恢复能力等同于任意宿主的无监控冷启动。

2026-11-08 的入口基线中，151项不同CPU检查已覆盖伪造身份、未ready请求、额度保护、SSE中断、停止、
无nginx运行及可选前置；163来源锚点、8条原生路由和4个审计负控。
原始入口动态依赖仅标准C/C++运行库。真实JSON/SSE、工具和三类恢复
在同一严格租约3启动/18Chat/192.691秒内通过，179次NVML全OK；
身份、验收与操作边界见[结果](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)。
后续v4仅在启用TLS时加载系统OpenSSL 3；71项针对性CPU及1启动/
6Chat、53.720秒实际TLS短验和可回退交付见
[原生接入](SERVE_NATIVE_ACCESS_2026-11-08.md)。未开启TLS时不加载密码库。

## 构建与验证工具

[顶层构建](../CMakeLists.txt)要求 CMake 4.0+，host/device 标准均为 C++23，
默认目标 SM110a，本机使用 CUDA 13.3 和 g++-14。当前源码通过
[原生队列](../src/ple/linux_read_ring.h)直接使用 Linux io_uring。需要内核接口头文件
和创建设备本地队列的权限。启动时队列创建失败会使 PLE 初始化失败。波次内先提交完
全部请求，再核对完成数量、每次读取的标识与长度。异常结果按永久读故障传播，
[实机验证](evidence/ple-native-20261224/README.md)覆盖两种读取方式和故障边界。
[预分词](../include/q4t/text/pretokenizer.h)在每次调用内按两套固定规则依次处理缩写、
单词、数字、标点和空白。主模型单词含组合标记，其他配置按各自已有元数据校验。
保留分词互斥与原有内存边界。[差分结果](evidence/native-text-20261224/README.md)
覆盖切分、实际词表与回显。
[原生 Unicode](../src/text/unicode.cpp)从固定的 15.1.0 字符表取得属性、规范分解、
可组合字符和大小写映射。按规范组合类稳定排序并重组，韩文音节按算法处理。
回显将变化片段映射到原起点，其余字节沿用原位置增量。
分词、同意文本和通用对齐清洗共用这些操作。日韩语音对齐使用
[原生词边界](../src/audio/word_break.cpp)，根据 Unicode 属性划分范围。
汉字和假名以[固定词典](../third_party/licenses/unicode/word-break/README.md)
及片假名连续长度代价寻找最小总代价路径。韩文音节依连续区段处理。
兼容规范化只供词典查询，时间戳和原文定位继续引用输入字节。
[实机和差分记录](evidence/native-wordbreak-20261224/README.md)包含已知识别误差。
构建时还要满足[加密](../cmake/NativeCrypto.cmake)与
[文档处理](../cmake/NativeDocuments.cmake)的头文件及系统库检查。
[开发构建](../README.md#构建)单独输出，保留发布事务管理的 `build/q4t`。
直接 `serve` 的核心文本推理和[源码版本机服务](../README.zh-CN.md#从源码运行本机监护服务)
无需 Python。[构建选择](../cmake/ServiceCLI.cmake)默认链接原生 CLI，联建 Guardian。
[控制器](../src/service/native_controller.cpp)与[账本进程](../src/service/native_journal.cpp)
复用同一 Guardian 的进程树回收、内存准入和独占租约。[独立观察进程](../src/service/native_observer.cpp)
按需加载 NVML。原生状态与登记包状态分开。
[本机容量](../src/service/native_capacity.cpp)由 `service init --capacity-config` 一次性导入。
显式容量与原配置一起保存在 `q4t-local-capacity-v1` 中。模型启动许可绑定容量摘要。
控制器核实监听进程和就绪状态后，每代首次接纳前通过 `/v1/config` 核对槽位、
请求与内存上限、MTP、媒体开关和结构化后端。未收到完整响应时仍受原加载超时约束，
确认不符时写入 `capacity_mismatch` 并清理进程。已运行的模型不依赖定期读取配置。
[可选模型配置](SERVE_ACCESS.md#源码版模型配置)导入为 `q4t-local-models-v1`。
模型启动许可绑定规范化配置的摘要，含各模型路径。控制器核对目录以外的可观测字段，
不加载权重。辅助模型退化与配置不一致分别处理。
[启动内存报告](../src/server/progress_transport.cpp)复用私有启动套接字，
只在拒绝时发送一帧。控制器仅在就绪前按专用退出码退避，校验进程、
PID 命名空间、主机启动标识、服务及两级代次后才采信所需内存。
Guardian 在账本确认回收后才更新本次监护期间的最低启动余量。
[网关后端客户策略](evidence/native-policy-20261224/README.md)使用 `q4t-local-clients-v1`
固定原文件路径和摘要，支持与容量配置组合。载入时和就绪前均要核对身份。
[用量交接](evidence/native-usage-20261224/README.md)由本机控制器与模型完成。
[原生账本](../src/service/native_journal.cpp)通过独立线程读取内核内存数据，
不在事务循环中等待采样。Guardian 仅在新样本足够时授权新模型。持续临界压力触发
既有控制器回收流程，操作员停止和设备隔离优先。读数中断时保留健康模型并报告降级。
资源回收不承诺正常停机时的用量交接，不能确认时保留原有配额保护。
[固定网关](../src/service/native_gateway.cpp)用 `q4t-local-ingress-v1` 固定配置与运维口，
由 Guardian 在独立授权和重启预算内执行已核验的程序描述符。
网关向同一 Guardian 取回模型绑定，核对程序、代号、策略、协议和两个监听的归属。
绑定和准入满足条件才开放转发。网关替换保持模型和客户分钟账本，入口瞬时限速重新计数。
网关状态从 `q4t-local-ingress-v2` 起 绑定独立凭据记录、入口程序和内部令牌摘要。
[凭据管理](../src/service/native_access.cpp)将版本和请求回执一同原子提交。
初次接入前读取已提交策略。运行时[独立读取器](../src/service/native_access_reader.cpp)
异步读盘，网关确认子进程退出并校验密封快照后才更新鉴权。读失败沿用已有策略。
网关状态 `q4t-local-ingress-v3` 在此基础上增加[动态限额](../src/service/native_limits.cpp)。
原策略文件固定模型启动身份。控制器在启用配额前发布已提交限额，在线更新使用同一
模型的父进程通道。客户只能按顺序追加。停机期间跨版提交所需的兼容步骤在恢复用量前执行。
后端和运维监听仍要求可信主机。
[本机切换](../README.zh-CN.md#成对切换本机引擎与-guardian)由新引擎校验编译时固定的 Guardian
摘要、操作方提供的两个摘要和读取配置时取得的选择标识。独占实例与写入锁后检查持久停止
及未结授权，将容量一致的当前与上一版配置一同写入 `q4t-local-v2`。回退恢复原单份配置，
保留账本及隔离状态。两种操作均不启动模型。旧程序只能在回退到其能识别的格式后读取。
配置托管网关时可用 `q4t-local-release-v1` 在原配置外记录同一构建的网关摘要。
[构建时生成](../cmake/NativeIngressPin.cmake)的摘要和操作者提供的摘要必须一致，
切换及执行前均复核文件。网关路径固定在所选引擎旁，原配置摘要继续绑定凭据。
回退仅恢复紧邻上版的程序选择，密钥、限额和用量保留最新记录。
[登记版](STATUS.md#当前实际默认)的控制器、
日志账本和入口管理均使用 C/C++。原 rev796 管理程序仍需其固定的 Python。默认封装无需 nginx。
当前[迁移跟踪单](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)
保留多客户接入、发行登记及故障回退、应用工作进程与开发工具的迁移要求。
评估工具也使用Python；共享GPU验证lease及其局限见
[评估工具说明](../tools/evalscope/README.md)。

源码决定实际行为，模型config与固定上游实现用于核对数学语义，
数值合同与HTTP任务质量分别验收。历史与未接受研究见
[归档索引](ARCHIVED_RESEARCH.md)，不作为当前自动执行计划。
