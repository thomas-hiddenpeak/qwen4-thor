# Responses 查回与续读时核对推理选项

独立包 `e553aeb73ebf` 在交出工具、返回已存结果或推进游标前，核对原请求显式指定的推理、截断、采样、输出上限和指令。rev794 设备随包读端仍为 `4a8a30dfd0f3`。这次 L1 仅更新独立 Python 和 Node 客户端。应用按[交接步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对[完整摘要](readback.json)，不需要重新部署服务。

## 接入约定

- 给读取器提供可信的完整原请求。核对 `reasoning.effort`、`context`、`mode`、`summary`、`truncation`、`temperature`、`top_p`、`max_output_tokens` 和 `instructions`。与[服务端](../../../src/server/responses_plan.cpp)一致，`context=auto` 回显 `all_turns`，`generate_summary` 合并为 `summary`，两个摘要选项冲突时拒绝。
- 未指定的选项可由提示模板或服务决定。允许空值的选项传 null 时不强制要求回显。`mode` 不能为 null。仅含 ID 的进度通知无法核对请求选项，后续完整快照和终态仍需检查。
- 若收到 `ResponseStreamProtocolError`，保留上次已核验的游标，核查原请求和响应 ID，再决定是否只读查回。不得因读取失败重放工具或创建请求。数字游标与既有 `q4t_rc1` 令牌都不保存此次比对所需的生成配置，跨进程仍需可信的原请求。

## L1 复核

[样本构造](matrix.py)使用原生 [JSON、SSE 和已存对象](../serve-matroska-selection-20261215/http.json.gz)及[两次跨包工具接续](../serve-combined-continuity-20261217/packaged.json.gz)。原始数据未改写。反例保持内容和 ID 一致，只改变比较双方的选项或省略已请求的回显。原来只在部分查回时核对的四项设置另有 24 个反例，覆盖普通读取及工具调用。另测创建中、执行中及从序号 18 续读的游标位置。工具样本包括分派前的 `read_release` 及后续回答，不执行工具。

| 检查 | 结果 |
|---|---|
| Python 同步和异步、Node 单元 | 216 和 207 项通过，无跳过 |
| 每版 SDK 88 例 | 原读端放行 68 个反例，新版保留 20 个有效结果并拒绝所有反例 |
| 六版 SDK 的最终包 | 150 次模拟 POST 和 474 次模拟 GET，共 120 例有效、408 例拒绝，判定和游标均符合预期 |

[Python](read.py)使用 2.8.1、2.33.0、3.42.1 和 3.55.1，[Node](read.mjs)使用 6.34.0 和 7.47.0。使用[本地模拟传输](replay.py)，没有发出业务请求。资格基线为 `8fa0ebd7d`，登记交接合入后逐文件复核测试及运行源码。[原始判定及单元输出](observations.json.gz)保留旧版误收。以下命令只复核证据和源码身份。

```sh
python3 -IB docs/evidence/serve-reasoning-receipt-20261217/verify.py
```
