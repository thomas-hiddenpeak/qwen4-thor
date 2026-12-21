# 历史页按本次 include 检查字段可见性

[#1149](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1149) · A01、A07、A08、A12 · L1。
从同一提交取[源码助手](helpers.json)并按[分页手册](../../SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择)传入字段。
旧版 `adfc9570f` 只对消息图片检查选择条件，其他字段由应用对照原请求核对后再入账。
本次不更新设备 rev794 和独立 Chat、Responses 读取包。

## 原生对照

[本机 CPU 驱动](probe.cpp)直接调用 [ParseItemViewOptions 和 PageStoredItems](../../../src/server/conversation_state.cpp)。
从[归档的六类公开条目](../serve-conversation-public-shapes-20261218/README.md)取搜索、截图、代码、推理和消息，
加上[原始图片](../serve-response-media-sources-20261218/README.md)。为验证投影，在内存补入示例网页图片结果、推理密文和文本概率。
文件搜索分数由 0.1 改成整数 1，避免旧探针把 Decimal 直接交给 JSON 序列化器。
本次检验已有结果的展示，不触发搜索、生成、文件取回或工具执行。

[链接记录](native-link.json)的引擎、源清单和库与[上一组](../serve-history-media-pages-20261221/native-link.json)一致。
对每种视图执行全部 256 种字段组合，[512 次输出](native.json.gz)均与[按位独立预期](cases.py)一致。
默认移除截图地址与网页来源，文本概率使用空数组，其余已存在字段设为空值。
普通和 beta 的输入列表共用同一原生投影。客户端另覆盖旧归档省略文本概率、合法无值、压缩条目和任意工具字符串。

## 客户端回归

每个入口取全选、全不选、单选和仅去掉一项这 18 个原生页面。连同游标提交、显式重读、
字段错配和类型反例共 62 个步骤。普通与 beta 输入列表、会话列表各走六版 SDK 的 18 种执行组合，
包含 Python 同步与异步、Node、普通密钥和适用的模拟工作负载身份。
两版各 3,348 个单次内存 GET，均在单独目录加载单文件。请求路径、查询、游标、重试、跳转和多代理头按步骤核对。

- 修复前 1,674 次误收，修复后全部整页拒绝。另 1,674 次合法请求保持结果不变。异常数据在内存构造。
- 复用[上一轮驱动](../serve-history-media-pages-20261221/verify.py)重跑 4,374 次媒体和 810 次早期分页观察，轨迹和结果一致。
- Python 79 项、Node 73 项单元测试通过。只核对指定位置和容器，不能证明每个嵌套值的语义、跨页一致性或真实业务执行归属。

从本提交根目录执行 `python3 -IB docs/evidence/serve-history-selectors-20261221/verify.py`，离线核对[原始对照](observed.json.gz)。
[验证器](verify.py)加 `--sdk 文件` 可重跑候选，使用上一轮相同的六版路径映射。
`--before 目录` 可补充两份基线文件。未运行真实 HTTP、GPU、完整发行或长稳。
