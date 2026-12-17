# 文件删除、技能和容器写入的断线保护

在 Thor 主机完成 L2 验收。设备 rev794 主备包保持原样，仍须关闭下列写操作在 SDK 和代理中的自动重试。

| 对象 | 本次保护的主动操作 |
|---|---|
| 文件 | 删除文件 |
| 技能 | 创建技能、发布版本、更新默认版本、删除版本、删除技能 |
| 容器 | 创建容器、写入文件、删除容器文件、删除容器 |

请求通过认证后，`X-Stainless-Retry-Count` 为正数时，在接收文件到暂存区、保留版本或执行删除前返回 `409 stored_write_outcome_unknown`，并设置 `X-Should-Retry: false`。这表示服务无法确认第一次提交的结果。先按原租户查询对应的文件、技能版本或容器，再决定是否主动发起新的操作。省略计数和计数为零均按主动提交处理。没有跨请求恰好一次保证。创建文件仍可按原键查回。

## 实测

- [六版 SDK](tls.json.gz)使用[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步方法以及 [Node](client.mjs) 6.34.0、7.47.0 的异步方法。第一次写入成功后，传输层截获实际 200，给客户端注入断线。100 组重试计数均从 0 到 1，第二次收到 409 后没有再发送。90 组调用专用方法，Python 2.8.1 的 10 组技能调用使用 SDK 通用方法。26 组为 multipart，24 组为 JSON 正文，另 50 组是无正文 DELETE。矩阵将后两种归在 json 栏。上传按字段名、文件名和实际字节核对，允许 MIME 边界变化。
- [30 条状态对照](control.py)在停止的测试对象库副本上执行。迟到的更新和删除未回退默认版本 2，另一租户读取返回 404。技能创建、版本上传和容器写入分别在只发送第一块且未发结束块时收到 409。主动删除成功，原键创建文件可取回同一文件，最后三个列表均为空。
- [初次失败](initial.json.gz)原样保留诊断，路径已脱敏。首次测试入口漏接技能工作进程，三个客户端收到 503。生产入口及常规测试入口已有该分派。只修正[夹具入口](entry.cpp)并重链，服务库未变。随后 Python 2.33.0 的单个上传元组被 SDK 忽略，返回 400。改用单元素列表，只重做这一版。失败未计为通过。
- [原生测试](units.log) 5 项、[主机相关用例](reports.json.gz) 127 项和 41 个来源反例通过。原生和可选 nginx 入口均已核对转发。五组隔离的本机原生 TLS 测试入口和后端均退出。使用真实存储、技能工作进程和生产处理代码，模型启动零次。

## 复核与交付

[当前矩阵](matrix.csv)保留[前 1,895 行](../serve-vector-write-retry-20261218/matrix.csv)，共覆盖两套 OpenAPI 声明了保护头的 80 个写操作。可在仓库根目录离线复核。

```bash
python3 -IB docs/evidence/serve-file-resource-retry-20261218/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --method POST \
  --source cpu_tls_sdk --access resource --path '/v1/skills/{skill_id}/versions'
```

[实测驱动](campaign.py)通过 `Q4T_FILES_HOST` 指定链接测试入口与 `tests/files_api_fixture.cpp` 的程序，`Q4T_FILES_INGRESS` 指定同版原生入口。参数依次为本机 SDK 路径清单、build 下未使用的目录和可选 SDK 名。状态对照使用保有两份测试源文件的 sdk-b 私有副本。

下次综合发行将引擎与入口同步更新，在两包既有存储检查中核对默认版本、迟到删除、文件创建回执和回退。使用项目模板的可选网关需重新生成配置。
