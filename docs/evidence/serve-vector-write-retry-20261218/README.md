# 向量库写入重试与文件重挂

2026-12-18，Thor 主机 L2，基于 [19b0fdf58](base.txt)。这项修复已通过源码短验。设备登记仍为 rev794，使用该版本时请关闭向量库写操作的 SDK 和代理自动重试。

## 故障与处理

客户端把同一文件重新加入原库后，公开路径仍含相同的库 ID 和文件 ID，内部关联已经更新。旧索引任务有自己的执行身份检查。重新发出的 HTTP 删除只按公开路径定位文件，可能删掉新关联。更新文件属性也会有相同风险。

入口会把带标记的重试传给处理程序。程序确认路由、方法和客户范围后，在存储变更、入队和计费前返回 `409 stored_write_outcome_unknown` 和 `X-Should-Retry: false`。七个操作包括创建、更新、删除向量库，挂接、更新、解绑文件以及新建文件批次。搜索、批次取消和读取沿用原行为。两份 OpenAPI 都保留已有的迁移冲突与 `Retry-After` 定义。

首次请求没有发到服务器时也可能收到该 409。应先核实当前库、文件属性和批次状态，再决定是否主动发起新操作。缺少计数头或计数为 0 的请求仍视为主动请求。网关须保留计数，禁止代理自行重发。没有提供跨请求的恰好一次保证。

## 有界实测

- [原生 TLS 与持久化记录](tls.json.gz)包含 23 条状态对照。上传含登记版本 794 的文本并关联文件，主动解绑后取得 404。重挂后改变属性，再发送迟到的删除，得到 409。新关联、库名和检索内容保持不变。另一租户读取返回 404。正常修改、解绑和删库仍成功，源文件保留到显式清理。
- [Python](client.py) 四版同步和异步、[Node](client.mjs) 两版异步均通过各自的资源方法发起七种写操作。共 70 组。第一次尝试在传输前人为中断，只有第二次通过 TLS 抵达服务端。每组的路径、方法和正文一致，计数从 0 到 1。均只收到一次 409，未继续重发。
- [原生测试](units.log) 4 项、[主机测试](reports.json.gz) 124 项和 41 项来源反例通过。默认环境跳过的 5 项入口检查已使用同版原生入口和已核对的可选 nginx [单独执行](peers.log)，计入 124 项。两入口都保留向量写入计数，搜索和取消未转发该头。
- [CPU 驱动](campaign.py)运行真实原生入口、生产请求处理、索引任务和对象存储，使用确定性向量计算夹具。没有验证模型向量质量或 GPU 性能，未启动模型，临时入口和后端均退出。
- [恢复矩阵](matrix.csv)保留[前 1,825 行](../serve-sdk-registry-resources-20261218/matrix.csv)，新增 70 行。覆盖两份 OpenAPI 声明重试相关头的 70 个写操作。其余接口仍按各自合同处理。

## 复核和交付

```bash
python3 -IB docs/evidence/serve-vector-write-retry-20261218/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --method DELETE \
  --access resource --source cpu_tls_sdk \
  --path '/v1/vector_stores/{vector_store_id}/files/{file_id}'
```

实测用的 `Q4T_FILES_HOST` 指向链接[测试入口](entry.cpp)和 `tests/files_api_fixture.cpp` 的主机程序，`Q4T_FILES_INGRESS` 指向同版原生入口。驱动参数依次为本机 SDK 路径清单和 build 下未使用的输出目录。主备安装、同版入口与回退组合并入下次综合发行，在已有存储窗口核对迟到解绑、新属性和检索。
