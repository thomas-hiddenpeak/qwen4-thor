# 逐事件核对 Responses 恢复流

[#968](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/968) · L1 · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端) · [生成独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

[八文件包](readback.json) `23f93f8babc84a01eb4c8d4c33468842decc14a839c99f78069dda9c6bbbba0b`
对普通与 beta 的按键查回、按 ID 断点续读做事件检查。
回退 [`5a8b05d4b93153ac5f4704a3f169e0a3c8dacf3100f076372d74344dda78caae`](../serve-response-wire-20261220/README.md)
仍会检查响应头与普通 JSON，但遇到可疑流须另核原始事件与工具参数。设备 rev794 不变。

## 实现与边界

Python 在当前 SDK Stream 的 `_decoder` 之前检查字节。Node 通过当前请求的
`responsePromise` 逐条交给 SDK。依赖这两个内部接口，SDK 升级后需复核。
保留 SDK 资源、流中错误和断线处理。输入只有已解码事件时仍按对象合同处理，无法验证原始字节。
按[应用请求体预算](../../../include/q4t/server/request_limits.h)将单条换行规范化后的事件限制在
96 MiB，另核对 JSON 深度、成员、数字原文与类型。按需拉取，不克隆或预读整条流。
解码、SDK 对象和输出核对仍占用客户端内存，此值不表示进程内存上限。

## 复现与修正

普通和 beta 的创建查回及两种续读位置，沿用[归档原文](../serve-sdk-beta-recovery-20261219/cases.py)。
在首个事件插入冲突序号，旧版六个 SDK 十个入口的 40 组均读到完成。
首次直接用原成功探针验证修正时，它仍断言必须完成，现用[逐项预期](cases.py)比对两包。
[Python](read.py) 与 [Node](read.mjs) 在内存中核对实际发送、原键、查询参数、游标与关闭。
[1,160 组记录](observed.json.gz)含以下对照。

| 场景 | 结果 |
|---|---|
| 360 组有效事件 | 原文、逐字节多字节文本、三种换行、无事件名、多行数据、心跳、重试控制行和普通结束标记均成功 |
| 760 组协议异常 | 拒绝 508 组旧误收，72 组低层解码错误统一为协议异常，180 组继续拒绝。720 组在源结束前关闭，40 组到达末尾才确认帧不完整 |
| 40 组传输中断 | 保留对应版本的原异常和最后确认的进度，无重发 |

[首轮审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/970#pullrequestreview-6427599471)
复现 Node SDK 再次去掉行首 BOM，导致隐藏的数据行覆写序号。只允许整条流开头的一个 BOM，
仅转交已核验的事件名和数据。新增 440 组还检查首次迭代前的释放、尾部控制行以及错误事件携带
`[DONE]`。正常结束标记的关闭顺序按 SDK 和同步、异步模式核对，均与旧包一致。
CPython 自身的超长整数字符串转换限制仍适用。含数千位整数的自定义字段可能由 SDK 报 ValueError。

首次预期将已读输出片段当成可发布的游标。核对原实现后改为按已验证进度判断。
首事件无效时保持传入的 0 或 1。后续输出需与终态核对，异常时最多发布到 1，
同一块内先收到的合法进度得到保留。核验成功才发布终态 9。
复核 [1,670 组响应检查](../serve-response-wire-20261220/README.md)与
[420 组既有 SDK 观测](../serve-sdk-beta-recovery-20261219/README.md)，逐项一致。

[项目资料查询示例测试](../../../tools/examples/test_response_project_receipt.py)增加两个恢复点。
首事件冲突不保存回答 ID，使用原键查回。中途冲突时按已确认 ID 读取。均只查一次项目记录。
示例须用同版源码，未收入独立包。本轮未运行真实 HTTP、GPU 或设备发行。

## 复核

运行 `python3 -IB docs/evidence/serve-sse-wire-20261220/verify.py` 对账归档。
实跑六版 SDK 加 `--sdk 版本配置.json --directory 包目录`。按[版本说明](../serve-discovery-interruptions-20261220/README.md#对照和复核)
提供配置，包目录下的 `old`、`new` 分别是回退和候选解压根目录。
在本提交运行，或用 `--source` 指向此版仓库根目录。[分级回执](change-validation.json)登记输入与归档。
