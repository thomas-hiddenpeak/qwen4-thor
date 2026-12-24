# 正则表达式迁移与工作器错误分类

[#1531](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1531) 是
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491) 的 L2 源码交付。
在 Thor 启用结构化输出，复用原有固定的 XGrammar 源码和其余构建缓存。
自定义工具、Lark 词法规则、Schema 正则求交、精确小数倍数与独立匹配使用
[项目 C++](../../../src/server/regex_syntax/grammar.cpp)。
XGrammar 本身和其他[生产依赖](../../ARCHITECTURE.md#生产依赖边界)仍待替换。
未执行性能、长稳或主备包资格验收。未切换登记。前后实际核对 rev796
均为 STOPPED、自动启动关闭，状态、发布信息、默认程序和意图摘要未变化。

## 来源和对照

* 参考为 [872a6f0ec](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/872a6f0ec7d57fd1ca99398c49981d8bb3160161/src/server/regex_syntax)
  对应的旧静态库，与现有语法工作器相同。旧库只用于开发对照。
  从 [独立转换器](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/e8f5cd366ecaa038e2e0ef7f569d4b7ac409c4c9#rebuild-regex-unicode-data)
  按其说明重建 Unicode 16.0 数据，核对生成文件摘要及
  [数据许可](../../../third_party/licenses/unicode/regex/LICENSE-UNICODE)。
  属性查询覆盖别名和属性值。遍历全部 Unicode 标量核对简单大小写映射。
  [对照表](comparison.json)中 unicode_queries 六列依次为查询总数、
  支持的键数、参考映射数、生成映射数、映射差异数、属性差异数。
  初次转换发现 Assigned 在代理区间尾部的下一起点差异，已改为 U+E000。
* 通过隔离的开发适配器比较旧库接口与 C++ 输出。custom 对比 EBNF 字节，
  schema 对比交集 EBNF 字节，match 对比真假与剩余预算，均核对错误类型。
  后缀 0、1、2 分别表示成功、语法无效和超出资源限制。
  核心对照包含 Unicode 属性的正向、取反与忽略大小写三种表达式、
  ASCII 转义、无效 UTF-8、嵌套限制、计数、词边界、数值倍数、交集与工作额度。
  固定种子 10153，另取 5,000 个深度最多四层的组合表达式。
  扩展语料含 100,000 个随机字符串和 2,116 个边界输入。初次有两个扩展
  模式下的组前空白差异，修复后合计 141,094 次相同。这里统计调用次数，
  允许重复样本。生成语料与旧库保留在开发现场。提交的摘要用于核对当次
  结果，仓内明确回归见[语言测试](../../../tests/server_schema_language_test.cpp)。
  有限对照不证明所有表达式等价。

## 构建与验证

使用 [README 的构建参数](../../../README.md) 及 `q4t_strict_direct_links`。
禁用旧版管理器，给 `python`、`python3`、`rustc` 设置遇调用即失败的 PATH
入口。检查 Ninja 的 `q4t` 命令、`ar t libq4t_regex.a` 和引擎符号。
本机 CMake 是安装在 Python 包路径下的 ELF。工具扫描把已核对的绝对
路径还原为 `cmake`。另编译关闭结构化后端时的适配文件。
[检查记录](checks.json)列出完整宿主测试名。使用对应版本的 XGrammar、
测试入口和 11 个受影响的测试源文件，按列出的测试名逐一执行，
涵盖工作器、Schema、工具、结构化解码和接纳。清单校验覆盖源码摘要，
语义结果另由上述行为测试提供。

[原失败](first.json)与[修复后结果](business.json)使用独立租约和临时状态。
从就绪到停止各一代模型，运行时 PATH 无可用命令。准备 2 个 12,288
上下文槽，预填充 1,536，最多 6 个在途请求，启用结构化输出。
在[严格 GPU 租约](lease.json)中先通过 JSON 的正则调用与 SSE 的
Lark 调用分别检查 `READ docs/MODEL.md 1 16`。只检查工具调用输出，
未执行读取。再要求两汉字和 0.25 倍数的结构化答案。
原先 `\p{@word}` 拒绝为 502。修复后同一请求为 400。
客户端表达式在隔离进程内独立解析，覆盖枚举、可选分支和搜索包装前的语法。
同代再确认前瞻工具表达式 400、超限 `^x{9000}$` 返回 503、普通 Chat
返回 42，全部角色退出、端口关闭，预留与配额清零。业务回执不含私有路径、
请求标识或凭据。

在仓库根目录执行 `python3 -IB docs/evidence/native-regex-20261224/verify.py`
核对回执。回退源码可检出上述参考提交并按该版本说明构建。
生产回退继续使用原有登记包与配套管理器。

## 独立评审复核

[原始评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1532#pullrequestreview-6494818822)
指出独立主机构建路径错误、扩展模式计数后缀和跨代理区间做差三项。
补齐本机开发头文件路径后，`tests/host` 的 ON 构建重现源码定位错误。
改为按模块目录解析，重新配置并单独构建 `q4t_regex`，结果为相同五个 C++ 对象。
`(?x:a{2} ?)` 恢复为只接受两个 a。保留普通 `+ ?` 的原有含义。
同时修复既有行末注释吞掉 Schema 搜索包装的问题。只在确认是行末注释时
结束注释，保持 UTF-8 和字节预算。生成与完成复核都使用同一包装。

[新增对照](comparison.json)记录在 review 中。组合四组标志、四种原子、
八种量词、五种间隔和五种后缀，逐项核对自定义 EBNF、Schema EBNF 和
六个匹配输入。另对 U+D7FE、U+D7FF、U+E000、U+E001 四个标量，
各取 10 个闭区间和一个由两个中间标量单独列举的集合，两两进行交、
差和对称差，分别取反和不取反。每组比较两种 EBNF、空串、四个单字符。
合计新增 30,682 次对照。保留修复前计数。

其中 30,590 次与旧版一致。其余 92 次来自同一类旧版错误。23 个取反
表达式在代理区间两侧明确排除 U+D7FF 和 U+E000，旧库将两者重新纳入。
修复后两种 EBNF 各有 23 处差异，匹配有 46 处差异。独立枚举集合运算
复核了 726 个表达式的 2,904 次合法标量判断，全部正确。
这项有意收紧记录为正确性修复。旧版回退仍有此限制。
[首次修正的实机结果](intermediate.json)保留。评审后新构建在 45.36 秒内
完成同组检查，并增加含 `(?x)^\p{Han}{2} ?$ #review #中文` 的 Schema，
实际回答仍为两个汉字和 1.25。最终宿主测试 149 项通过。
