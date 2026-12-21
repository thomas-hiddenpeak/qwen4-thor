# 同一次查回核对回答和检索分数

[#1271](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1271) · A07、A08、A11、A12、Q01 · L1。
基线 `fce97672ffcecdf7737621a9d71a78de7b4cb6d8`。只改 Node 读取器，设备、推理和存储格式不变。

## 选择客户端

使用[独立包](readback.json) `b6a50ff6daa2` 和同版源码[分页助手](pages.json)。
按[交接说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)构建及验包。
Node 直接调用 `retrieveStoredResponse`。中途断流时，向 `readResponseTerminal`
传入同一租户、原路由和原选择器的回调，如 `id => client.responses.retrieve(id, params)`。
回调不要加 `async`，避免提前解析。详见[示例](../../../tools/serve_responses/README.md)。

Node SDK 可从消息重建 `output_text`，覆盖服务端提供的字段。读取器现在对同一个 GET 在 SDK
改写前核验原始分数和文本。显式空值或省略可以接受，字符串必须与各条消息的输出文本按顺序拼接的内容完全一致。
已经解析的对象只能复核仍然可见的字段。出现冲突时保留原件和最后确认位置，不派发工具，不重新提交业务。

回退到[前版](../serve-search-history-exact-20261222/README.md) `0cdbc97ad24b` 时保留原签发版本及检查点。
用同一次读取保存的原文复核回答、正文和分数。若缺原文，先暂停交付。

## 核对范围

[用例](cases.py)沿用[已有检索记录及原生声明](../serve-search-history-decimals-20261222/README.md)。
普通与 beta 两条路径均覆盖会话和前序响应。在有项目资料命中的原件上构造缺省、空值、一致、错文、
数字、空串、对象、多段含补充平面字符、遗漏后段、分数越界和两处同时冲突的对照。每一组在进程内记录读取次数、
结果、是否终态及序号。完整 SSE 沿用原始单段消息，增加段落的对照只用 JSON、断流查回及末帧续读。

| 读取范围 | 交付 | 回答冲突 | 分数异常（含双冲突） |
|---|---:|---:|---:|
| 4 版 Python 同步和异步 | 480 | 608 | 256 |
| 2 版 Node 修订后 | 120 | 152 | 64 |

[旧版记录](old.json.gz)包含六版 SDK 的 1,680 组。Node 6.34.0 误交付 40 组，7.47.0 误交付 30 组。
后者使用单独 beta JSON 方法时会保留原文，直接用普通 SDK 方法加查询参数的回调仍会覆盖。
[修订后的 Node](new.json.gz)纠正 30 组单次 GET 和 40 组断流查回。
Python 读取器与分页助手身份未变，复用 1,344 组。26 项相关单测包括完成、未完成、失败和取消的 JSON。
没有额外查回或写入。JSON 单独读取无游标，断流查回保留位置 1，末帧失败停在 13。
没有重新运行真实查询或模型。引用位置舍入问题继续由 [#1272](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1272) 跟踪。

## 复核

在本次提交根目录执行 `python3 -IB docs/evidence/serve-search-raw-answer-20261222/verify.py`。
重新采集时按[工作目录要求](../serve-history-declarations-20261222/README.md#复核入口)准备两包和同版分页助手。
设 `d` 为本目录，分别用 `old` 和 `new` 调用
`python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`，每次选择独立输出。
[采集器](collect.py)在启动 SDK 前核对文件摘要。
