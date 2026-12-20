# 删除后查可见性与搜索后查活动

[#961](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/961) · L1 · [调用方法](../../SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)

按保存的请求和目标，在一次写入的确认丢失后，应用显式读取一次。只核对当前可见资源。
不推断删除成功、搜索成功或操作者，不重发写入。[读写器版本](helpers.json)与设备分开。
取同提交的三个写入助手源码与独立读取器 `c0d51522cae4`。设备 rev794 未变。
回退至 [`62c07d0cb`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/62c07d0cb80c1318590acbdec8b5b25578a90606/tools/serve_responses)
时手工查活动，不要用旧 Node 助手发送向量搜索。

## SDK 观测

[样本](cases.py)复用[响应原件](../serve-responses-creation-receipt-20261217/observation.json.gz)
和[向量库原件](../serve-vector-batch-presentation-20261130/capacity.json)，另构造状态、过期策略和通信故障。
[Python](read.py)同步、异步与 [Node](read.mjs)共六个 SDK 版本、十个入口。
校验第一次请求和后续读取的路径、选择器、正文、重试次数与同一资源 ID。未接入实际业务。

[12 个目标与版本组合](checks.csv)关联[原始矩阵](../serve-sdk-beta-recovery-20261219/sdk.csv)。
[560 组观测](observed.json.gz)含 20 组已完成仍可见、20 组等待或执行中、90 组取得活动时间、
290 组冲突及 140 组错误。等待状态保留 `ResponsePending`，404 不等于成功删除。
按 ID 读取的 SDK 资源校验仍可能接受 202、206 和具有重复键的响应。额外 60 组反例均复现，
由 [#964](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/964) 跟进，不计入此处 560 组。
[向量库 GET](../../../src/server/vector_stores.cpp)不触发活动更新。过期策略与
[原生表示](../../../src/server/vector_stores_internal.cpp)保持一致。状态取服务端值，避免客户端时钟偏差。

## 首次失败和修正

[首次回放](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/961#issuecomment-7877925463)发现，
两个 Node SDK 都把搜索 POST 交给分页入口。原助手的普通请求保护没有生效。历史夹具只数 fetch，
底层重定向因路径断言而报错，不能据此宣称没有第二次发送。原始矩阵保留该观测。
另有 Node 7.47.0 的 beta 删除夹具把请求头放在第二参数，已修正为第三参数并逐项检查。

[分页对照](pagination.mjs)同时记录 fetch 和内存分派。旧版收到 307 或 308 后转发至其他路径，
401、按请求开启重试的 503、重复使用及普通请求后搜索也会发出第二次请求。
两版 Node 的 16 组新旧对照，修复后阻止 12 次额外发送与两次不应放行的列表读取。
另外两组确认搜索页本身没有下一页。新实现保留 SDK 分页对象，普通和分页入口共用一次机会。
SDK 内部接口调整时需重新核对。复跑前批的 860 组取消读取、36 组身份和 510 组发送，
旧夹具下观测未变。Node 搜索的真实转发数以本批分派计数为准。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/965#pullrequestreview-6427473164)
另发现 16 组合法小数或指数表示被 Python 拒绝，两组近整数小数被 Node 误收。按
[原生精确整数](../../../src/server/output_schema.cpp)对照，Python 先按 Decimal 精确读取，
Node 使用解析回调中的数字原文。增加 40 组合法整数与 60 组不可舍入为整数的天数或时间戳。

## 核验

在对应提交运行 `python3 -IB docs/evidence/serve-read-after-loss-20261220/verify.py`。
重跑内存组合可按[版本配置](../serve-discovery-interruptions-20261220/README.md#对照和复核)
提供 `--sdk` 和包含旧版 `tools/serve_responses/write_client.mjs` 的 `--old` 源码根目录。
省略后者仅复核归档的旧版数据。用 `--source` 指定此版读写器根目录。
将 [types.mts](types.mts) 与同版 `write_client.mjs` 和 `write_client.d.mts` 放在同一目录，
用 TypeScript 5.9.3 运行 `tsc --strict --noEmit --target es2022 --module nodenext --moduleResolution nodenext types.mts`。
[证据清单](change-validation.json)记录输入和输出。
