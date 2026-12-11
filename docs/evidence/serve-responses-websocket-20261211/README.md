# 2026-12-11 Responses WebSocket 双包实机记录

主包和独立回退包各在 Thor 运行了主配置与轻量配置。原生 TLS 走官方 Python 3.55.1 和 Node 7.47.0 SDK。两次工具回填均读到当时的项目登记 756，自动后继均答出 42。两个最终封装的包随后各用自身的 `q4t service run` 再完成一次真实回填。两次 Node 预热的输出 token 均为 0。模型退出后两次租约分别记录 155 和 321 个监控采样，终态计算进程均为空。[配置与 TLS](native-pair.json) · [封装后的服务](managed-pair.json)

在包含所列 Git 祖先的完整项目检出中，可运行以下命令复核。校验器从对应增量还原每个原生源码提交，将其相对于独立父提交的 29 个文件逐一与已评审的实现比对。随后读取八份原始 SDK 事件并核对摘要、工具名及调用 ID、等待与后继顺序、项目版本回答、自动后继和预热计数。

```sh
python3 -B docs/evidence/serve-responses-websocket-20261211/verify_pair.py
```

如果本机保留完整双包，可给同一命令加上 `--packages /path/to/paired` 同时复核两个 manifest、模型程序、接入程序、原生源码登记及随包管理文件。离线检查本身不启动模型。[复核程序](verify_pair.py) · [八份原始事件](sdk-events.tar.gz)

| 源码 | 已公开的基础提交 | 增量 |
|---|---|---|
| 主包 | `7b5f30823eef590b9deee6ae06e9bffb89664242` | [primary-source.bundle](primary-source.bundle) |
| 独立回退包 | `7dd9d484d358f75d251c769958a6dd642389551e` | [fallback-source.bundle](fallback-source.bundle) |
