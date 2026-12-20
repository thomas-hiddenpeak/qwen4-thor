# Chat 发行记录查询的结构化回答

2026-12-20 · [#1011](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1011) · A07、A08、A12、Q01 · L2 · [验收回执](change-validation.json)

## 接入和回退

用[完整源码示例](../../../tools/examples/response_project_receipt.py)的 `ChatReleaseLookup`。
按[接入说明](../../APPLICATION_SERVICE.md#客户端与恢复边界)配置原生 TLS、独立租户和固定记录摘要。
选择 `structured=True` 时，先检查服务器声明可以生成 JSON Schema。首轮仍是 SSE 指定工具，
第二轮在回填后使用严格对象格式。正文示例为 `{"publication_revision": 794}`。
应用在读取器确认结构后，再按精确数值比对真实文件。确认凭据返回原有的发行号、引用、文件摘要和调用标识。

新任务的 `chat-release-v3` 目录只在结构化模式记录格式标记和对应的身份摘要。
普通任务的请求、身份与目录格式未变。保持创建时选择。已经提交的回答只用原键和原正文查回，
服务仍需提供已存创建回执。有最终凭据时可在原身份下离线核对。
收到冲突、回执缺失或资料读取未决时保留目录并人工对账。不要补发创建或修改操作目录。

回退到 `595bb95f0` 仅接续普通任务。新格式目录需保留配套源码。
本次实测为同步 Python ChatClient，[独立包清单](../serve-response-tools-echo-20261220/readback.json)与设备主备包均无变化。
[Responses 的结构化交接](../serve-project-async-20261220/README.md)有单独的操作目录和客户端证据。

## 同一私有实例的四次进程接续

[Thor 记录](observation.json.gz)采用 rev794 主包、临时 TLS 入口与[真实发行记录](../serve-combined-delivery-20261217/issued.json#L4-L6)。
[GPU 租约](lease.json)持续约 53.5 秒。模型启动一次，业务请求为能力读取一次、Chat 四次。
监控轮询未观察到竞争，仍无法排除短于轮询间隔的活动。

| 进程 | 操作 | 已核对的结果 |
|---|---|---|
| 1 | 收到完整工具流，读发行记录，提交 JSON 回答请求 | 读一次。收到 200 响应头后主动退出，未读回答正文 |
| 2 | 用原键查回回答 | 取到 794，同步历史后在保存最终凭据之前退出 |
| 3 | 再次查回 | 相同 ID、正文、来源及历史摘要，结案 |
| 4 | 重开原目录 | 不发请求，凭据相同 |

两个生成轮次共 657 个输入和 42 个输出 token，两次查询未新增生成或额度结算。
退出后预留、设备分配、活跃实例和端口均已清理。13 份受保护状态未变化。登记仍为停止。
[准备脚本](prepare.sh)复用既有私有实例与接续驱动，[动作记录](action.py)核对发送正文、原键及精确回答。
这次没有测试宿主重启或长稳。

## 本地复核

[80 项测试](tests.log)包括错误发行号、拒答、重键、额外字段、近似分数、能力缺失、切换格式和断线恢复。
首次符合协议但发行号错误的完整回答会留下历史，后续正确答案也不能覆盖该历史。
连协议检查都未通过的回包没有成功凭据，仍需保留原件。
[20 个历史对照](migration.json)含原版 v1、v2、合入前 v3 和本版的五种情况。
旧 v1 和 v2 旧程序会接受替换后的正确回答，该历史缺陷仍在对照中，不能追认无历史的凭据。

在该提交运行以下命令。最后一项需要本地保留四个版本的 Git 历史和可写的 `.q4t-work/`。

```bash
python3 -IB docs/evidence/serve-chat-release-schema-20261220/verify.py
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
python3 -IB docs/evidence/serve-chat-release-schema-20261220/migrate.py
```

首轮迁移脚本让旧程序处理 v3 错误版本的后续查回，测试进程没捕获旧模块的异常。改为由当前程序接续。
初次预检时稀疏工作区缺读取器清单，补取同提交文件。两次均未启动模型。
首版离线核验器将每行测试名和模块名中的同名片段计了两次，现按行首统计，复核使用同一份原始记录。
