# 原生国际化标签与有穷枚举检查

[#1509](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1509) 源码 L2，客户端 L1。
仅更新源码与单轮独立客户端。设备登记、随包 SDK 与意图仍为 rev796 STOPPED。

## 适用范围

[原生校验](../../../src/server/schema_idna.cpp)处理结构化字符串格式 `hostname` 和
`email` 的 ASCII 国际化标签。解码 Punycode 后要求编码往返一致，检查 IDNA2008
派生属性、上下文、每标签双向规则及原文 NFC。码点分类来自
[Unicode 15.1 表和生成命令](../../../third_party/licenses/unicode/README.md#internationalized-domain-labels)。
保留原有 DNS 长度和 ASCII 语法限制。校验过程不解析域名、不加载 libidn2。

[首次实机](first.json)保留了失败。严格响应要求返回唯一枚举值
`xn--pkf.example`，其首标签解码为 U+19DA。旧系统库接受该码点，按
[属性变更](https://www.rfc-editor.org/rfc/rfc6452.html)应拒绝。新校验正确屏蔽输出，
但生成走到上限并返回 HTTP 502。隔离编译器现在会把已证明的空集合向上传播。
只有内容为唯一普通回答路径且根节点被证明为空时才在编译期拒绝。不会据此
拒绝其他合法枚举值、可空分支、可省略字段、允许空数组的请求或备选工具。
无法证明的语言、递归以及实际生成失败仍走原路径。未增加一般的正则可满足性求解。

## 主机复核

[主机回执](checks.json)记录了初次差异和最终结果。以下命令只核对提交的回执与数据。

```sh
python3 -IB docs/evidence/native-idna-20261224/verify.py
```

在 Thor 上以 Release 选项和 `Q4T_ENABLE_XGRAMMAR=ON` 构建
`q4t_strict_direct_links`。用同一组主机静态库、`tests/test_main.cpp` 和
`tests/server_schema_{grammar,prefix,string,string_grammar,token_guard}_test.cpp`
组成 CPU 测试程序。按 `--list` 取 `^(schema_(grammar|prefix|worker|guard|string)_|refusal_worker)`
生成 `--required-list`。51 项通过，包含 60 个域名和 65 个邮箱固定格式向量、
工作进程的有效候选、无解编译与备选路径。两版程序均未发现旧库名和入口符号。
相关的 Python Chat 与 Responses 四项测试通过，含实际发起工具前和读取资源时的检查。

开发对照使用系统 libidn2 2.3.7、Python idna 3.6 和 unicodedata2 15.1.0。
三者均不参与生产构建。把父提交 `4813570c6` 的旧入口放在独立命名空间，与新入口
逐条比较。独立判定以 `idna.alabel(idna.ulabel(name)) == name.lower().encode("ascii")`
为准，拒绝无效序列，使用 15.1.0 的归一化与双向属性。
1,114,112 个码点的禁用、合法、上下文三类与独立属性数据一致。

| 对照范围 | 标签数 | 与旧库差异 | 与同版本独立结果差异 |
|---|---:|---:|---:|
| 全部非 ASCII 单标量 | 1,111,936 | 623 | 0 |
| 上下文和混合脚本 | 142,323 | 0 | 0 |
| 随机 ASCII 编码后缀 | 100,000 | 14 | 0 |

旧库差异中 634 项含扩展 I 汉字，3 项含 U+19DA。首轮解码检查使用 Python 3.12
的 Unicode 15.0 属性，且未核对重新编码，出现 622 个单标量和 247 个编码差异。
切换到 15.1 并加上往返检查后，区分大小写的对照还会误报 2,366 项，
已按输入合同先对 ASCII 标签折小写。[RFC 5891 第 4.2 节](https://www.rfc-editor.org/rfc/rfc5891.html#section-4.2)
描述了 A-label 的规范检查。上述 637 项和额外 235 个非规范标签分别经过
Chat、Responses 的 Python 和 Node 域名及邮箱读端。两份 Python 源码补齐扩展 I
的字母属性和从左向右方向后，八个组合均无差异。Node 本机 Unicode 17.0。
本轮没有验证所有客户端运行时版本。旧客户端包的字符范围不变。

差分样本按 Python 3.12 `random.Random(5892)` 生成。每个非 ASCII 标量单独编码，
每个上下文码点各取前后一个字符，再连续生成 75,000 组长度 2 至 14 的脚本混合串，
跳过纯 ASCII。上下文字符池按顺序为下列字符串，末尾追加 U+10D30。随后生成
100,000 组长度 1 至 59 的小写字母、数字和连字符后缀。抽样均用
`choices`，编码结果加 `xn--`，最长 63 字节。各组记录行格式为有效位、空格、标签和 LF。
首次单进程 ASan 和 UBSan 在 100 秒超时。相同语料按每片至多 115,000 行拆分，
12 片全部通过。对照中的外部库只用于研发。

```text
-09lLALzéÉςßʹאظابا١۲ब्ا्ْΩαάहä가字アあ가··・\u200c\u200d\u05f3\u05f4\u200b\u0300\u0650\u20dd\u0f0b\u3007
```

## 实机回执

在两个独立的项目互斥租约中各启动一代本机监护服务，持有同一项目锁直至各自清理。
采用[已验容量](../native-capacity-20261224/business.json)和全新私有状态。
第一次见上方失败记录。[修正后租约](lease.json)和[业务结果](business.json)
使用同一模型与前三条输入，第四条在拒绝后发出。非流式 Chat 设温度 0，
`reasoning_effort=none`、`max_tokens=96`。前三条为必填字符串字段
`value` 的严格对象，格式分别为域名、邮箱、域名，枚举各含一个值。

* `xn--8g0n.example` 和 `a@xn--bcher-kva.example` 均按要求返回。
* `xn--pkf.example` 仅进入语法编译，返回 HTTP 400 与 `constraint_compile_failed`。
* 同代普通 Chat 的 19 + 23 返回 42。两轮进程退出、端口关闭、启动预留和记账余额均已核对。

实际状态和登记复核与运行前一致。该结果不证明其他静态与动态依赖已消除，
也不代替多客户、登记升级、压力或长期稳定性验收。

## 单轮客户端交付

首轮交接检查发现两份 Python 读取器已更新，旧包与源码不符。
从 `9150fac6bba6b40d60ad75635383350cce90b13c` 提取八个文件，两次归档字节相同。
[回读清单](readback.json)记录新旧摘要、七份代码与类型文件及许可。
逐件复核新包和旧包，相互替换均被拒绝。新包解压至空目录后复核文件与执行位，
对其中的 Python 和 Node 两组 Chat、Responses 读端重放上文 872 条标签的域名和邮箱检查。
其余六份文件相同。任务表沿用旧有 SDK 组合证据，本轮未重复六版本全量验证。

从记录新包的提交运行[独立包构建和核对](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)。
回退到设备所配单轮包时，从原交接提交取完整八文件包到另一个目录，保留原任务输入和检查点。

```sh
python3 -IB tools/ci/client_handoff.py --build --source-commit 4813570c651246aef030bd826ed5106af45ef159
```

原包摘要以 `0d81da1c825a` 开头，不能用于要求新版汉字范围的任务。
续答和项目标题包仍使用各自固定的源码和完整清单。此次不更新它们或设备。
