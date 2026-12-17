# 文件清单与已存 Chat 的分页目标

2026-12-18 在 Thor 上使用六版 SDK 做 L1 回归。旧助手遇到全局用途筛选或跟随重定向时，可能将 1 条文件当作完整的 40 条文件清单。在两个 Node 版本中，全局方法覆盖还会把 GET 改成 DELETE。验证只使用内存传输，这两次方法变化均未访问真实服务。Chat 在详情、第一页和后续页都可能跟随跳转，即使最终回包仍含预期的历史标识。

## 接入与回退

使用同一提交的 [Python 文件助手](../../../tools/serve_responses/files_client.py)、[Node 文件助手](../../../tools/serve_responses/files_client.mjs)或 [Python Chat 助手](../../../tools/serve_chat_storage/python_client.py)。Python 复用仓库内的 [SDK 请求保护](../../../tools/serve_responses/stream_client.py)。这三个分页助手均独立于八文件包，现有独立包 `5cd82af47d1f` 与设备 rev794 均未改动。

直接配置最终地址，可以保留路径前缀。移除 SDK 和传输层的全局查询参数、基础地址中的查询串和片段。不要在 Node 的 fetchOptions 中覆盖 method、headers、body 或 signal。用途、排序、页长、历史条件和取消信号通过相应的读取接口明确传入。

遇到跳转先核对最终地址与租户。文件续读要保留已确认的游标和原筛选。Chat 整段恢复失败时不交出部分历史，重读时保留原历史条件。显式缩页仍只处理指定的内存拒绝。普通 Chat GET 保留调用方的重试配置。回退使用[原提交](base.txt)，同时在传输层禁止跳转，清空可能改写目标的配置。

## 验收

[结果](results.json.gz)包含 [Python 同步及异步](pages.py)和 [Node Fetch](pages.mjs) 的请求轨迹、两组既有回放结果的摘要和 67 项测试的日志。Python 使用 2.8.1、2.33.0、3.42.1、3.55.1，Node 使用 6.34.0、7.47.0。

| 范围 | 观察 |
|---|---|
| 190 组新旧对照 | 保留 34 组正常请求。50 组在 307 响应后终止，其中 16 组已经成功获取一个页面或详情。106 组在发送前拒绝 |
| 旧版异常 | 28 组返回了筛选后的一条记录，两组 Node 请求方法被覆盖。它们均包含在上述对照内。片段也在发送前拒绝，部分旧版解析后可能没有将片段发给服务 |
| 16 组普通 Chat 读取 | 首次 503 后按原目标重试，后续页继续使用已确认历史 |
| [文件缩页与取消](../serve-file-page-recovery-20261217/README.md) | 336 个场景，432 次模拟 GET，结果与已有证据一致 |
| [Chat 条件分页](../serve-chat-history-guard-20261217/README.md) | 4 版 Python SDK 同步和异步及标准库对照，共 108 个场景。结果与已有证据一致 |

从本提交根目录执行第一条可复核。其余命令用于重新采集。SDK 计划含 node 的可执行文件路径以及 sdks 对象，版本分别映射到 Python 解释器和 Node 包目录。输出目录须为 build 下未创建的路径。没有模型启动、网络监听或设备发行。自定义传输须执行 SDK 的重定向设置，代理的内部重放需要单独约束。

```bash
python3 -IB docs/evidence/serve-sdk-page-targets-20261218/verify.py
python3 -IB docs/evidence/serve-sdk-page-targets-20261218/replay.py "$SDK_PLAN" "$Q4T_SCHEMA_PYTHON" build/pages
python3 -IB docs/evidence/serve-sdk-page-targets-20261218/replay.py "$SDK_PLAN" "$Q4T_SCHEMA_PYTHON" build/page-retry policy
```
