# 工具回填之后只查回原操作

[#1081](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1081) · A07、A08、A12、Q01 · L1 · [用法与回退](../../SDK_METHOD_COMPATIBILITY.md#工具回填丢失回执)

[八文件包](readback.json) `a2a20fc08f50e839c411ba9e78be6e0bcbcd3eaa6b333a451d1d10faa16682f1`。
[前一版](../serve-tool-wire-decimal-20261221/README.md) `cb5610aa55536ef415216c5c21c26645e1c56ed46b1e50855403f3803efb4a6d`。
变化限于两端 Responses 读取器与 TypeScript 声明。单次写入另用同一提交下的
[Python](../../../tools/serve_responses/write_client.py) 和 [Node](../../../tools/serve_responses/write_client.mjs) 助手。
退到前一版或 rev794 随包版时，保留原任务和游标，由应用先按下述条件核对原件，不重发。

## 为什么保留原请求

[视频记录](../serve-tool-video-20261220/README.md)中的两个结果按调用的反序写入。
结果助手会按调用顺序组装，重建的数组改变了[写入身份](../../../src/server/stored_write.cpp)。
新增的本地核对函数根据已确认调用、执行结果、可信历史和原始响应，检查续答或会话追加的父对象、
结果类型、调用 ID、调用方和完整内容，再返回实际提交顺序的副本。重排、遗漏、重复和替换要分开处理。
本地核对不确认写入成功。租户、操作键、选择器、完整路径、非结果字段、历史和本地账本必须另有可信来源。
仅凭调用与结果无法证明当时的顺序。保留实际提交的请求体，不要从读回的已舍入字段反推原件。

## 对照结果

[样本生成](cases.py)使用[结果助手的调用样本](../serve-tool-result-builder-20261221/README.md)，
从[发布记录](../serve-project-typed-20261220/README.md)的创建事件与已存回答还原终态，按键查 JSON 的变体去掉流选项。
视频使用真实写入、首帧、续读和完整读取，调用资源由原记录投影，按键查流用首帧拼接后续事件。
[项目文档](../serve-invocation-type-20261217/README.md)从原追加和回读条目构造回执页。
同名并行、程序子调用、异步补交和单字段反例使用构造记录。这里检验客户端恢复逻辑，没有再执行工具或服务。

[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 各含同步和异步，[Node](client.mjs) 6.34.0、7.47.0 各一组。
每种方式含 142 例，普通和 beta 都覆盖 Responses。每包模拟 1,420 次首次写入，返回前断开或只给创建事件。
[逐次记录](observed.json.gz)核对方法、路径、选择器、操作键、正文、数组顺序与游标，忽略对象键顺序。
候选有 590 次在发起恢复前停止，旧包没有此函数，对这部分按人工对账保留，不计为旧包误放行。
其余各包只有 590 次带原键和 `q4t_replay_only` 的查询及 240 次按 ID 的 GET，没有第二次普通写入。

| 后续结果 | 每包次数 | 判断 |
|---|---:|---|
| 正确业务答案 | 100 | 发布修订号 794 或视频首尾颜色与修订号均相符 |
| 已确认追加 | 50 | 逐项核对原写顺序和调用 ID，只确认回执 |
| 错误回包 | 420 | 拒绝不匹配的来源、内容、类型或事件。视频续读成功到 28，受损时停在 2，未确认终态 |
| 进行中 | 40 | 保留原响应 ID |
| 类型正确但值错 | 40 | 795 符合数据类型，业务对照判错 |
| 未知与键冲突 | 90 + 90 | 保留两种 409 分类，不重新发起 |

初次组包时漏选声明文件，源码比对拒绝该包。补齐三个文件后重建。制作程序调用方反例时，
共用的嵌套对象影响了原件，改为独立副本后重新采集。移除旧包驱动对预期分类的引用后，记录摘要相同。

## 首审反例

[#1082 首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1082#pullrequestreview-6431851557)
发现取会话 ID 会略过[服务拒绝](../../../src/server/responses_plan.cpp)的多余字段。
原请求和提交正文的会话引用现在都只接受字符串或仅含 `id` 的对象。
[40 份新旧包对照](review.json.gz)沿用视频首帧与已知 ID，20 份合法引用保留答案，
另 20 份在本地副本的会话对象中添加 `previous_response_id`。
[首版](first.json)均发出 GET 并交付答案，修订版均在读取前停止并保持游标 0。

## 复核

在仓库根目录执行 `python3 -IB docs/evidence/serve-tool-followup-recovery-20261221/verify.py`。
[校验器](verify.py)从来源重建样本，对照两个包的离线记录与[输入摘要](change-validation.json)。
重新采集需在独立工作目录 `old`、`first` 与 `new` 中依次解开前一版、首审版与最终版，再给脚本依次传入
SDK 路径表和工作目录。路径表的键是脚本中的版本名，值为解释器或 Node 包目录。传输只使用内存。
[类型样例](types.mts)复制到工作目录下一级，分别解析两版 Node SDK，以
`tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts`
核对类型保留及追加参数反例。无设备切换、持久写入或性能结论。
