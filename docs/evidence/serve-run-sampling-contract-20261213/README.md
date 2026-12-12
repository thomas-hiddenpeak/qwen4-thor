# Assistants 采样默认值与线程创建

在主线 `22e72b9d8` 的原生处理器上重现了两类写入错误。创建和修改 Assistant 都接受了 `temperature=2.00000000000000000001` 和 `top_p=1.00000000000000000001`。两者转为双精度会恰好等于上限，保存的原始 JSON 却仍然越界。另一个错误是向 `POST /v1/threads` 发送 JSON `null` 会创建一个持久线程。原件同时记录了数据库行数和 HTTP 状态。 [旧版回归](before.txt) · [旧配置写入](before-writes.jsonl) · [旧线程记录](before-thread-bodies.jsonl)

修复在新建和修改 Assistant 时复用 Run 的采样校验器。四次越界写入均返回 400，并指出具体字段。已有异常配置仍可读取，单次 Run 可以显式覆盖该值，更新原 Assistant 后也可正常继承。创建线程允许省略请求体、发送 `{}` 以及传入可空字段。传入非对象、残缺 JSON 或非法嵌套字段时返回 400，对象库中的线程数保持原值。 [修复后配置](assistant-writes.jsonl) · [12 个线程输入](thread-bodies.jsonl)

## Run 如何取值

| 请求及保存的配置 | 原生 Run 和后台生成计划 |
|---|---|
| Run 给出合法数字，含 0 | 使用请求值 |
| Run 省略或传入 `null`，Assistant 已有数字 | 使用该 Assistant 的保存值 |
| 两处都缺少有效配置或都是 `null` | `temperature` 和 `top_p` 各取 1 |
| 请求发送越界数值或错误类型 | 400 返回错误字段，后台作业数为零 |

固定的 OpenAPI 同时允许这两个字段为数字或 `null`，温度范围为 0 到 2，核采样范围为 0 到 1，字段声明的默认值均为 1。上表的继承顺序来自 q4t 的实际执行。现有线程和创建线程并运行各测 17 例，检查准入回包、终态 GET 和后台工作进程接收的采样选项。18 个成功 Run 都执行了 CPU 测试回调。工具回填另测两段执行，等待期间把 Assistant 的采样从 `0 / 0.75` 改为 `2 / 0`，原 Run 的回填与终态仍保留 `0 / 0.75`。 [两个 Run 入口](run-sampling.jsonl) · [工具回填](tool-sampling.jsonl)

## 验收与复核

Thor 原生对象库和 HTTP 处理器运行 10 项定向用例。旧代码 2 项失败，修复后 10 项通过。Python 3.55.1 与 Node 7.47.0 经回放端点各发 13 个请求，检查实际路径、JSON、可读的终态及 400 参数。四版 Python 和两版 Node 创建空线程时均发送 `{}`。工作进程使用合成文本或工具增量，模型启动与设备登记均为 0 次。设备观察时为 rev772、STOPPED。 [定向结果](focused.txt) · [设备和二进制](host.json) · [SDK](clients.json) · [六版默认请求](default-thread-clients.json)

在仓库根目录执行下列命令可复核原件。提供 `--schema /path/to/openapi.json` 会额外核对摘要并逐项使用固定的官方 OpenAPI 3.1 校验。重放客户端时使用已安装的 Python SDK、Node 和 Node SDK 包目录。

```sh
python3 -IB docs/evidence/serve-run-sampling-contract-20261213/verify.py
python-with-openai docs/evidence/serve-run-sampling-contract-20261213/clients.py /path/to/node /path/to/openai
```
