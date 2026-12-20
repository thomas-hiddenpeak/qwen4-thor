# 两次中断后查回结构化发行号

2026-12-20 · [#1005](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1005) · A07、A08、A12、Q01 · L2

## 适用与恢复

取[完整源码示例](../../../tools/examples/response_project_receipt.py)与同版读取器。
在[查询示例](../../APPLICATION_SERVICE.md#客户端与恢复边界)的构造参数里传 `structured=True`。
工具声明的 `output_schema` 和流式回答的严格 `text.format` 都要求对象中只有整数 `publication_revision`。
回答的值还要与应用指定的发行记录一致。过程消息中的数字、拒答或额外字段不能用于确认。
应用的成功凭据仍含文件引用、文件摘要、对应工具与回答 ID。

默认仍用纯数字回答。每次重开必须保持创建时的格式、beta 选择、租户、端点和原资料。
保留全部私有目录。回退时旧版仅处理已有纯文本任务，结构化任务继续配套使用支持它的源码。
工具调用失败或已认领但未保存结果时，先核对现场，不能向同一任务再发创建。
[独立包](../serve-response-action-refusal-20261220/README.md) `547eb39869f8` 提供读取器，应用示例从完整源码取得。
rev794 不换包，设备上的服务保持停止。

## 实机观察

在 Thor 上用已登记主包启动一个私有模型和临时原生 TLS 入口。实际读取[发行登记第 4 至 6 行](../serve-combined-delivery-20261217/issued.json#L4-L6)，
固定路径和文件摘要。同步 Python 的 beta 路径共 5 个 SDK 请求，另有 1 次能力读取。

| 客户端进程 | 操作和核对结果 |
|---|---|
| 2.8.1 | 提交后台工具轮。收到响应头后退出，未读正文 |
| 3.55.1 | 按原键查回在途 ID，尚未读资料 |
| 2.33.0 | 改用普通入口时在本地停止，未发送 |
| 2.33.0 | 按 ID 取回工具，核实调用、读一次资料并提交结果。持久化首个 SSE 事件和回答 ID 后退出 |
| 3.42.1 | 更换临时 TLS 入口后按原 ID 查回，核对流前缀和 `{"publication_revision": 794}` |
| 3.55.1 | 从本地凭据重开，未发送请求或再次读资料 |

[实机记录](observation.json.gz)包含工具轮 345 输入、18 输出和回答轮 240 输入、10 输出，结算 613 token。
未自动重发。另一租户无准入和扣费。结束时活动任务、预留与分配台账归零，端口可重新绑定，
13 份受保护状态未变。[独占租约](lease.json)约 82.2 秒，未观察到其他计算进程。采样间隔内的短时干扰不能排除。
[本地传输记录](contracts.json.gz)另含四版 SDK 的普通与 beta 共 24 组，覆盖跳转、默认查询、原键查回和中断。
本次未验证模型重启、异步 SDK 或普通入口的实机结构化查询。

## 核验

```bash
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
python3 -IB docs/evidence/serve-project-typed-20261220/verify.py
```

以上使用本地数据。复现实机时按[原租约和环境](../serve-project-beta-20261220/README.md)准备新工作目录，
用 `prepare.py 工作目录 独立包文件` 校验包并生成驱动。准备程序只复用原查询的驱动和离线传输，切换到本次读取器并开启结构化格式。
四版 Python 各用对应解释器运行工作目录的 `matrix.py`，将结果放入该目录的 `python-版本.json`。
用原说明的独占命令运行工作目录内的 `driver.py`，一次租约覆盖整轮。工作目录还需提供
`client_handoff.py --check` 产生的 `client.json`。运行 `collect.py 工作目录` 后查看新建的 `collected/`。保留原始记录与失败现场。
