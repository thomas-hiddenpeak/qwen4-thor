# Chat 离线还原按同一份页面计量

[#1364](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1364) 涉及 A01、A08、A12。
应用将分页结果保存在延迟读取的列表或带取值器的对象中时，下一次访问可能读到更新的值。
两种客户端现在按页取得普通数据，在同一份数据上核对大小、顺序、媒体格式和工具回填。
页与页之间仍须由应用保证来源和稳定性。[使用说明](../../SDK_METHOD_COMPATIBILITY.md#离线还原已保存的-chat-消息页)

## 交付和回退

[八文件包](readback.json) `b4399e9c1b1198fc14d44b905d3779acd98b138eb97a61615faed516af223ed1` 只更新 Python 和 Node 的 Chat 读取器。
按[生成与复核](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取用。
回退使用提交 `022256a8cdc1632d63496abbcea2f25cfd531323` 及
[上一包](../serve-chat-audio-transcript-20261223/README.md) `3f1b92ffda0380f9de8c9038c98b79aeac8dfcab1533841e30fa9c38d2610482`。
应用应先把原页保存为普通 JSON 数据并固定版本，保留精确数值。在线读取、设备程序、十文件工具续答包和模型均未改变。

## 验证

* [两页六条实录](../serve-chat-mixed-history-20261212/http.json.gz)包含拒答、工具调用和发行记录结果。
  [Python](probe.py) 的第二页按迭代次数切换列表，[Node](probe.mjs) 按取值次数切换 `data`。
  向用户消息加入的 WAV、第二次读取的发行号 763 和被改动的音频、计数及工具 ID 均为实验构造。
  早期驱动把分段拒答误认作独立的顶层字段，现与记录中的原始分段逐项核对。
* 两端各 15 项。[旧版](before.json) 中 12 项动态页在首次计量后发生变化。
  4 项替换结果或音频，2 项拒绝了正确页，6 项接受最初无效的页。
  [新版](after.json) 各只取一次，12 项均与初次取值一致。另 18 项包含实录、静态变体和整轮 32 MiB、再多 1 字节的边界，结果保持不变。
  两版分别核过源码与隔离解包。初验 Python 和 Node 各 162 项通过。
* [独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1365#pullrequestreview-6464159984)发现 Python 首次迭代的异常转换遗漏。
  延迟页抛出 JSON 解码、溢出或递归异常时，初版会直接向上传递。修复后一次读取即返回 `ProtocolError` 并保留原始原因，已有协议异常保持原对象。新增单测和相邻两项通过，重新核对 30 项回放和隔离包，记录与修复前相同。
* 复用[原生检查记录](../serve-chat-audio-contract-20261217/README.md)的 8 与 9 段、25 MiB 和多一字节判定。
  每 4 字节标准 Base64 最多还原 3 字节。32 MiB 的完整 JSON 即使全用来存录音也最多覆盖 24 MiB 源数据，实际还要计入字段和投影。因此保持现有两项限额。未请求服务、启动模型或执行语音识别。
* 在同一提交根目录运行 `python3 -IB docs/evidence/serve-chat-page-snapshot-20261223/verify.py` 复核回执。
  [核验程序](verify.py)的 `collect(root)` 可在独占租约下重放本提交或对应的已核验解包目录。
  [输入与产物摘要](change-validation.json)固定了原始页、原生结论、波形生成器和两种读取器。
