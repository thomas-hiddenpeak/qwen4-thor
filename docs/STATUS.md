# 当前状态（2026-12-25）

## 当前实际默认

本机已登记 **默认 rev796**。登记时服务意图为 `STOPPED`，模型启动 0 次，13 份客户与恢复状态通过复核。[rev796 发行回执](evidence/serve-tool-registration-20261224/issued.json)

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `a067ba62d03157c2649dfba91b924dbe25cf7481c45100da048cea62fd7597e2` |
| 回退服务包清单 | `2dc70533945ec807d8ee7cc9b8dd19832aa54971b815cb093571656c9cc7450a` |
| 默认引擎 | `fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74` |

发行包为范围内 231 个方法中的 219 个声明了预期成功状态。其中 217 个完全一致，两项 Evals 按键查回还可返回 200。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。真实 24 小时运行由用户安排。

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

* [#1574 托管进程树回收](evidence/native-custody-20261225/README.md)在 Thor 的 20 组隔离场景覆盖真实进程退出、收养、丢回执和锁替换。评审后修复派生后身份读取失败及无关进程不可读导致的回收阻塞。仅原持有者确认内核无子进程后按顺序退役，保留停机、隔离和重启预算。自执行子入口限测试程序。登记 rev796 未变，仍须接入生产部署、设备准入和监督循环。

* [#1572 外层监护计次](evidence/native-outer-20261225/README.md)联合核对登记版外层启用、核心停机。Thor 隔离目录 448 次对照、69 次拒绝。复审修复父目录仅可穿越时联合核验失败。复现并修复两种历史都过期后旧请求被再次接受。跨启动使用模拟记录，未接管登记服务。后续须接入进程树托管、设备授权和发行迁移。

* [#1570 托管重启账本](evidence/native-managed-ledger-20261225/README.md)在 Thor 完成 339 次状态与回执对照，167 次拒绝。只读检查登记账本第 0 版，隔离副本新旧写端交替到第 7 版，停机仍保留一次重启消耗。登记 rev796 保持 STOPPED。待接入托管监督、设备授权和实际切换，继续消除[生产依赖](ARCHITECTURE.md#生产依赖边界)。

* [#1568 绑定独立资源组启动本机服务](evidence/native-resource-entry-20261225/README.md)已完成 Thor 前台验收。撤销准入前后，同一代模型两次 Chat 均返回 42。修正相同服务 UUID 的其他目录误停当前实例。最终执行前准入失效时退役原授权并等待，避免记录虚假模型故障。已确认进程、端口、资源组和 GPU 租约清理。未更换登记包。设备授权、外层托管恢复、容量切换、其余生产依赖和综合发行仍待完成。

* [#1566 独立资源组管理](evidence/native-resource-admin-20261225/README.md)由 C++ 完成创建、中断恢复、跨启动续建和撤销。复审修正路径编码超限后残留内核组，撤销前预留全部修订号。Thor 15 组实测及四程序直接链接检查通过，历史启动使用模拟标识。进程进入、设备授权、生产切换和新发行仍待完成。生产控制器接入时须在心跳等待中轮询采集，按真实节拍验证两秒内的连续性。

* [#1564 有界资源采集](evidence/native-sampling-20261225/README.md)已接入源码核验命令。Thor 隔离控制器连续读取两份不同内核采样，监控卡住时主循环继续，残缺回包在进入缓存前拒绝。临时组已撤销，生产控制器的生命周期、授权和发行资格仍待完成。

* [#1562 资源组核验与采集](evidence/native-resource-20261225/README.md)已在 Thor 的独立 cgroup v2 安装上通过。旧管理器接受原生样本，组外采样和限额、权限漂移被拒。复审补齐仅允许穿越的父目录兼容，空组已撤销。三程序仅引擎命令有变化。生产自动采集、安装、实际切换和发行资格待完成。

* [#1560 运行中容量切换](evidence/native-profile-health-20261225/README.md)在隔离控制器中与原管理器逐轮对照 1,596 次一致。复审修复接收回执期间采样导致的提前排空。资源样本与模型代号为模拟数据。生产三程序摘要未变，内核资源组核对、实际排空、启动授权与新程序资格仍待接入。

* [#1558 主轻档异步账本](evidence/native-profile-io-20261225/README.md)已验证丢回包、卡住、限次恢复和回收后采样。评审复现并修复同进程写锁等待误计驻留时间。Thor 隔离副本从第 198 版到第 202 版，旧读端核对 124 份原回执与 4 份新回执。源码命令读取中替换目录会失败。写端仍限内部控制器组件，实机切换、启动授权和新程序资格待接入，登记 rev796 保持 STOPPED。

* [#1556 电话媒体保护](evidence/native-srtp-20261225/README.md)已在缺少 libSRTP 开发头的 Thor 构建。复审修正发送源轮换与旧托管清单。2,630 个包与原库双向一致，19 项回环、独立固定报文和 55 项打包测试通过，4 次装载跟踪未见 libSRTP。共享实现通过 302 项应用和 21 组网关检查。登记 rev796 保持 STOPPED。音频、WebRTC、信令等[生产依赖](ARCHITECTURE.md#生产依赖边界)、托管执行与资格仍待完成。

* [#1554 原生静态 WebP](evidence/native-webp-20261224/README.md)已移除构建头文件和解码时系统库。1,950 次原图和预览对照一致，7 项宿主合同通过。Thor 上无损和透明有损输入、流式查回、错误 400 与同代 Chat 通过。登记保持 rev796、STOPPED。[其余生产依赖](ARCHITECTURE.md#生产依赖边界)、托管执行授权及资格仍阻塞正式发行。

* [#1552 主轻档切换账本](evidence/native-selection-20261224/README.md)已在 Thor 只读核对登记账本第 198 版和 128 份回执。隔离副本三笔新旧交替写入可回读。评审修正迁移后原请求重放，两种格式共 482 次一致对照、175 次拒绝及 11 组宿主检查通过。生产命令只读，控制器实际降级恢复、执行授权与新程序资格待接入。登记 rev796 保持 STOPPED。

* [#1550 恢复资格核验](evidence/native-profiles-20261224/README.md)已在 Thor 对照 rev796 主包、随版回退包和另行保留的 rev794。原生命令和原校验器均接受三包六档记录，70 项异常和 5 项读取中替换均拒绝。当前仅核对历史绑定。仍需迁移持久切换状态、恢复预算与执行授权，为新程序重做受影响的资格。登记仍为 rev796、STOPPED。

* [#1548 应用加密与校验](evidence/native-crypto-20261224/README.md)在源码版移除应用层 libcrypto 加载。302 项应用、21 组网关和 261 组合成对照通过，公开程序复现相同结果。Thor 单代复验加密续问、密文篡改拒绝、WebSocket、分块上传和 Chat。登记 rev796 保持 STOPPED。TLS、HTTPS 文件获取与 SIP 等[生产依赖](ARCHITECTURE.md#生产依赖边界)、托管迁移和发行资格仍待完成。

* [#1546 主模型身份](evidence/native-assets-20261224/README.md)为新建本机实例固定两组摘要。11 份元数据内容与 223 项文件身份均与登记版主、轻档相符。33 组生命周期、21 组网关及 Thor 单代 Chat 通过。复审后拒绝存储与模型目录重叠，补验 18 组。旧状态沿用原校验，新建受监护网关须匹配构建。登记保持 rev796、STOPPED。后续继续托管降级恢复、发行迁移和[生产依赖替换](ARCHITECTURE.md#生产依赖边界)。

* [#1543 原生图像解码](evidence/native-image-20261224/README.md)移除 stb_image。510 份 PNG、JPEG、静态 GIF 的 RGB 和 RGBA 与原版一致。95 项宿主、64 项 PNG 边界、3 项进度、配额及内存故障检查通过。Thor 文档、图表、视频帧和两种颜色答对，损坏 PNG 返回 400，随后同代 Chat 返回 42。复审修正 PNG 尾部填充与透明度，实机补验通过。登记保持 rev796、STOPPED。正式发行仍需完成[生产依赖替换和托管迁移](ARCHITECTURE.md#生产依赖边界)。

* [#1542 启动与状态查询](evidence/native-launch-20261224/README.md)已修复源码版本机启动被短暂读锁拒绝的问题。31 组生命周期和 21 组网关检查通过。Thor 实际重叠约 107 毫秒，单代 Chat 42，停止与资源回收正常。登记版 rev796 保持 STOPPED。

* [#1540 原生约束解码](evidence/native-grammar-20261224/README.md)移除 XGrammar 与 DLPack。201 项宿主测试通过，含 6 项真实词表。143 份 Lark 语法与旧版对照一致，未知导入已从误报 502 修正为 400。95,480 步对照有一个有效位差异，已用独立递归规则验证。Thor 同代完成 JSON、SSE、自定义工具查回项目资料、指定函数和拒绝路径。rev796 仍为 STOPPED。剩余[生产依赖](ARCHITECTURE.md#生产依赖边界)与登记迁移继续。

* [#1538 原生 XML 和 HTML](evidence/native-markup-20261224/README.md)移除 libxml2。92 项宿主、6,775 项原对照和 132 项评审回归通过。另核对旧编码别名及后续网页声明。Thor 分别上传 UTF-8、GBK 的 PPTX，拒绝 DTD 和错误字节序，按原文件 ID 取得 7319，删除与同代 Chat 通过。rev796 保持 STOPPED。部分旧字符集仍经系统 iconv，剩余[生产依赖](ARCHITECTURE.md#生产依赖边界)、旧登记迁移与回退验收继续。
* [#1535 原生 ZIP](evidence/native-zip-20261224/README.md)已完成[剩余编码迁移](evidence/native-codecs-20261224/README.md)，移除 libarchive。65 项宿主、930 次读、130 次写、588 个编码正例通过。Thor 验证 19 成员混合包、旧包、拒绝损坏版本后回读、同代 Chat 与清理。rev796 仍为 STOPPED。媒体、结构化生成等[生产依赖](ARCHITECTURE.md#生产依赖边界)和登记迁移仍阻塞正式发行。
* [#1533 原生技能清单](evidence/native-skill-20261224/README.md)移除 LibYAML 头文件和运行时加载。34,993 次对照一致，13 项宿主测试通过。末次空值边界只做宿主复验，沿用 b416cfd2b 的 Thor 导入、拒绝后读取、ZIP 复用及同代 Chat 通过。该阶段的 ZIP 依赖由 #1535 接续。rev796 保持 STOPPED，正式发行仍待[依赖迁移](ARCHITECTURE.md#生产依赖边界)和登记回退验收。
* [#1531 原生正则](evidence/native-regex-20261224/README.md)已移除结构化构建中的 Rust 工具链和静态库。149 项宿主测试通过。171,776 次对照中有 92 次来自旧版错误接受了已排除字符，独立集合运算复核 2,904 次均正确。Thor 复验 JSON 与 SSE 工具调用、中文 Schema、无效正则 400、资源超限 503 和同代 Chat。登记仍为 rev796、STOPPED。剩余[生产依赖](ARCHITECTURE.md#生产依赖边界)、私有 MPS 和登记迁移仍阻塞正式发行。
* [#1529 原生模型配置](evidence/native-models-20261224/README.md)对齐登记主包九项辅助模型配置，导入时复用引擎的资源规划，拒绝预算不足的工作区和无法传给命令行的名称。Thor 验证了向量、转录与对齐、合成、别名 Chat、缺失资产隔离和启动内存不足退避。私有 MPS、旧登记迁移、完整回退和剩余[生产依赖](ARCHITECTURE.md#生产依赖边界)仍阻塞纯 C++ 正式发行。
* [#1527 原生对象存储配置](evidence/native-objects-20261224/README.md)接入目录、限额和逐代核对。Thor 同版两份安装间切换和回退后可按原客户查回，另一客户两代均为 404。未迁移已登记的数据。rev796 仍为 STOPPED。16 KiB 导入和拒绝反例已复核。待接入 [#1529 辅助模型](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1529)等其余部署设置，处理[生产依赖](ARCHITECTURE.md#生产依赖边界)和正式发行。
* [#1525 原生内存保护](evidence/native-memory-20261224/README.md)将读数与持久事务隔离。授权及配额等待后创建进程前分别核对 4 GiB，持续 2 秒低于 1 GiB 时走原回收预算。失读保留健康模型。主机覆盖一分钟等待、压力和卡读，修复前后各一代 Thor HTTPS 通过。rev796 保持 STOPPED。物理硬上限、托管配置、登记迁移及[外部依赖](ARCHITECTURE.md#生产依赖边界)仍待解决。
* [#1523 原生三程序切换](evidence/native-release-set-20261224/README.md)支持一起更换引擎、Guardian 和网关。Thor 回退后原配置逐字节恢复，撤销的密钥仍返回 401，同一分钟仍受限，四份状态未被覆盖。跨文件系统复验 20 组通过。保留 rev796、STOPPED。正式切换仍需资源保护、托管配置及发行包迁移和[依赖替换](ARCHITECTURE.md#生产依赖边界)。
* [#1521 原生客户限额](evidence/native-limits-20261224/README.md)支持在线调整、追加客户和跨代用量查回。评审后修复发布回执延迟遇上停机导致用量未保存的问题，17 组主机网关检查通过。Thor 两代 HTTPS 在首笔扣额后 41.311 秒仍拒绝超额请求，五次成功 Chat 均返回 42。登记保留 rev796、STOPPED。待补资源保护、部署与回退迁移及[其余生产依赖](ARCHITECTURE.md#生产依赖边界)。
* [#1519 原生凭据管理](evidence/native-access-20261224/README.md)支持已配置客户的提案、在线轮换、撤销和按请求查回。Thor 上新旧密钥共用 RPM，网关替换后沿用版本 2，旧密钥仍返回 401。主机另验第 129 笔回执淘汰与 v2 回退。设备仍为 rev796、STOPPED。后端限额见 #1521。
* [#1517 固定客户网关](evidence/native-gateway-20261224/README.md)已由原生 Guardian 直接监护。Thor 上 TLS 入口被终止后 5.555 秒恢复，模型和控制器未更换，客户 RPM 仍生效。三程序直接链接检查及反例通过。登记保留 rev796、STOPPED。在线换钥见 #1519。
* [#1515 跨代用量交接](evidence/native-usage-20261224/README.md)接续原生回环服务的 v3/v4 客户预算。正常停机后同一窗口超额仍返回 429，另一客户可调用。无可信前代和 v2 重启保留完整分钟保护。30 项监护合同、2 项边界、两代 Thor Chat 和控制器故障隔离通过。登记版仍为 rev796、STOPPED。网关生命周期见 #1517。
* [#1513 固定客户策略](evidence/native-policy-20261224/README.md)把本机监护的启动、就绪和回退绑定到同一网关后端策略。三个临时客户的身份、RPM/TPM 与已存结果隔离通过。默认回环仍无鉴权，前端 API Key 和 TLS 见 #1517。
* [#1511 转录统计与 PNG 编码](evidence/native-deflate-20261224/README.md)使用原生 C++，两条路径不再加载系统 zlib。修复窗口边界后通过 6,480 个差分样本、19 项主机用例和同代转录、WebP 流式、查回与 Chat 实机短验。当时的 WebP 解码依赖由 #1554 接续。登记保持 rev796。
* [#1509 原生国际化标签校验](evidence/native-idna-20261224/README.md)移除结构化域名与邮箱对 libidn2 的运行时加载，修正 Python 读端扩展 I 字符。[新单轮包 `55214cec603d`](evidence/native-idna-20261224/README.md#单轮客户端交付)已核验，设备和续答、项目标题包沿用原版本。[语义清单](serve-input-semantics-v1.json)已覆盖标签属性和编译处理。51 项主机测试与 1,354,259 条独立对照通过。实机发现必填枚举无解走到 502，修正后编译阶段返回 400，同代 Chat 通过。源码与登记包的差异仍见[生产依赖边界](ARCHITECTURE.md#生产依赖边界)。

* [#1507 本机原生容量](evidence/native-capacity-20261224/README.md)支持初始化时导入 v1/v2 容量，逐代核对实际配置。容量不符会持久隔离。缺少结构化后端的构建会提前拒绝接管显式配置。20 组主机合同、两种停机升级回退和 Thor 双槽两条并发 Chat 通过。限可信本机，显式配置仍要求结构化后端。私有 MPS 管理与发行迁移待办。rev796 保持原登记。

* [#1505 日韩对齐词边界](evidence/native-wordbreak-20261224/README.md)用 C++ 和固定数据替换最后的 ICU 链接。引擎与 Guardian 通过严格直接链接检查。743,427 条对照、34 项主机测试、两版真实日/韩/中词时间戳与 Chat 通过。修正旧版首请求长音符分词不稳定。两版均有日语错词和韩语空格差异。正式纯 C++ 发行仍受静态组件、动态加载、外部执行与托管策略迁移限制，见[依赖边界](ARCHITECTURE.md#生产依赖边界)。rev796 保持原登记。

* [#1503 原生 METEOR](evidence/native-meteor-20261224/README.md)在隔离进程内用 C++ 评分。旧算法与词表转换器已迁至[工具仓库](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/6)。评审修正字面后缀后，13 项主机合同、6 项进程检查、真实 Evals 六项评分和跨客户隔离通过。显式 Python 工作区等依赖仍待解除。rev796 保持原登记。
* [#1501 原生 Unicode](evidence/unicode-native-20261224/README.md)覆盖分词、回显、语音同意及对齐清洗。修正首轮 760 个偏移差异后，3,531,562 组对照、50 项主机用例、一次实机 Chat 和两次原文回显通过。另补验独立模板探针与嵌入校验环境。该阶段仍保留的日韩对齐依赖已在 #1505 处理。
* [#1499 原生预分词](evidence/native-text-20261224/README.md)移除引擎对 `libicui18n` 的链接。两套规则逐段对照、3,000 组词表结果、46 项主机测试和 Thor Chat、原文回显通过。当时的严格直接链接检查检出 `libicuuc`。继续保留登记版。
* [#1497 本机成对升级与回退](evidence/managed-native-20261224/README.md)两代程序各完成一条 Chat，切换保留账本，回退恢复上版配置。评审后修正非法目录名与多配置摘要，复验 14 组 CPU 合同和实物离线切换。仅适用于原生本机入口。正式登记仍为 rev796，发行双包与多客户控制面迁移继续由 #1491 跟踪。
* [#1495 监护入口隔离](evidence/guardian-split-20261224/README.md)将旧配置读取和脚本账本命令移出默认 Guardian。五种账本错配分别验证。旧版通过单独的兼容构建保留。首次租约因并行账本用例中止，分开执行后，实机一代模型与一条 Chat 通过。
* [#1493 原生读盘](evidence/ple-native-20261224/README.md)已移除源码构建的 liburing 依赖。修正等待提前返回后，14 项 CPU 测试和 Thor 单次加载、三条 Chat 补验通过。故障合同已绑定队列实现。旧登记与公开预发行版保留原依赖。
* [#1491 源码迁移](evidence/native-control-20261224/README.md)已在独立评审修正后复验 C++ 本机服务，并核对[六项独立 Python 工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools)。直接构建与本机监护无需管理解释器。本机入口限可信回环。[生产依赖](ARCHITECTURE.md#生产依赖边界)尚未清零。登记版仍用原控制面，TLS、配额、发行事务、故障回退及其余工具迁移继续跟踪。源码操作见[本机服务](../README.zh-CN.md#从源码运行本机监护服务)。
* [Thor 公开预发行版](releases/serve-rev796-preview.1.md)提供精简源码和独立的 Linux aarch64 直接推理程序。导出提交 `98c5b7df7` 与在机签封双包分别验收。请勿用下载文件替换已登记程序。托管命令仍依赖随包管理代码及固定的 Python 解释器。
* [本机主备登记](evidence/serve-tool-registration-20261224/registration/README.md)已完成。受控内网可用原生 TLS、独立密钥、工具回填与写入查回。已登记仍为停止状态。切换前先核对[运行条件与回退](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制)。
* **如何选客户端**　两个角色各带 18 个客户端文件。独立包 `0d81da1c825a` 的七份代码与类型文件均一致。工具续答和项目标题仍取各自的[完整独立包](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。写入结果未知时保留原请求，按[操作类型](SDK_METHOD_COMPATIBILITY.md#按操作选择恢复方式)查明。
* [本轮部署核对](evidence/serve-tool-registration-20261224/registration/condition-match.json)覆盖全部 37 项条件、36 个来源 Issue。[两份原生源码](evidence/serve-tool-delivery-20261223/programs.json)沿各自的父链导出。此前的拒答、首次 CI 失败、内存准入拒绝和[浏览器默认采样未完成](evidence/serve-signed-service-20261224/README.md)继续保留。监督器首次超时 [#1314](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) 尚未定位。
* [当前有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)保留 13 项总任务。本阶段在 #1465 实际交接后结束。后续变更先核对[主线与在机差异](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。用户安排[24 小时长稳](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)前须实时检查余量。现有检查耗时不计入长稳，R07 暂缓。

## 查找交付差异与历史

[英文首页](../README.md) · [简体中文首页](../README.zh-CN.md) · [双语维护要求](DOCUMENTATION.md#先判断哪项事实变了) · [原生入口和可选 nginx 的依赖](../README.md#license-and-third-party-notices)

[登记前进展](HISTORY_STATUS_2026-12-24.md) · [逐项验收与旧版限制](HISTORY_DELIVERY_QUEUE_2026-12-24.md)

[项目资料查询与回归选择](HISTORY_STATUS_2026-12-20_PROJECT.md) · [上一轮接续记录](HISTORY_STATUS_2026-12-20.md) · [交付和验收快照](HISTORY_DELIVERY_QUEUE_2026-12-20.md) · [更早状态](HISTORY_STATUS_2026-12-19.md) · [日志](log/README.md)
