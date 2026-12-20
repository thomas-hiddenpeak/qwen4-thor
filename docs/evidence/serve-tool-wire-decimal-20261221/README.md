# 恢复读取时核对工具和结构化输出约束的数值

[#1079](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1079) · A07、A08、A12、Q01 · L1 · [使用与回退](../../SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)

[当前八文件包](readback.json) `cb5610aa55536ef415216c5c21c26645e1c56ed46b1e50855403f3803efb4a6d`
与[回退八文件包](../serve-tool-result-builder-20261221/README.md) `1dde966fa98619fd3b71271a33e804b9993d9d3a46d688f777c97c4ac1bcfad9`
仅两个读取器不同。设备 rev794、原存储和检查点保持原样。退回时由应用在 SDK 解码前核对原始声明、
发现参数和约束，保存原键、原请求和已确认的游标。未确认前不要重做工具或写入。

## 为什么要看原文

在版本查询回包中，将结果的下限从 `794.0` 改为 `794.00000000000000001`，
原读取器仍会交出工具调用。SDK 解码后两个值相同。反过来，原 Python 读取器对声明摘要
逐字比较，可能把 `794` 和 `794.0` 判为不同。

原生 [CanonicalSchemaValue](../../../src/server/schema_graph.cpp) 按数学值比较 JSON 数字。
新读取器检查原文中的十进制值能否由 SDK 读回并重新表示。对比回显时接受等值写法，
保留原请求和游标摘要。Python 纯整数不经浮点数转换。Node 无法读回 `9007199254740993`，
即使本地选项已被舍入也停止交付。预先解码的对象和未暴露原始报文的适配器仍受自身精度限制。
原始调用参数和工具返回的 JSON 字符串仍由各自解析器处理，不改变得分和概率字段。

## 样本、结果与复核

[样本](cases.py)沿用 [JSON](../serve-response-wire-20261220/README.md)、
[SSE](../serve-sse-wire-20261220/README.md)、[版本查询的组合回包](../serve-tool-result-builder-20261221/README.md)
和[会话追加页](../serve-conversation-public-shapes-20261218/README.md)。在原形态上投影函数参数、
结果、命名空间、结构化答案、发现参数和新增声明。使用受控数值变化，保留原件。
普通与 beta 均覆盖 GET、按键查回、取消回包、按键恢复流和按位置续读。会话追加仅走原路径。
使用 [Python](read.py) 同步和异步内存传输、[Node](read.mjs) 替换 Fetch，未启动模型或联网。
这些是定向合同用例，计数不能用于估计线上错误率。

| 检查 | 结果 |
|---|---|
| [六版 SDK 对照](observed.json.gz) | 45 种路径与字段组合，各 13 种数值，10 种读取方式。新旧包各 5,850 次。旧包误放行 1,104 次，含 192 次终态误确认，另误拒 1,038 次 |
| 交付候选 | 3,060 次正确接受，2,790 次在读取时停止。每次仅发一次原请求，按键查询带原键与只查标志，失败保留已验证位置 |
| Node 兼容 | 首轮 405 个样本中 `-0.0` 使 3 份追加回执误拒。修正后保留正负零等价，拒绝布尔替数值。另模拟 reviver 无 `context.source` 的 1,170 次结果与新环境相同 |
| [检索回归](search.json.gz) | [复用原合同](../serve-search-declarations-20261220/README.md)。594 次成功和 1,282 次拒绝均与原记录相符 |
| [评审反例](review.json.gz) | 首审包与修订包另对照 1,290 次。原候选误放行 546 次，含 134 次错误确认终态，另误拒 2 次。修订后 420 次接受、870 次读取时停止 |
| [托管检索声明](hosted.json.gz) | 第二版与修订包对照 120 次。第二版 Python 在两类发现记录中误确认 32 次。修订后 40 次等值接受，80 次差异均停止 |

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1080#pullrequestreview-6431740849)
发现标量搜索参数、MCP 工具清单和布尔类型的遗漏。[扩展样本](review.py)还覆盖调用次数、
并行、异步和延迟加载标志。根据[服务端的工具搜索投影](../../../src/server/responses_tool_search.cpp)
核对原声明及其位置。中间版本对 [Python 2.8.1](early-2.8.1.json.gz) 错拒了 8 次等值回显。
该版本 SDK 会将执行方式只放入额外字段。修正后核对原值，执行方式变化仍拒绝。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1080#pullrequestreview-6431768244)
又发现按工具种类分派会遗漏历史中的托管检索。两端改为扫描声明数组中的所有数值，再单独核对类型。
[托管样本](hosted.py)最初未指定网页图片搜索类型，已改用符合形态的历史条目，确认每次都发出一次查回。

在仓库根目录运行 `python3 -IB docs/evidence/serve-tool-wire-decimal-20261221/verify.py`
可[离线校验](verify.py)，含[检索回归](search.py)。重新采集时在隔离的工作目录中将两个归档解压到
`old/` 和 `new/`，保留 `new.tar.gz`。评审复现还需从 `6ec1a9a38` 生成首审包
`first.tar.gz` 并解压到 `first/`，从 `82c2a9819` 生成 `second.tar.gz` 并解压到 `second/`。
依次给 `review.py`、`hosted.py`、`search.py` 和 `verify.py` 传入 SDK 位置表
和工作目录两个参数。表的键为脚本中的版本标签，值为对应 Python 解释器或 Node 包目录。
仅在独立工作副本重采，避免改写保留的[验收回执](change-validation.json)。
