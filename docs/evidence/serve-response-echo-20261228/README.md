# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1485](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1485) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-用户标识与风格) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `9781c2fc966e7b343c4e6f636c9ac6ab9e01fc2a`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/cdaab999ef03696d4f94a2127ef5d37aebe2b3bc8809005836f5639f1be8df50/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-response-echo-20261228/verify.py
```

使用[前版](../native-idna-20261224/README.md)时，应用须先按原请求自行核实三项回显。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --build
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --check build/clients/55214cec603d32dca0889bc333ea89df772ea78139812994e5186bdc7a5c1166/q4t-chat-responses-handoff.tar.gz
```

## 适用范围

L1。基线主线 `0196a949c` 的 Python 客户端对[后台项目工具流](../serve-prompts-business-20261110/background-replay.wire)
的直接 JSON 和流式读取均放过了三个字段的缺失和错配。正确结果 6 项照常交付，12 项错误结果现已拒绝。
当时没有观察到实际服务串用其他客户资料。新读取器不承担服务端鉴权。

本次按[原生请求解析](../../../src/server/responses_plan.cpp)的字符串与风格合同，
[公开投影](../../../src/server/responses_output.cpp)及[旧队列兼容](../../../src/server/responses_execution.cpp)核对。
已知请求内的空字符串、空值和省略分别处理。仅取得局部请求时无法排除未知选项。
精简通知可缺少回显。官方 SDK 的解析对象按保留的字段和附加字段比对，
按键与按 ID 恢复还在解析前核对 JSON 和 SSE 原件的字段类型。
错误只指出字段名。冲突不能交付工具或回答，不能提交该帧的游标。断流发生在已核实的进度之后时，保留该进度的 ID。

## 对照和复核

[样本生成](cases.py)从已有实录取出原函数调用和项目发行号回答。版本号 792 是录制时的内容。
只更改请求与响应的用户、标识和风格字段，以及各路径所需的流开关及分帧。
[六版 SDK 采集](collect.py)使用进程内模拟传输，覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步调用，
以及 Node 6.34.0、7.47.0。每个用例分别使用普通和 beta 接口，检查路径、查询参数、请求体、原操作键、读取次数及断点。

| 八文件包新旧对照 | 数量 | 结果 |
|---|---:|---|
| 省略、显式空值、原文相符、旧标识 | 960 | 两版均交付正确工具调用或结构化回答 |
| 意外新增、缺失、开场或中途冲突、终态冲突 | 2,640 | 前版放过，新版在交付前拒绝 |

[原始观测](observations.json.gz)包含 SDK 的读取结果与游标。
直接流式读取、断线后同 ID 查回、JSON GET、从事件 1 续读、原键 JSON 和流式查回分别验证。
只用查回标志进行按键访问，未向服务发送写入或执行模型。两端应用测试另核对
项目查询首次回包冲突不认领、不读文件，使用相同键恢复后只读一次，复用本地结果不再发起请求。
[工具续答包](../serve-response-echo-followup-20261228/README.md)与[项目标题包](../serve-response-echo-title-20261228/README.md)
以及本包各自解压后核对 1,440 项项目恢复对照。[本包结果](project.json.gz)与[对照原件](../serve-response-local-target-20261223/after.json.gz)一致。
独立包未写入 rev798 或保留的旧服务包。

首轮驱动在后续帧冲突时误要求丢弃先前确认的 ID。根据已存在的断点合同，只有 JSON 未知 ID 或流首帧即冲突时才没有 ID。
保留原错误，修正驱动后对照通过。Node 单元首轮空游标预期及 Python 应用拒绝阶段的断言修正见[日志](../../log/2026-12-28.md)。

重采须在项目独占租约内运行 `python3 -IB docs/evidence/serve-response-echo-20261228/collect.py WORK SDK_MAP`。
使用新私有目录，WORK 下的 `reader/old`、`reader/new`、`followup/new`、`title/new`
须先逐件验包。SDK_MAP 是以 `python-版本` 和 `node-版本` 分别映射到解释器和已安装 SDK 包目录的本机 JSON 文件。
检查新输出与本次登记的解压内容，不能直接覆盖旧回执。
