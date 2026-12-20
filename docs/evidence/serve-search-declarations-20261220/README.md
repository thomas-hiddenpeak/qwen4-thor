# Responses 检索声明与历史限制

2026-12-20 · [#1025](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1025) · A01、A07、A11、A12、Q01 · L1

## 交付与回退

在本提交按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取包。两份 Responses 读取器变化，
[清单](readback.json)其余六项沿用[前版](../serve-deferred-mcp-20261220/README.md)。
可配合 rev794。主备包、模型和服务端均未变化。在途任务保留签发检查点的版本。
回退到 `180773aa8869` 时，应用另查检索声明和追加定义的生效顺序。

向读取器传入当时实际提交的 `tools` 和原输入。原生 Responses 在[生成快照](../../../src/server/responses_execution.cpp)
前固定[初始定义](../../../src/server/responses_input.cpp)。
原生[文件](../../../src/server/responses_file_search.cpp)和[网页](../../../src/server/responses_web_search.cpp)检索
按声明位置绑定。两种读取器检查公开选项和数组位置，忽略对象键顺序。只有 ID 的精简通知可以缺少声明。
若初始定义与当前可见历史不同，仍用初始定义核对回包。检查实际检索结果时按
[历史合并](../../../src/server/responses_tool_catalog_history.cpp)和[执行绑定](../../../src/server/responses_tool_search_execution.cpp)
应用更新，同类型更新只替换第一项。不同版本的网页工具类型单独保存。

文件命中按[属性条件](../../../src/server/vector_search_plan.cpp)、
[候选生成](../../../src/server/vector_search_execution.cpp)与[排序](../../../src/server/vector_search_rank.cpp)
逐页核对。整页的条数、阈值和可见属性须同时满足某一个生效声明。缺键时 `ne` 和 `nin` 都不匹配。
显式空库列表只能解释空页。未选命中明细时无法从正文复原属性，仍按既有引用规则核对。

此检查不能推断隐藏的历史、访问过的真实站点或索引内容。多个有效工具都能解释同一结果时，
公开结果没有给出唯一的声明序号。只拿到解码对象的调用者也无法判断 SDK 之前丢弃或转换的字段。
Python 自带的查询、续流、按键恢复和后台取消入口在 SDK 转换类型之前额外核对可见检索声明。
保留原请求、响应 ID 和最后确认的游标，冲突时先对账，停止转交结果。

## 验证

[重建与核验程序](verify.py)复用[文件记录](../serve-file-search-receipts-20261216/cases.py)、
[网页与图片记录](../serve-hosted-output-readers-20261216/cases.py)及既有内存传输。
在 Thor 主机用两份实物归档对照。Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0
均走实际 SDK。未访问真实供应商、模型或网络。原始响应与针对单一字段的合成变体分别保留。

| [前后版本逐项对照](observations.json.gz) | 合法保留 | 修复误收 | 旧反例仍拒绝 |
|---|---:|---:|---:|
| 每版 SDK 各 206 组。创建、读取、结果可见性、SSE、断点与丢失终态后按 ID 查回 | 294 | 474 | 468 |
| 每种读取方式各 64 组。四版 Python 同步及异步、两版 Node，普通与 beta 查询和续流 | 300 | 340 | 0 |
| 共 1,876 组 | 594 | 814 | 468 |

仅换向量库、调换槽位、删除声明、修改排序、域名、地点、联网与图片设置时，原结果不变。
原生投影必须保持原选择。Python SDK 把整数阈值投影成浮点数时保留等值，原始数字字符串仍须拦截。
补查失败不提交终态，首帧冲突不前移，末帧或查回冲突保留位置 1。
首批 1,606 组后另查 `additional_tools`。实物文件查询的两条命中在上限被收紧为一条后仍被前版接受。
补入 54 组，覆盖收紧、恢复和同类声明并存。以下为首轮评审后的更正。

首次变更选测在 `6de9ed5ce` 拦截了项目查询示例的调用错误。示例也使用读取器的传输预检和流入口，
不传检索请求。保留这种用法，原请求可用时仍核对检索声明。重新取包后当时的 1,660 组观测逐字节一致。

## 评审反例

[#1026 首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1026#pullrequestreview-6429684831)
发现 `paired/typed-filter` 的条件要求 `rank = 3`，实际两条命中的属性都是空对象。已保留原样本和
[首轮包复现](review.json.gz)，更正为应拒绝。原 1,660 组有 6 组判定变化，均来自该样本。另补
匹配属性、八种比较、复合筛选、收紧历史条件、同页跨声明、空库和精度对照。

用首轮包在普通和 beta 入口重放数值反例。相同的 `1e23` 在 Python 误拒 48 次，Node 把
`9007199254740993` 读成 `9007199254740992` 后误收 12 次。现版核对可见检索声明和属性在
解码前后的数字值。原文可用时避免把不同的数字当成同一个条件。首轮包复现与表中对照重叠，未另计。

执行 `python3 -IB docs/evidence/serve-search-declarations-20261220/verify.py` 比对记录与当前源码。
重放时在忽略目录中准备 `old.tar.gz`、`new.tar.gz` 和同名去后缀解包目录，另备键为六个 SDK 标签的
JSON 文件。Python 值取解释器路径，Node 值取 SDK 模块目录。在同一命令后追加工作目录及该文件路径，
程序先核实归档和解包文件，结果只写入工作目录。来源与结果见[变更回执](change-validation.json)。
