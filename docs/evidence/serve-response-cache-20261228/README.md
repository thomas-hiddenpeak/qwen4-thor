# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1667](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1667) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-缓存字段) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `b59effbd5056c2fc341db327b8c0c28648d72ca8`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/51c538ce7eb7672c77d35fb9900c27f2ad9a3b1c8ecb7ea1f41f8eaaf921fa93/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-response-cache-20261228/verify.py
```

使用[前版](../serve-response-echo-20261228/README.md)时，应用须先按原请求自行核实缓存键、保留策略和公开选项。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit b9b5e5b0924156d7c00516e1dab6521c6bcab5fa --build
python3 -IB tools/ci/client_handoff.py --source-commit b9b5e5b0924156d7c00516e1dab6521c6bcab5fa --check build/clients/cdaab999ef03696d4f94a2127ef5d37aebe2b3bc8809005836f5639f1be8df50/q4t-chat-responses-handoff.tar.gz
```

## 业务边界

普通原请求即使声明缓存键或保留策略，旧客户端仍会将缺失或错配的工具调用交给应用。
首次复现使用已有项目查询的函数实录，Python 直接 JSON 和 SSE 共 8 项错配被放行，4 项正确回显通过。
未观察到真实服务错误命中。读取器核对请求与回包的一致性，不能证明缓存写入、命中或实际保留时长。

本次 L1 按[缓存选项](../../../src/server/prompt_cache_policy.cpp)、[创建入口](../../../src/server/responses_plan.cpp)
与[资源投影](../../../src/server/responses_output.cpp)比较缓存键、保留策略与公开选项。
早期资源可同时缺少保留策略和公开选项。原始请求显式提供的设置必须可核实。
精简通知可省略未提供的快照字段。未展开的提示不能用默认值代替未知的继承设置。
访问策略和模板的核对保持既有边界。未改服务端数据、生产程序、设备登记、写入或重试策略。

## 复核办法

[样本](cases.py)取自已归档的项目函数调用和结构化发行号回答，792 是当时的版本。
改动限于缓存字段、流开关和相应分帧。[驱动](collect.py)使用 SDK 的进程内模拟传输，
覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步及异步入口和 Node 6.34.0、7.47.0。
普通与 beta 各运行直接流、断流后同 ID 查回、JSON GET、断点续读、按原键查回 JSON 和事件流。
按键请求仅携带查回标记，核对路径、原文、选择器、请求次数及断点。没有连接外部服务。

| 8 文件包对照 | 组数 | 新旧结果 |
|---|---:|---|
| 省略、显式空值、匹配的完整选项、空键和保留策略别名 | 960 | 两版均交付相符的工具或回答 |
| 意外新增、缺失、开场或进度及终态冲突 | 2,640 | 旧版放过，新版在交付前拒绝 |

[观测](observations.json.gz)记录返回类别、读取次数和游标。[校验](verify.py)按样本与位置复算期望。
同一调用若先有正确进度，只保留已确认的 ID 与断点。不能把冲突帧的 ID 当作恢复依据。
首次响应缓存键异常时，项目用例核对未生成认领、调用 ID、结果或终稿。按原键恢复后，
Python 确认只读一次，两端复用本地结果不再请求。晚到错误后的回放核对保留原终态证据。
[工具续答包](../serve-response-cache-followup-20261228/README.md)、[项目标题包](../serve-response-cache-title-20261228/README.md)
及本包独立解压后各核对 1,440 项项目恢复组合。[本包结果](project.json.gz)与[原对照](../serve-response-local-target-20261223/after.json.gz)一致。

重采时使用独立租约和新私有目录，在项目根目录运行
`python3 -IB docs/evidence/serve-response-cache-20261228/collect.py WORK SDK_MAP`。
先将核验过的整包分别解压至 WORK 下的 `reader/old`、`reader/new`、`followup/new`、`title/new`。
SDK_MAP 是将 `python-版本` 和 `node-版本` 分别映射至对应解释器与 SDK 包目录的本机 JSON 文件。
对照新结果与已签发的原件时按解压后的内容比较，保留原件。
