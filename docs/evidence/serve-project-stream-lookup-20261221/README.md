# 项目资料查询遇到流错误后怎样重开

[#1143](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1143) · A07、A08、A12、Q01 · 2026-12-21 · L1

## 实际影响

[Python 查询](../../../tools/examples/response_project_receipt.py)和 [Node 本地进程](../../../tools/examples/js/response_project_store.py)
使用同一提交的完整源码。第二轮回答在 HTTP 200 后也可能收到服务错误。
旧式格式以顶层 `error` 包装诊断。此前 Python SDK 抛出通用 `APIError`，Node 报 `lookup_invalid`。
现在先用[原始事件检查](../serve-response-stream-errors-20261221/README.md)核对字段、重复键、帧边界和结束标记。
只有已经核实的错误才归为 `lookup_remote`。正常 Python 事件仍用 SDK 对象。

Python 按 `release_lookup_error_code(error)` 判断，保留异常中的原始事件。Node 进程只回传固定分类和提示。
服务的同名错误码不能决定本地拒答。保留原操作目录，按[手册](../../APPLICATION_SERVICE.md#发行记录查询的错误处理)重开。
回退到 `5472bae3e` 时沿用原目录和键，另行核对原始错误。独立客户端和设备版本均未修改。

## 对照结果

[修复前](before.json.gz)和[修复后](after.json.gz)各有 500 组双轮查询。以 25 种情况分别核对普通和 beta。
Python 2.8.1、2.33.0、3.42.1、3.55.1 各测同步与异步，Node 6.34.0、7.47.0 各测异步。

| 第二轮情况 | 组数 | 修复后的首次结果 |
|---|---:|---|
| 无名、message、error 三种嵌套错误，分别在收到 0、5、9 个事件后 | 180 | 144 组 Python 和 36 组 Node 改为 `lookup_remote` |
| 有类型的错误和订阅端复用位置 | 80 | 保持 `lookup_remote` |
| 缺消息、混合诊断或结束标记后仍有数据 | 180 | 保持 `lookup_invalid` |
| 409 或请求失联 | 40 | 保留 SDK 冲突和连接异常 |
| 正常收到九个事件并读完 | 20 | 完成本地回执 |

每组只有首轮和回答两次创建。480 组中断均未签发最终回执。300 组重开时只按可信 ID 做一次 GET，
180 组只用原键和请求加 `q4t_replay_only` 查回一次。拿到回执后再次重开都没有发送请求。
Python 直接统计每组只读一次固定资料。Node 核对工具结果逐字节不变、请求序列和原调用 ID，
由共用的 Python 存储流程执行读取。两端最终回答都与原资料的发行号 792 一致。
792 是[历史记录](../serve-storage-guard-release-20261216/issued.json)中的值，设备当前仍登记为 rev794。

## 复核方法和边界

[采集器](collect.py)用[业务存档](../serve-project-receipt-recovery-20261217/observation.json.gz)的两个原生资源，
在临时目录真实执行只读资料工具。按既有夹具派生严格格式、进度和流事件，再插入[故障](cases.py)。
[Python](probe.py)用 MockTransport，[Node](probe.mjs)用内存 fetch 和真实本地子进程。未启用监听、网络请求、模型或设备发行。
仅有解码后对象的自定义迭代器不能提供这项原文检查。

```sh
d=docs/evidence/serve-project-stream-lookup-20261221
python3 -IB "$d/verify.py"
```

重新采集时从对应源码根目录运行 `python3 -IB "$d/collect.py" "$SDK_PLAN" .q4t-work/lookup.json`。
计划以 `python-版本` 指向解释器、`node-版本` 指向 SDK 包目录。复现旧结果时把本目录放入
`5472bae3e5933d3c24764904a69510ce2110a284` 的相同相对路径。使用 Python 3、Node 24 和上述六个本地 SDK。
[输入和结果摘要](change-validation.json)可核对本次源码和证据。
