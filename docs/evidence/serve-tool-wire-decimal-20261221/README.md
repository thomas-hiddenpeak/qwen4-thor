# 恢复读取时核对工具和结构化输出约束的数值

[#1079](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1079) · A07、A08、A12、Q01 · L1 · [使用与回退](../../SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)

[当前八文件包](readback.json) `1eccfe45ce01a762c10ae0ff4b7f1e8ca65f81cf32db9531bb1336d3350df92b`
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

在仓库根目录运行 `python3 -IB docs/evidence/serve-tool-wire-decimal-20261221/verify.py`
可[离线校验](verify.py)，含[检索回归](search.py)。重新采集时在隔离的工作目录中将两个归档解压到
`old/` 和 `new/`，保留 `new.tar.gz`。先给 `search.py` 再给 `verify.py` 传入 SDK 位置表
和工作目录两个参数。表的键为脚本中的版本标签，值为对应 Python 解释器或 Node 包目录。
仅在独立工作副本重采，避免改写保留的[验收回执](change-validation.json)。
