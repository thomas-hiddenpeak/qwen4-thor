# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1674](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1674) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-工具结果中的媒体) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `3540932da73fae291e451dec0d5a8290212232d4`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/cb9503a5be9bba3bdb3b1795040706183d52ff03fd2cc558bda25b25211130c2/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-result-media-20261228/verify.py
```

使用[前版](../serve-response-cache-20261228/README.md)时，应用须先按原请求自行核实工具结果的来源和空值。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit e2b40af74146f3f793e3722d7d3d418b697f338d --build
python3 -IB tools/ci/client_handoff.py --source-commit e2b40af74146f3f793e3722d7d3d418b697f338d --check build/clients/6577bd903d691bc5d5cd30eeca154d89684531d963156db73d6afe5e3db8fc84/q4t-chat-responses-handoff.tar.gz
```

## 验证范围

[样例](cases.py)保留原生工具或结构化回答的响应流，在配套的请求中分别构造普通消息、
函数结果、自定义工具结果和程序子调用结果。每类 19 种输入按创建声明核对。
覆盖缺省、显式空值、双重来源、缺少来源和缓存标记。只检查客户端能否认领结果，
不请求外部文件，不证明变体都能执行或媒体内容真实。

[采集程序](collect.py)把新旧包放在独立目录，使用固定的 SDK 内存传输。
输入为工作目录及本机 SDK 路径表，目录下 `reader/{old,new}`、`followup/new`、`title/new`
分别为对应的解包根目录。路径表的键为 [六版 SDK](../serve-response-operation-20261220/verify.py)
对应的版本标签，值为 Python 可执行文件或 Node 模块目录。该程序另需完整的引擎验收检出。

[对照记录](observations.json.gz)中，352 个普通和 beta 变体分别经过四版 Python 的同步、异步和两版 Node。
每版读取器共 3,520 组。1,600 组合规内容继续交付，640 组原本拒绝的输入仍被拒绝，
1,280 组错误工具结果从误交付改为拒绝。覆盖获取、流读取、提前断流、断点续读和原键 JSON／流查回。
对无效原件，已由调用方打开的流只保留首次读取，不再补查。读取器主动发起的请求为零，断点不前进。
[项目查询恢复](project.json.gz)的 1,440 项对照与原核验结果相同。未重跑模型或变更设备。
