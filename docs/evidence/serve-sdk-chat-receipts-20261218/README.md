# Chat 元数据写入的回执核对

2026-12-18 在 Thor 主机执行 L1。独立客户端包 SHA-256 为 `ffe175d965f1493d57dd7de90071b046029c0bd6376eb042a35e30ef97fc2dd3`。保留[前版](../serve-sdk-reference-receipts-20261218/README.md)以便回退。设备主备包仍为 rev794，未进行模型或服务测试。

## 接续方式

在本提交根目录运行 `python3 -IB tools/ci/client_handoff.py --build` 可复建 8 文件归档。用 `--check` 加包路径核验。按原目录一起解包，保留 `tools/examples` 下的 Chat 读取器和传输模块。Python 可按包或单模块方式导入 Responses，Node 在查回 Chat 时加载相邻读取器。两者均只用原有依赖。

通过 `recover_stored_write`、`recover_stored_write_async` 或 `recoverStoredWrite` 查回 Chat 元数据更新时，传入原始目标、正文、键、租户和已核对的能力。若目标含历史标识，保留完整查询串。SDK 只发送一次带查回标记的 POST。返回对象保持原有字段和选择顺序。

旧版只要求 choices 数组非空。现在复用普通 Chat 的读取规则，核对模型字段、选择数与索引、消息、结束原因、用量和工具载荷。工具参数保留原文，仍需调用方先校验再决定是否执行。回包残缺时报告 `ResponseStreamProtocolError`，原写入可能已生效，应保留原键核查目标。元数据请求没有最初的生成参数，无法单凭此次回包证明回答内容或模型名与原生成逐字相同。

## 证据

[已登记历史条件的真实请求和回包](../serve-chat-history-guard-20261217/README.md)提供正例。[样本](cases.py)另含无条件查回、多选项乱序、函数与自定义工具、截断、用量错误、错误信封和缺字段等改动。以[前后两个包](readback.json)分别跑四版 Python 同步和异步入口、两版 Node 异步入口，使用内存传输，保留 SDK 默认重试配置。

[570 组对照](results.json.gz)中，140 组合法回包和 50 组原有拒绝保持原结果，另 380 组从误收变为拒绝。每次只发出 1 条查回请求。823 项局部回归与输入合同摘要检查通过。用 `python3 -IB docs/evidence/serve-sdk-chat-receipts-20261218/verify.py` 离线核对。
