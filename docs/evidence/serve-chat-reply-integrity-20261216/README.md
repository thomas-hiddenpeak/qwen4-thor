# 在交付工具调用前核对 HTTP 回包

2026-12-16，独立 Chat 和 Responses 客户端 L1。当前客户端可直接使用。
设备保留 rev792 和停止意图。此处只改了包内的 Python 和 Node Chat 客户端，
其余 6 个文件与[上一版](../serve-discovery-bindings-20261216/README.md)逐字节一致。

## 直接使用

在包含本次修复的已审提交中执行下列命令。输出含本地路径和摘要。

```bash
python3 -IB tools/ci/client_handoff.py --build
```

[八文件摘要](readback.json)给出本次归档及上一版的身份。为本次验收保留的
归档为 `8ce212ca3ad1b4c0896542b31d9a8e1765dbf2bdee20a1fd2dd4e4d4a14d1cf5`。
源码与归档核对通过后，可用新的客户端读取 rev792 的已有业务。
服务器是否支持按键只查询已存写入，仍需另查能力接口。
[按键恢复](../serve-stored-receipt-recovery-20261216/README.md)需要配套新版入口和引擎。

## 接入要求

代理应保留唯一的 Content-Type。Chat JSON、历史、发现和取消用 application/json，
流式 Chat 用 text/event-stream。取消接受为 202，其余这里的成功响应为 200。
即使 HTTP 状态和正文完整，带 Content-Range、重复 Content-Type 或含逗号的合并值
也会触发 ProtocolError。仅使用普通单值类型参数，例如 charset=utf-8。
不根据部分回包执行工具或确认取消。原始捕获数据只用于排查，
不应由应用转为可执行调用。应用也不应在出错后自动重发。

## 验证

[离线注入脚本](replay.py)在前后两个真实归档解包目录加载 Python 标准库客户端。
[Node 脚本](replay.mjs)分别使用 6.34.0 和 7.47.0 两版 SDK。
四类成功响应分别为工具 JSON、工具 SSE、取消回执、单页已存历史。
每类保持状态和正文相同，单独切换正常、范围、重复及合并后冲突的头。
测试没有发出实际网络请求、调用工具或启动模型。

| [回放](comparison.json.gz) | 保留正常回包 | 放行异常回包 | 拒绝异常回包 |
| --- | ---: | ---: | ---: |
| 上一版 | 12 | 36 | 0 |
| 本次 | 12 | 0 | 36 |

每次只观察到一个请求。Node 发生错误时保留原始字节与传输终态。
[核验器](verify.py)检查 116 项 Python 客户端、123 项 Node 客户端、
16 项桥接与 23 项回执测试的结果，以及归档文件身份和反例载荷。
随包客户端统一在下一次综合发行更新。本次没有签封或安装设备包。
