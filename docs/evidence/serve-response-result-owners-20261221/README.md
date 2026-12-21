# Responses 结果属于哪一次调用

Issue #987 再开，基线 `5bd4c56708fcf3923ab041526ba1ef5c9c39d3e5`。L1。独立包与源码适用，设备登记不变。
[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具结果的历史归属) · [交接摘要](readback.json) · [输入与证据摘要](change-validation.json)

## 为什么重查

[原验收](../serve-structured-dispatch-20261220/README.md)把不同 ID 的 `prior` 当作历史结果。
这条合成请求只有本轮用户文本。旧读取器仍交出旁边的待办，旧组装器还能生成续答。
重放保留原始记录，并另加确实提供前一调用的正例。没有据此推断设备发生过同类故障。

## 边界

- 从原始请求及可用历史冻结函数或自定义工具的调用 ID、类型、名称、命名空间和调用方。
  成功终态先过原有形状与同批冲突检查，再核对带调用 ID 的结果。
  完整输入且历史可穷尽时，拒绝找不到调用的结果。已见 ID 重复、跨类型或明示归属矛盾也拒绝。
- 无原输入、未解析引用或未知前缀不能证明历史为空。已知冲突仍拒绝。
  可信父响应和解析后的引用纳入检查。原声明未知时，能读不代表能组装。
- 已提供的结果按条目 ID 和调用 ID 分开索引，按任一可见 ID 核对。比较正文摘要、类型与可见归属、状态。
  函数状态缺省按原生 `CanonicalItem` 的 completed。会话投影可能隐藏自定义结果状态，未知时不推断成功。
  对照 `src/server/responses_state.cpp` 和 `src/server/conversation_state.cpp`。
  精简项、失败诊断和托管配对保留原规则。调用方仍需按本地账本核对未提供的结果、实际执行与权限。
- 对照原生输出和代理工具路径，包括 `src/server/responses_output.cpp`、
  `responses_agent_execution.cpp` 与 `responses_automation_execution.cpp`。
  未改服务器、检查点格式、持久化和模型。

## 离线复核

四版 Python 同步与异步、两版 Node，标准和 beta。实际 SDK 使用内存传输。
下表为[两版读写记录](observed.json.gz)中的定向样本数，不能估计实际流量中的错误率。

| 每版观察 | [旧包](../serve-function-media-continuation-20261221/readback.json) | 新包 |
|---|---:|---:|
| 读取交出工具 | 3,580 | 1,200 |
| 读取正常无待办 | 160 | 160 |
| 读取拒绝 | 380 | 2,760 |
| 组装后发送到内存传输 | 1,040 | 360 |
| 在 GET 检查时拒绝 | 0 | 340 |
| 在组装时拒绝 | 0 | 340 |

逐条核对流、续读、截断后查询、按键及普通读取。新增拒绝中 340 条来自原合成对照，960 条来自新增归属反例，1,080 条来自新增正文、状态、ID 或重复结果反例。
不推进被拒终态，保留最后确认位置。回填核对完整路径和请求体，拒绝后均无 POST。
[原组装对照](../serve-tool-result-builder-20261221/README.md)的 700 条结果相同。
[发行查询](../serve-project-first-turn-results-20261221/README.md)另用当前源码重放 240 组，逐组与原修复后记录相同。
原单元测试两处改为检查更早的协议异常，业务码仍为 `lookup_invalid`。
两端新增单元还检查结构化回答、传入后修改历史、可信父响应和解析引用。
中间候选 `695e729fe` 首次只检查归属，两端均复现同 ID 正文变化后仍交出回答。该候选未单独交付。

在仓库根执行 `python3 -IB docs/evidence/serve-response-result-owners-20261221/verify.py` 复核记录和包内文件。
重新采集时，在独立工作目录下分别保存两份 `old.tar.gz`、`new.tar.gz` 并解包至 `old/`、`new/`。
向 `collect.py` 依次传入六版 SDK 路径映射 JSON、该目录及新的输出路径，使用与原验收相同的环境。
回退 `2a390cd367f5` 时按应用账本逐条核对，再认领或组装，既有检查点保留签发包。
