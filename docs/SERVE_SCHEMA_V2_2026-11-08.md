# A05：标准结构化输出与组合能力

## 2026-12-24 源码版域名与必填枚举

[原生标签校验](evidence/native-idna-20261224/README.md)使用固定 Unicode 15.1 表、
Punycode 往返和 NFC 校验。仍接收 ASCII 域名。域名或邮箱的 `xn--` 标签不再需要
运行时加载 libidn2。已登记的 rev796 和旧客户端保持原依赖与字符范围。

只允许返回结构化内容时，若隔离编译器能证明必填值无合法选择，例如唯一枚举值
`xn--pkf.example` 违反 `hostname`，非流式 Chat 在生成前返回 HTTP 400
`constraint_compile_failed`。已开始的流仍走原错误协议。修正声明后再重新请求。
可选字段、空数组、允许的其他类型或工具分支仍可能满足请求。检查只传播已知空集，
不求解所有正则或递归约束。生成中断和资源、工作进程故障仍按原分类处理。

## 2026-12-16 的客户端和原生格式校验

Python 和 Node [独立客户端](evidence/serve-reader-formats-20261216/README.md)在交出严格工具参数和结构化回答前检查 9 种字符串格式与锚定字面量。Responses 使用模板时也保留本轮显式工具的约束。原生校验器补齐双向文字域名的数字检查。四条读取路径各通过 2,541 个样本，六版 SDK 离线恢复 200 次。Thor 隔离账本保留四种任务状态。rev792 随包版本保持不变，原生修改待综合发行。系统库 libidn2 仅在检查国际化域名的 ASCII 编码标签时使用。下文早期阶段的开发模块状态保留作历史记录。

