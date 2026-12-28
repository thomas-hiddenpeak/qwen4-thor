# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1680](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1680) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-原请求和续流参数) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `99c68c03b4557b3cbc13e1fced1ceeaece067526`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/bad72e2916b202aaf12ff271b2b2a8eddedd0aa3ac60e3ba4469493e15f23ca3/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-stream-options-20261228/verify.py
```

使用[前版](../serve-image-policy-20261228/README.md)时，应用须在恢复前自行核实流式选项、超时、种子及成对的取消字段。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 83fe72dbe32be2d603e01de59965a5c32f7c41e9 --build
python3 -IB tools/ci/client_handoff.py --source-commit 83fe72dbe32be2d603e01de59965a5c32f7c41e9 --check build/clients/8dcad6892616b4faea8c5f6e8e972a4a0ce59f7c2bee4d075cfe553d71c69456/q4t-chat-responses-handoff.tar.gz
```

## 恢复前检查

新任务保存提交时的完整 JSON 和对应客户端。不要把本地断点、运行日志、取消值写入公开记录。
普通与 beta 的续流、从头读与完整重放均沿用原请求中明确的 `include_obfuscation`。
保留 `starting_after` 与独立的 `include` 参数。按原键查回仍发送带查回标记的原请求，
普通 JSON 查询不加流式选择器。旧客户端的流式 GET 使用服务端默认填充。
既有任务固定原签发包和状态，应用另查种子、超时、取消字段及流式选项。
若旧任务严格要求关闭填充，勿依赖旧包续流助手。可用原客户端的 JSON 查回核对已存终态，
保留未确认操作，不重新创建任务。

## 验证范围

[原生创建](../../../src/server/responses_plan.cpp) · [流式 GET](../../../src/server/responses_api.cpp) · [事件填充](../../../src/server/responses_output.cpp)。
[三条录制业务](../serve-response-operation-20261220/README.md)覆盖函数、自定义工具与项目版本结构化答复。
[用例](cases.py)只在内存传输中改变请求条件或读取方式。没有访问线上服务或生成新答案。
Python 2.8.1、2.33.0、3.42.1、3.55.1 各测同步、异步。Node 6.34.0、7.47.0 各一组。
[Python](read.py) 与 [Node](read.mjs)记录请求方法、完整查询参数、交付类型和断点位置。
按键查回还逐项比较请求体。保留[两版观测](observations.json.gz)。

| 用例 | 配对数 | 结果 |
|---|---:|---|
| 显式开关的流式 GET | 360 | 补回 180 个 false 和 180 个 true，保留原来的 beta、投影及位置 |
| 其他有效请求 | 1,140 | 省略、空对象、空值、普通查询及原键查回维持原行为 |
| 非法原请求 | 1,800 | 旧端发出请求并交付，新端在发送前拒绝，游标不动 |

五种读取方式分别为普通 GET、按键查回、带位置续读、完整重放及仅有响应 ID 时续读。
反例覆盖非法开关、误用 Chat 选项、非整数种子、超时越界及缺少配对字段。真实发生率未知。
[项目恢复](project.json.gz)另按包[逐项比对](project.py) 1,440 组[历史记录](../serve-response-local-target-20261223/README.md)。
只有 60 次原先实际发送的续流 GET 多出 `include_obfuscation=false`，其余请求、结果与游标均保持一致。
项目对照复用了同一份旧记录，三套包的计数不累加。

从引擎根目录执行上方 `verify.py` 复核。需要重新采集时，在项目独占租约中运行
`python3 -IB docs/evidence/serve-stream-options-20261228/collect.py WORK SDK_JSON`。
`WORK` 下放 `reader/old` 和 `reader/new`，并放 `followup/new`、`title/new` 的各自独立解包目录。
`SDK_JSON` 将上文的 `python-版本` 映射到 Python 可执行文件，`node-版本` 映射到 SDK 包目录，
均使用绝对路径。比对新采集的 `streams.json.gz` 与 `observations.json.gz`、
各包文件与相应 `project.json.gz` 的解压内容。设备 rev798 继续停机，未更换服务程序。
