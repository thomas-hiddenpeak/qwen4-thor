# 官方 SDK 写入方法与断线重试

2026-12-18，L1。适用源码为 [37205dbb9](base.txt)。本组在 Thor 上用 CPU 验证了客户端和入口。没有启动模型、调用外部服务或替换设备 rev794。

## 选择客户端

[恢复矩阵](matrix.csv)保留[上一版](../serve-application-write-guard-20261218/matrix.csv)的 1,580 行，增加 245 行专用方法记录。两个 OpenAPI 中声明重试相关请求头的写操作共 63 个。矩阵的行数包含客户端版本、调用方式及失败场景，同一操作有多行。

| 本次复核的 40 项操作 | SDK 专用方法 | 新增记录 |
|---|---|---|
| Assistants、线程、消息、运行与工具回填 13 项 | 全部六版 | 130 |
| Agent、自动化、环境模板、Vault、凭据、Webhook 23 项 | Python 3.42.1、3.55.1 和 Node 7.47.0 | 115 |
| 提示词及版本 4 项 | 六版都只保留通用调用证据 | 0 |

Python 2.8.1、2.33.0、3.42.1 和 3.55.1 分别调用同步与异步资源方法。Node 6.34.0 和 7.47.0 调用异步资源方法。对照[冻结的方法索引](../serve-eval-client-contract-20261207/matrix.csv)，四项提示词扩展没有索引行。通用方法的验证结果保持原标签。

```bash
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --access resource \
  --sdk node-7.47.0 --path '/v1/agents/automations/{automation_id}/invocations'
python3 -IB tools/serve_audit/stored_write_matrix.py --access sdk_delete \
  --path '/v1/prompts/{prompt_id}'
```

## 实测边界

[离线调用](resources.json.gz)通过各 SDK 的内存传输层模拟首个回复丢失，第二次请求返回[已有的原生拒绝响应](../serve-application-write-guard-20261218/README.md)。245 组都保持目标、Beta 头与正文，计数由 0 变为 1，收到 `409 stored_write_outcome_unknown` 后停止。185 组 POST 的请求体与原生探针的空 JSON 对象不同，标为 `offline_variant`。60 组 DELETE 的空正文一致，标为 `offline_sdk`。未重新执行实际写入、外部投递或密钥轮换。

暂停、恢复、触发自动化时，三版较新的 SDK 实际发送零字节。对这三种请求单独用[两个本机 HTTP 入口](gateways.json.gz)和受控 CPU 后端检查转发。每个入口各 15 组。首次返回 503，原生入口省略零计数，可选 nginx 传 0。第二次后端均收到计数 1、`agents=v1` 和长度 0。客户端收到 409 和 `X-Should-Retry: false` 后停止。两个入口已退出。这里验证的是空正文转发与客户端行为，后台任务没有入队。这些转发观察单列，不计入 245 行离线结果。

rev794 尚未登记这批重试保护。在应用写入上关闭 SDK 及代理自动重试。断线后先核对实际记录，避免再次提交同一副作用。后续在综合发行时一起验收同版入口、引擎和回退包。

## 复核

[21 项合同测试](contracts.log)包括重试次数、正文、目标、Beta 和资源方法缺失的反例。[复核程序](verify.py)检查上一版前缀、六版 SDK、两套入口身份和捕获记录。执行以下命令不会启动服务器。

```bash
python3 -IB tools/ci/selected_unit.py tools/serve_audit/test_stored_write_matrix.py
python3 -IB docs/evidence/serve-sdk-registry-resources-20261218/verify.py
```

[离线驱动](replay.py)和[本机入口驱动](gateways.py)的参数依次为私有 SDK 路径清单和仓库 build 下的空输出目录。清单的 `node` 指向 Node 可执行程序，`sdks` 将上述六个版本键分别映射到 Python 解释器或 Node SDK 包目录。入口驱动另读 `Q4T_INGRESS` 和 `Q4T_TEST_NGINX` 指定的测试程序。运行 q4t 本身无需 nginx。
