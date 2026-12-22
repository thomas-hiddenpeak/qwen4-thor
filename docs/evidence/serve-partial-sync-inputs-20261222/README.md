# 会话逐批保存同步结果

[A07、A08、A12、Q01 · #1335](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1335)。
见[用法及回退](../../SDK_METHOD_COMPATIBILITY.md#逐批保存同步工具结果)。

## 追加和续答的不同约束

[会话存储](../../../src/server/conversation_state.cpp)允许先追加部分条目，
[结果检查](../../../src/server/tool_result_contracts.cpp)核实当批的调用、调用方和输出约束。
[推理准备](../../../src/server/responses_input.cpp)要求续答时补齐同步结果。
旧组装器把后一个要求也用在每一次追加，视频和版本并行调用只先保存视频时触发
`Missing synchronous tool result`。

独立包仅给直接追加提供显式选项。使用原会话和实收结果，保留所有尚未确认的候选。
完整续答的核对仍须涵盖全部同步结果。同版源码的输入页读取器逐笔检查每份独立回执，
最后一次才使用整轮约束。实际写入需要另行授权，助手只组装、核验或读取。

## 交付与回退

[八文件清单](readback.json)中的新包为
`2bba9d471dc3a439ebebe11f4c995174b87a7a5fb10df865dfc4152c926e6e6a`，
回退包为 `0d3163fc5e1709e80749037aacbfa8ae03e9bc2eb6a153b0294b1fc9ef039061`。
[生成与核验](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)后使用。
独立包提供组装和原件核验。按已知响应 ID 联查回执和输入页仍需同版完整源码。
回退须保留新助手或由应用逐笔核实，不能把尚未写入的结果标为已送达。

[Python](probe.py) 与 [Node](probe.mjs) 对两份解包产物分别验证旧默认约束及完整续答。
新包另验显式分批组装和首笔回执。[TypeScript 5.9.3](types.mts)对两版 Node SDK 核对追加、完整输入、参数类型和局部选项。
声明例中的 `../new/` 指向新解包目录。

## L1 复核

[样本](cases.py)从[既有业务原件](../serve-confirmed-tool-inputs-20261222/README.md)保留
原来的两个同步调用、结果、完整输入顺序和结构化回答。[分批采样](../serve-split-tool-inputs-20261222/README.md)
派生先写视频再补版本的场景。含多个同步调用、同步和异步混合、首笔隐式歧义、
后续缺项、掉页、重复、换绑及固定父分支反例。没有发起真实追加，未改服务或登记。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1338#pullrequestreview-6460238358)发现首批记录中 `mixed/async-first` 和 `sync/file` 输入相同。
原 620 项含 20 项重复，未证明异步结果先到。修正声明和调用，增加两组异步目标断言后，
只重采两组混合顺序共 40 项。修正后的输入不同，返回和访问路径与原记录相同。

六版 SDK 的同步、异步及 Node 共十种方式，普通和 beta 合计 620 项。
240 个有效回答、320 个拒绝、60 个中断，1,300 次内存 GET，核对版本 794 及首红末蓝。
既有 4,560 项的结果与读取路径未变。
[逐项记录](observed.json.gz)绑定两包摘要及回放。[变更回执](change-validation.json)保留文件身份。
在仓库根目录执行 `python3 -IB docs/evidence/serve-partial-sync-inputs-20261222/verify.py` 复核。
重新采集时在项目独占租约内向[校验器](verify.py)追加工作目录和[SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
工作目录含两份已核验的 `old.tar.gz`、`new.tar.gz` 和相应的 `old/`、`new/` 解包目录。