A04已交付f8677aaf。继续总计划A05，下面是同一任务的实现顺序，
不是删除剩余能力或停止总目标的理由。依据为2026-11-08抓取的
[官方结构化输出指南](https://developers.openai.com/api/docs/guides/structured-outputs#supported-schemas)，
本机原文保存在`.q4t-work/serve-schema-v2-20261108/reference`。

## 确定缺口

- 本地v1拒绝`$defs/$ref`、递归、`anyOf`、数值enum/const与数值/
  pattern/format；规模仅8层/128节点/32枚举，低于官方范围。
- Qwen原始XML参数不能区分字符串`null`与JSON null，属性名/值
  包含闭合标签时也不能直接无损使用；须补模型适配，不能删能力。
- 固定XGrammar的number multipleOf会被忽略，integer在部分范围
  组合也忽略multipleOf；float范围固定6位生成精度。仅放宽本地
  allowlist不能保证约束，必须补自己的精确适配与最终校验。
- JSON response_format与工具、结构化与session/prefix cache当前
  被拒绝，媒体组合与结构化SSE也需真实核对，不能只改发现接口。

## 实施与验收

1. 共享schema图与十进制精确值：本地JSON Pointer、递归与anyOf、
   enum/const、声明次序、required/null，明确资源上限和错误路径。
   数字比较/整除不能经binary64四舍五入或容差接受错误输出。
2. 有界生成语言与独立值校验：完整官方关键字，pattern/format与
   数值约束的组合不被忽略。复用现有隔离worker和静态regex解析器，
   无新增外部运行服务；展开过大属于资源失败，不冒充已实现通过。
3. 工具模型适配与协议组合：复杂/nullable参数保持标准arguments，
   JSON与工具按实际输出分支处理；session/cache、媒体与取消不丢
   状态或放松约束；SSE逐片可见但成功终态及EOF仍是使用屏障。
4. 最终编译零警告，按受影响schema/语言正负例、解析/SDK/缓存与
   工作器边界冻结CPU清单。真实业务普通组≤2启动/8Chat/900秒，
   媒体独立组另列具体清单；不跑完整性能或全模型正确性。
5. 真实通过后可回退交付并继续A06等全部总计划。当前仅开发，
   不把未接入的校验/编译器帮助函数当成对外能力已经完成。

官方基准范围包括10层、总5000属性、总1000枚举及相关字符串规模；
保留有界编译、进程资源与输出预算。标准子集之外的扩展不默默降级，
但官方范围内的缺口不能以unsupported或文档说明结案。

## 基础模块开发进展

schema图与精确十进制帮助模块已编写，尚未接入HTTP/生成路径。
覆盖本地引用/递归/anyOf、精确enum/const、数值范围和整除、Unicode
长度与标准规模；pattern/format必须提供实际checker，缺失时明确
失败，不会跳过。现有生产v1保持，下一步生成语言及字符串checker。

`build-01/02`零警告；9项针对性CPU检查最终通过（含1717组独立整数
余数对照）。首轮8/9通过，$ref错误路径夹具未使用既有转义格式，
修正并统一根引用错误路径后仅重验该项通过。原件保留在
`.q4t-work/serve-schema-v2-20261108/cpu-01/02`，未运行GPU。

有界正则交集与精确数值生成帮助模块已完成7项CPU检查：Unicode
断言/长度交集、独立匹配与工作预算、十进制范围/multipleOf、超过
2^53的整数、243个独立整数余数对照及空区间。首轮数值组合触发
资源限额，第一次子集乘积修复仍有Unicode边重复；两次失败保留。
最终改为可达状态集合乘积、同目标区间合并、无断言图不区分类别，
没有提高8Mi工作量/4096节点限额；受影响7项全部通过。
`build-03`—`build-07`零警告，原件在`cpu-03/04/05`。累计16项不同
帮助模块检查通过，仍未接入HTTP/默认程序；下一步完整schema生成
及格式checker，然后接入请求、工具、媒体和缓存组合。

## 组合编译与字符串最终校验开发

组合schema编译帮助模块已支持保持引用身份的递归、anyOf与同级约束
交集、精确enum/const筛选、多multipleOf精确LCM、声明顺序对象和
可选字段、数组范围；5000属性实际EBNF编译/匹配通过。生成字符串
经统一JSON编码器保护引号、控制字符及工具闭合标签。`cpu-06`的
6项新编译用例与6项受影响图校验全部通过；尚未接入HTTP。

原生最终值checker已实现9种格式和pattern共同生效。引入MIT许可的
[JSON-Schema-Test-Suite固定数据](../tests/fixtures/schema_formats/README.md)
（245a45abc90190c0bff04d97e6d2b541b4bb9f12）；439个外部字符串用例
最终通过。首轮hostname有24项失败，揭示Punycode/IDNA2008上下文
规则缺口；修正末尾点规则并复用本机libidn2的register接口后全部
通过。38项本机IDNA定向诊断与首次失败均保留，修复后只重验hostname、
email与直接受影响的组合/依赖错误。库不可用、分配失败、非法编码
保持不同结果，不把依赖失败变成schema无解或非法用户值。

日期/时区/闰秒校验按RFC3339；本地已知闰秒表依据2026-11-08读取的
[IERS Bulletin C 72数据](https://hpiers.obspm.fr/iers/bul/bulc/Leap_Second.dat)，
有效期至2027-06-28。无请求时网络查询。其余格式依据
[JSON Schema格式规范](https://json-schema.org/draft/2020-12/json-schema-validation#section-7.3)
与[RFC5321 Mailbox](https://www.rfc-editor.org/rfc/rfc5321.html#section-4.1.2)。
原始web摘录保存于reference/formats-web-excerpts.txt；直接抓取首个
规范收到HTTP403，使用浏览工具摘录，未冒充完整原站下载。

`build-08`—`build-11`零警告，`cpu-06/07/08`保留原件。累计35项不同
CPU帮助模块检查最终通过；0 GPU，默认f8677aaf仍保持。

### 尚需完成才能对外验收

- 字符串生成语言必须同时满足pattern/format/length，尤其时间的
  时区与闰秒、hostname的IDNA上下文；不能用宽泛正则替代这些规则。
- libidn2仅是开发帮助模块按需调用的系统库（本机2.3.7），不是新
  服务程序，也尚未进入当前发行。实际接入必须留在有界隔离worker，
  包含最终值检查、加载失败/恢复和错误传播；不能把新库加载放进
  健康模型的关键路径。发行前登记依赖、许可和可用性信息。
- 完成约束模式下精确数字的JSON读入/输出容量合同，不能因保留数字
  原文就忽略现有binary64解析边界。
- 统一HTTP/schema/模型工具参数适配和真正的结构化增量SSE；完成
  JSON与工具、会话/prefix cache和媒体组合，再做已冻结业务短验。

上述均保留为A05必做事项；帮助模块CPU通过不代表A05交付或总目标完成。

公开host构建也已完成（XGrammar/CUDA关闭），3项直接相关native格式/
依赖错误检查通过，复用其余身份未改的CPU证据。首次配置缺OpenSSL
头文件路径而失败，复用此前已接受的本机头文件后构建零警告；未
安装系统软件，失败保留在public-build-01。最终build-12零警告。

下一步的生成保证采用现有语法mask加隔离worker内的增量语义检查：
字符串完成前检查候选token对应的格式值，拒绝不合法的闭合；引用/
anyOf保持仍可能满足的分支，完成后再做独立完整值校验。IDNA加载与
最终checker均留在worker的时间/内存边界内，依赖错误保留独立协议
状态。需验证候选检查预算、UTF-8/转义跨片、多个值/分支、取消与
worker回收；增量parser/图校验帮助模块已开始实现，token mask与
worker实际接入尚未完成。

增量JSON prefix与schema图的前缀检查已完成8项针对性CPU：每个字节
截断的UTF-8/代理对/转义、严格语法/重复键、协议后缀消费边界、
字符串闭合时格式检查、anyOf存活分支、精确数字完成时检查、递归/
const/长度及资源/依赖错误保留。build-13零警告，cpu-09全部通过；
累计43项不同CPU帮助模块通过。该帮助模块仍未接入实际token mask，
不能据此声称对外生成已具有新增格式保证；0 GPU，默认不变。

## 隔离worker接入与真实词表发现

新增字符串语法与schema token guard已接入开发版grammar worker，尚未
从HTTP planner启用。worker对完成值独立检查并输出绑定schema/工具
作用域/精确值的摘要回执；父进程接收有界回执，解析器消费仍待完成。
系统IDNA检查限定worker，独立dependency错误可在编译阶段返回503，
未修改模型健康/重启决策。JSON reader新增显式精确数字模式，普通
模型/配置解析默认仍拒绝binary64越界；HTTP入口尚未启用新模式。

引用深度4项、格式语法与精确数字7项、语义guard及实际隔离worker
7项通过（cpu-10/11/12，累计57项不同A05用例）；439个外部字符串
同时用于语法+独立checker核对。build-14至18零警告，0模型/0 GPU。

真实248k词表和1024字节字符串检查cpu-13在第4个token触发2秒
单步超时。mask-diagnostic-01在20秒CPU上限内定位：语义过滤约
1.2ms，词法mask随字符串长度从0.65秒升至4.91秒，未完成即终止。
首个仅整理JSON编码的修复仍在同位置超时（cpu-14：其余15项
受影响检查通过）。原件保留，不增大生产超时。继续修复生成语言
的普通字符递归表示，并针对失败及受影响语言检查重验。

HTTP/schema/工具/缓存/媒体组合和真实业务验收继续必做；当前默认
f8677aaf及服务包没有替换，A05和总目标均未完成。

实际修复已通过：将正则状态自循环直接输出为字符类重复，并在JSON
编码中保留普通Unicode的连续字符类，避免每个字符追加匹配栈。
build-19/20/21零警告；cpu-15的15项受影响语言/格式/实际worker
检查通过，真实248077词条、150个token、1024字节字符串及闰秒
值完成，仍保持2秒单步限额。首次仅JSON编码的失败不删除；这里只
接受业务缺陷修复，不据CPU结果宣称HTTP性能优化或整模型验收。

cpu-16的6项worker协议检查通过：schema绑定不匹配拒绝、host专用
故障注入分别传播dependency/resource，以及新请求正常恢复；复验
既有取消回收、内存上限、thinking和forced token事务。注入代码仅
在host测试ELF，不在生产worker；这不是移除本机系统库的实测。
累计60项不同A05用例通过，另复用/重验受影响旧合同；下一步父进程
消费回执、HTTP/schema规划及模型工具参数适配，0模型/0 GPU。

生产q4t_server静态目标和公开host（XGrammar/CUDA关闭）也构建零
警告：build-22/public-build-03。公开host定向4项JSON/引用/prefix
检查通过（cpu-public-02），复用其余已过且未改的证据。新worker
依赖/语法代码进入开发构建但未进入默认包；未启动模型进程。

## HTTP规划、工具JSON适配和回执终态开发接入

2026-11-08：开发版已使用schema v2图校验请求，复杂工具通过单一
原生arguments参数保持原始JSON对象，模型定义中的本地引用正确
重定位；历史支持任意JSON键、null/字符串、精确十进制及标记转义。
响应按字节增量解析，父进程只比较隔离worker的schema/工具名/值
回执，不加载IDNA库。JSON response_format可与工具同时声明，
根据输出选择JSON正文或工具序列；JSON正文与推理也逐片发送，
截断、回执缺失/错值/错作用域/额外回执均无成功终态。

Chat/preflight精确读取schema数字，生成参数仍拒绝非有限值；修复
超大数组长度上限进入整数转换的风险，并保持传统参数历史的有限
十进制原文。空闭合对象、引用数组和精确错误路径已覆盖。

build-23/24及26/28零警告。cpu-17为7/7，cpu-18为9/10（旧用例
固定片段数量），cpu-19为26/27（旧用例要求缓冲正文）；断言分别
改为实际重组内容/终态并定向通过。cpu-20的5项和prefix-01的2项
全部通过。新增真实planner→worker→parser及回执检查5项、精确
历史1项，累计70不同A05 CPU通过；旧检查只重验直接受影响项。
build-25发现独立prefix校验目标遗漏现有模块链接，改为链接真实
q4t_server后恢复；build-27的测试名称空间遗漏修正后build-28通过。
所有首次失败保留，不新增GPU/模型启动，不替换默认f8677aaf。

公开请求schema、能力声明、客户端与缓存/媒体组合仍在继续同步，
GPU真实业务和交付未完成；本开发提交不表示A05或总目标完成。

## 公开请求schema、能力发现与资源错误同步

2026-11-08：公开request/message/vision/OpenAPI合同已同步本地引用、
anyOf、精确数值、format/pattern及JSON/工具组合；任意JSON历史键不再
作为函数名拒绝。128工具声明实际进入worker，超出官方上限拒绝。
能力发现报告v2真实上限和增量输出；schema资源预算错误、运行中
worker依赖/资源/超时保持独立code及503，失败终态不带成功usage。

build-29零警告，包含生产探针及原独立HTTP生命周期目标；补齐其
custom/schema链接依赖。独立CPU探针probe-build-01也零警告通过。
input-01精确冻结49项公开schema/生产规划对照全部通过；cpu-21
五项通过，新增2项使累计不同A05 C++ CPU用例为72。
生成文档第一次check发现clang-format后来源hash变化，保留旧语义
文件与失败记录并重新生成；请求形状未变，不重复49项验证。

默认f8677aaf未替换，0模型/0 GPU。示例客户端仍有旧组合与数值
限制，继续实现客户端、缓存和媒体组合及真实HTTP验收；不将公开
shape通过冒充生成/业务交付，A05与总目标保持进行中。

## 客户端精确数字与组合开发接入

2026-11-08：Python/JS示例与视觉离线构造入口移除旧JSON+工具、
根引用、必须user和64KiB schema限制，与服务v2的2MiB预算一致。
实际工具结果与消息顺序保留；缓存组合仍待下面的状态布局实现后
同步开放。Python通过标准库Decimal，Node通过ExactJsonNumber或
BigInt表示超出常规浮点范围的数据。传输保持JSON数值token，不转
字符串、不先舍入；普通控制字段/usage仍按其原有限数值合同读取。

JS精确数字序列化使用JSON.rawJSON，当前固定Node24.18.0具备该
原生能力；缺少时显式报错，不悄悄损失精度。没有新增库/服务依赖。
Python极端指数超出Decimal容量时保持ProtocolError。UTF-8非法
字节和输入字节上限在Node离线入口拒绝。客户端终态/EOF后才执行
工具的规则不变，允许schema与工具并存不等于立即执行半个调用。

client-01：16 Python、6 JS schema、16实际固定SDK/传输检查通过；
client-cli-01的精确数字与坏UTF-8两项通过；client-02新增极端
指数错误及受影响精确编码两项通过。累计本组17不同Python、22 JS
和2 CLI。记录实际发送字节及响应重组；无网络/模型/GPU。
继续目标缓存状态布局、媒体组合及真实业务验收；默认f8677aaf
不变，A05尚未交付，总目标保持进行中。

## 结构化输出的文本状态缓存开发接入

2026-11-08：目标模型专属快照进入实际生成路径，保存attention、
GDN/PLE递归状态及有效RoPE。恢复校验精确token前缀和布局；
MTP与target布局不能串用，私有会话仍共用同一客户端隔离租约。
请求语法、sampler和worker回执每轮重新建立；至少保留一个未缓存
输入token重算logits。共享种子和普通解码会话保存继续受成功HTTP
终态发布约束，失败/取消不发布。no-MTP文本配置可实际启用缓存，
无须加载草稿；原MTP布局保持原先字节顺序。

公开合同、能力发现与示例客户端同步开放schema+文本缓存；legacy
函数与JSON的组合也移除公开shape中的过时拒绝。媒体schema组合
仍须真实短验；媒体状态缓存尚未接入，不把文本快照当作MRoPE及
图像身份实现，现有媒体配置仍明确拒绝启用状态缓存。此未实现组合
留在A10多模态组合任务，不作“已解决”或删除。

构建build-30完成实际q4t/host/probe，零警告；同次make未识别新
测试目标，保留失败。显式CMake生成后build-31新目标零警告完成。
cpu-cache-01：4个新CPU状态/真实SSD检查、8个受影响host合同、
旧存储49+共享39断言、2 Python与2 JS通过。input-cache-01的21项
公开shape/生产探针对照通过。public-build-04零警告，关闭CUDA与
XGrammar的7项直接受影响检查通过（cpu-public-03）。
累计77不同A05 C++ CPU用例；本阶段尚无模型/GPU执行，默认
f8677aaf与服务包未改。继续真实工具/schema/cache短验和媒体短验，
通过后可回退交付，并继续A06及总计划。

## 实际SDK桥与文本业务短验准备

2026-11-08：补齐Python→Node→固定SDK桥的精确数值传输，避免
通用桥在SDK前舍入整数或拒绝Decimal。实际子进程/SDK和内存
Fetch检查5项通过（client-bridge-01），覆盖精确数字、真实资料
执行记录、JSON/SSE、HTTP错误与缺失DONE不提交。无网络/模型/GPU。

`tools/serve_schema_v2/acceptance.py`冻结1次模型启动、8条Chat、
900秒、零自动重试：丰富schema JSON/SSE与精确整数、共享种子
及私有会话恢复、实际资料读取工具与JSON最终回答、截断不发布
缓存、随后同PID普通MTP。两个后续请求只由本轮真实结果生成。
既有生命周期/租约/清理实现复用；driver-cpu-01三项通过，含实际
生产planner准备和错误终态/舍入/错误缓存证据负控。
尚未运行GPU；此计划不包含完整性能或全模型正确性矩阵，媒体
独立组随后冻结。当前默认与保留视觉候选不改，总目标继续。


## 文本业务失败与有限长度语法修复

2026-11-08：business-01先导实际1模型/5Chat、102.843秒。前四条
丰富schema JSON/SSE、精确整数、共享1024与私有8192以上target
缓存、真实资料工具读取及增量参数通过。第五条最终JSON失败503
constraint_step_timeout；其原请求与真实工具结果完整保存。模型
退出0、无残留身份、端口18164/18165释放、严格租约连续；此失败
不是ENV_ABORT，也未发布默认。首次漏传inherit-lease在构造器即
拒绝，0启动/0Chat；launch-correction.json保留后使用正确租约传递。

真实词表CPU复现有限长度标题超时：词法mask随字符增加从约0.66
升至2.44秒，语义约1毫秒。转换保留字符计数重复，且移除正则交集
永远无法到达终态的路径；Start/End断言只需边界分类，word/line
仍保留各自字符上下文。长度、pattern、Unicode与JSON转义合同及
2秒worker限额保持。最初只处理无pattern长度的修复可通过，但
pattern组合仍失败，现由统一正则层修好，不留下该同类缺陷。

build-32及cpu-title-01—06保留全过程：01漏messages的夹具先行
拒绝、02实际超时、20秒diagnostic、03错误调用无checker父层验证的
断言、04局部通过、05组合失败、06最终18项全部通过、构建零警告。
43个长度/Unicode/转义边界、非连续长度集合、无效前缀、实际248077
词表的纯长度和pattern组合及受影响原数值/格式用例覆盖；累计81
不同A05 C++。此前无约束字符串实际词表通过且无被裁剪状态，复用。

repair.py仅重放原失败final请求（原工具结果、题目、schema均不改），
再执行原未运行的truncated/recovered/greedy；原四条业务证据复用。
其中cache/解析/sampler/模型计算来源不变，正则语言等价性由受影响
CPU覆盖；媒体工具组还会用最终ELF覆盖实际调用。修复组冻结1启动/
4Chat/700秒，累计2启动/9Chat/900秒；多出的第九条只来自这次明确
失败，不扩样或自动重试。最终资料标题须精确对应实际首行（可去
Markdown标题符），不能仅含模型名称便通过。媒体独立短验仍待做，
A05与总目标均未完成，默认及视觉候选未改。


## 完整标题补验暴露二次展开，最终字符上限通过CPU

2026-11-08：business-02实际1启动/1Chat、60.559秒，原final请求
仍触发constraint_step_timeout；退出0、无残留、端口与租约释放。
先前较短CPU标题不充分，未将局部通过外推交付。cpu-title-07改用
完整资料首行后复现；20秒分段诊断仍为词法递归增长。根因是JSON
编码后的(普通字符|转义)重复又被依赖库normalizer展开，首轮字符
链合并只推迟了超时。

custom_grammar现在在normalizer前保留有界终端字符链，使用已固定
XGrammar的公开Regex宏编译等价JSON编码FSM；Unicode/转义一个
标量一次计数，含<安全转义。schema import不再把Regex操作符当规则
重命名。不修改外部源码、不新增依赖或放宽超时。cpu-title-08的
非BMP语法差异(Regex须使用\u{...})及09的宏重命名失败均保留；
10完整标题通过，11最终21项受影响检查通过、构建零警告。除完整
标题外，真实248077词表覆盖256个标量含中文/emoji/引号/反斜杠/
控制字符；原43个长度边界、格式数据及schema/custom导入也通过。
累计82不同A05 C++；此前Rust语言检查实现未再改，复用cpu-title-06。

repair第二次来源表漏列驱动CPU测试文件的准备拒绝0/0也保留在
repair-prepare-01。第三组冻结原final及三项从未执行的请求，1启动/
4Chat/700秒；累计上限3启动/10Chat/900秒（此前已花163.402秒，
2启动/6Chat）。两条超时都保留，不增加成功场景样本或自动重试。
默认与视觉候选未改，A05媒体业务及交付继续，全部总目标仍active。


## 文本组合已通过，继续媒体组合短验

2026-11-08：business-03最终aedaac59在原任务上1启动/4Chat通过，
71.449秒、严格租约72.280秒、68次NVML全OK。真实资料首行标题
（含# MODEL.md、模型名和中文）及引用、note和行数正确；截断只
发错误终态且不发布缓存，后续相同身份恢复prefix=0；同PID普通
MTP继续。3个grammar worker全部回收，模型退出0、无剩余身份，
端口/锁释放。631 Git来源与默认4身份独立核对。

包含两次已保留失败，文本总3启动/10Chat、234.851秒，严格租约
236.951秒、223次NVML全OK；没有重跑初始四条已过请求。完整原件
位于.q4t-work/serve-schema-v2-20261108/business-01—03，
business-03/independent-review.json记录累计及来源。默认、原state/
Key/配额均未改；A05媒体和发行仍未完成，不停止总目标。

media.py冻结1启动/4Chat/600秒，复用vision-client-20261107已验
原件及来源hash：真实机舱PNG(root ref/整数界)、合成8帧动作视频
(pattern/ref/SSE)、真实地球JPEG结合实际资料工具调用及JSON最终
回答。后者保留原图与真实工具结果，最终同时核对视觉事实和完整
标题/引用。无硬件解码或视觉并发扩展，不变更保留的视觉优化候选。

media-cpu-01因复用3.38MB含base64输入超过service metadata 2MiB
工具限制，在模型前拒绝；保留后给夹具使用独立4MiB上限，系统
metadata上限保持。media-cpu-02生产CPU preflight四输入通过，
展开prompt 692/443/727/812 tokens。此探针只验证媒体header/几何/
token与历史，不解码像素或执行模型。构建probe零警告；媒体实际
业务随后严格租约执行，完成后可回退交付并继续A06等全部计划。

## 单pattern视频生成死路修复

2026-11-08：媒体business-01实际1启动/2Chat：机舱照片正确，视频pattern存在无解
前缀，384 token后返回structured_output_incomplete；失败和70.022秒
记录保留，模型退出0、端口/锁释放。CPU复现单pattern缺少断言上下文
消解，修复后26项受影响CPU通过（累计84不同A05 C++），原schema、
worker限额不改，编译零警告。补验只运行原视频与尚未执行的图片/
工具闭环3Chat；冻结本轮1启动/3Chat/600秒，媒体累计2/5/700秒。
已过图片/文本/缓存证据按未改依赖复用，A05未交付、总目标继续。

正则NFA仅有pattern时，静态可达不能识别消费字符后再遇到`^`的
不可能路径。生成前与全Unicode语言作有界乘积，解析断言上下文后
裁掉不能完成的路径；多约束已消解的图不重复处理。新增CPU先保留
原失败，再检查实际视频pattern的可行前缀和真实248077词表的拒绝/
继续事务；26项语言、格式、Unicode/长度、原标题与worker用例通过。
原件在`cpu-media-pattern-01/02`，不增加GPU来做中间定位。

## schema模型可见性与受影响组合

2026-11-08：媒体business-02实际1启动/1Chat，生成约束已正确，但方向值与视频事实
相反，36.917秒后正常清理，失败保留。模型此前看不到response schema，
先按rightward语义选right后被语法导向right_to_left。现将通用schema/
描述/精确数字安全加入messages系统提示，不改用户任务或视频；媒体
位置不变，preflight/token与缓存prefix包含新增内容，raw prompt仍
保持原字节。28项提示/预算/媒体CPU通过（首次旧legacy路径断言及
错误时未清空提示已修复，失败保留），累计86不同A05 C++；4个实际
CPU媒体preflight重验通过。补验冻结媒体原3Chat，累计3启动/6Chat/
800秒；另文本cache原三条1启动/3Chat/600秒，覆盖受影响的新提示。
原生入口/Guardian因JSON reader来源变化实际重建，单列协议CPU，
不把旧ELF证据直接冒充新二进制。默认未改，全部任务继续。

锚点约束已通过和方向语义失败分别记录，不以合法JSON替代视觉任务
正确性。新增系统说明只解释响应schema，工具仍用原工具协议；未修改
外部参考模板。`<`转义避免schema内容构造模型控制token，所有原始
请求消息/图片索引保持不变，公开能力字段为`schema_prompt`。

原生补查已通过：新Guardian b18a9a9e、入口b4e2ec2c，7项C++ journal
及6项实际原生HTTP/TLS/Guardian CPU通过，编译零警告；首次未构建
TLS-off夹具入口在测试前拒绝，补构建后只重验未运行的4项。

## 实际媒体/缓存补验与可回退交付

2026-11-08：media-business-03在46d7bf70上原3条全部通过，
1启动/3Chat/53.538秒：视频真实方向left_to_right正确；图片与
实际工具读取16行资料，最终JSON保留完整标题/引用/行数/null及
地球、云层和无路牌事实。3/3 worker回收，自有模型退出0，端口与
严格租约释放。没有改原请求、schema、工具结果或测试图像。

prompt-cache-01在启动前端口不可用，0模型/0Chat，失败原件保留；
不能仅凭稍后端口空闲断言其原因。prompt-cache-02用独立端口重放
原冷/共享/私有三请求，1启动/3Chat/67.109秒全部通过；精确大整数、
日期/递归/nullable结果相同，共享1024及私有8846 token实际恢复。
生产preflight与usage均包含新增schema系统说明；worker/模型/端口/
租约清理完成。仅补受模型提示改变影响的已有请求，不扩性能矩阵。

包括四次实际业务失败，累计7模型启动/19Chat/462.437秒；严格租约
468.496秒、443次NVML全OK。此前业务/CPU准备失败保留，单独登记
0模型失败。635个来源按最终提交1022c3fd逐blob核对；模型计算、
媒体预处理及未改依赖证据明确复用。86不同A05 C++、7 journal、
6原生HTTP/TLS/Guardian及客户端/公开合同记录详见
[615份原件](evidence/serve-schema-v2-20261108/README.md)。

已接受默认引擎46d7bf70/元数据fe70b669、协议ab8094f6，v4服务包
51d90f4c/发布b1734181。41个Python控制源一致；Guardian b18a9a9e、
入口b4e2ec2c因公共JSON源改变而重建，以新二进制定向CPU为依据，
未重复GPU重启；CUDA探针ef1af475继续复用。安装0模型/0Chat，原
策略/Key/配额与ledger字节保持STOPPED，未自动拉起服务。旧A04
f8677aaf/09ffec04及6be35d37/24d1b0dd和状态回退回执均保留。

以上是schema生成、工具/媒体与文本缓存组合的实际交付。**媒体
状态缓存仍未实现，A05/A10保持必做，不以本组通过关闭该缺口。**
不声称全模型质量、性能优化或长稳通过。继续A06及全部总计划，
已提交/本机交付不等于合入main；PR #22仍为原self-recovery分支。
