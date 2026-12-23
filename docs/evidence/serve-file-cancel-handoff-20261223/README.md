# 文件回执交接时查回已取消的上传

[#1457](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1457) · [交接工具](../../../tools/serve_audit/file_receipt_handoff.py) · [反例](../../../tools/serve_audit/test_file_receipt_handoff.py) · [L1 回执](change-validation.json)

原[三轮预演](../serve-file-receipt-handoff-20261217/README.md)覆盖正常完成，没有取消查回。此前[取消专项](../serve-upload-cancel-lookup-20261219/README.md)只验证同一版本。新交接计划沿用主、备、主三次启动，给每个切换方向单独建一份 Upload 及 Part。保留原来的 33 条操作。

## 在综合发行时使用

1. 在独占租约和发行请求总预算内，使用隔离存储、两个测试租户和已经核实的 TLS 入口。创建前保存随机的 32 位小写十六进制 `run_id`。三次使用同一测试状态，在一小时的上传期限内做完。
2. 在每次启动后核实实际能力，依次调用 `exercise(run_id, stages, capabilities, send, cancel=drop)`。两个回调都接收租户、方法、路径、头、正文。用对应测试身份加前缀和授权，发送一次，禁用重试及跳转。普通调用返回状态、`X-Should-Retry` 或空值及原始字节。`drop` 只处理取消，收到 200 头后直接关闭，第三项返回 `None`。不能预读正文再清空。不要保存密钥。
3. 每次把返回值保存到 `business["file_receipts"]` 并追加到 `stages`。按实际调用数计入每次启动的 `http_calls`。中断保留现场，禁止从缺少完整记录的轮次重新发送取消。按原创建键查询，查不到时保持未知。
4. 执行 `review_pair(plan["packages"], executions, capability_wires)`。传入两份签封清单、三个启动记录及各自原始能力字节。核对角色、程序、入口、协议、记录顺序、每次请求数下限、正常退出及两次取消后的归属。新验收拒绝混合版本和旧版 33 条记录。普通 `review(stages)` 仍可回顾旧记录。
5. 发行驱动另行核对清单来源、状态连续性、能力与进程绑定、租约、完整请求预算、登记及回退。仅做来源比对不能证明两包已完成业务验证。回退旧交接工具需保留单独的双向取消验收，不能据此启用 rev794 的创建查回。

| 阶段 | Files 业务请求数 | 需要看到的结果 |
|---|---:|---|
| 主 | 6 | 分开创建正常和待取消的上传。在收到取消响应头后关闭 |
| 备 | 21 | 沿原键只查，确认同一 ID 已取消。分片关闭、其他租户查无回执。再准备反向用例 |
| 主 | 19 | 反向执行同样的三项检查，另查首次取消仍然成立。保留正常完成、重放及下载对照 |

## 本次预演的边界

[首次记录](first.json)漏传 `--inherit-lease`。驱动检查租约描述符时退出，未启动夹具或发送业务请求。
[第二次租约](lease.json)内，[驱动](driver.py)使用已核对摘要的[同版原生 Files 与入口](../serve-file-recovery-20261217/README.md)，每次在前一进程正常退出后复制关闭的测试存储。使用本地证书，准入由测试夹具控制。能力字段来自原构建的实机响应，夹具未提供实时能力端点。没有启动模型、重封服务或登记包。

[原始业务记录](observations.json.gz)共 46 次请求。29 次收到 HTTP 200，其中两次有意丢弃正文。17 次收到预期 409 且未重试。两次均保留原 Upload ID 及 `cancelled`。已关闭分片查回得到 `upload_not_pending`，另一租户得到 `stored_write_outcome_unknown`。回到第一端仍查到同一取消状态。最终有 4 个 File、4 个 Upload 及 10 个创建回执。13 份受保护记录不变，三个后端和三个入口均正常退出。6 次 NVML 采样未发现计算进程，采样间隔内无法排除所有干扰。

两端均使用同一版测试二进制。实际两包、实际能力、托管接管与在机登记仍待 L3。补充能力和记录格式断言后，用捕获的同一批请求离线重放。包适配测试使用合成的包身份。

```sh
python3 -IB docs/evidence/serve-file-cancel-handoff-20261223/verify.py
python3 -IB tools/ci/selected_unit.py tools/serve_audit/test_file_receipt_handoff.py
```

重现实机预演须另排独占窗口。仅在登记停止、原二进制摘要相符和输出目录不存在时运行。
`fixture` 指向含 `host`、`ingress` 的同版测试目录，`registered` 指向实际登记的构建目录。

```sh
name=serve-file-cancel-handoff-20261223
mkdir -p ".q4t-work/$name"
python3 -IB tools/evalscope/gpu_exclusive.py --inherit-lease --nvml-session \
  --output ".q4t-work/$name/lease-new" -- \
  python3 -IB "docs/evidence/$name/driver.py" "$registered" "$fixture" ".q4t-work/$name/run-new"
```

[首轮独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1458#pullrequestreview-6476540843)发现仅检查 409、错误码和重试头仍可能接受夹带上传信息的错误回包。保持这些字段不变，两个方向各五个反例先复现误收，再按[原生未知结果文案](../../../src/server/stored_read.h)及标准错误结构逐一拒绝。14 项离线检查和新旧两份原始交接回放通过。
