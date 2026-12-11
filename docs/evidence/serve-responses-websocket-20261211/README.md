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

## 六版客户端的离线复核

使用两包的真实工具转向与预热事件，逐客户端复核事件类型、顺序、调用 ID、函数参数增量、后继回答和 token 计数。Python 2.33.0 使用官方连接的通用发送方法，3.42.1 和 3.55.1 支持类型化的转向方法。Node 6.34.0 与 7.47.0 均在连接进入 open 状态后发送。Python 2.8.1 的官方客户端提供常规 Responses HTTP 入口，该版没有 Responses WebSocket 连接方法。五个有连接入口的版本共回放 240 帧。[逐版本与逐包记录](sdk-matrix.json)

在本机 SDK 安装映射里以 `node` 指定 Node 可执行文件，以 `sdks` 对象指定六个版本的绝对路径。Python 版本的值是解释器路径，Node 版本的值是 openai 包目录。复核程序使用测试环境的 websockets 15。运行后可在新输出目录查看各客户端解码的完整事件和错误日志。

```sh
python3 -B docs/evidence/serve-responses-websocket-20261211/replay_sdks.py \
  --sdk-plan /path/to/sdk-plan.json --output build/websocket-sdk-replay
```

如果连接库在独立目录，使用 `--python-extras /path/to/site-packages`。回放监听本机回环地址，运行期间模型启动数为 0。
