# 程序化工具与长流式请求的综合发行

本组收录长工具 SSE 心跳、程序化工具严格读取器、可选宿主定时器清理三项已合入的修复。两份正式程序均使用 Release 和 `Q4T_BUILD_TESTS=OFF` 编译。主包和回退包各保留自己的原生来源和容量依据。可从[冻结源码与分发清单](../serve-distribution-preflight-20261213/README.md)独立复现这两份来源。

Thor 在一份独占 GPU 租约内依次启动两个程序的 primary 和 light 容量。每次通过原生 TLS 读取容量，再使用官方 Python SDK 调用项目资料工具，按原命名空间、父调用和子调用 ID 回填 `docs/MODEL.md` 的三行内容。流式回答给出模型名与引用，存储读回一致，另一租户收到 404。主包使用 SDK 2.8.1，独立回退包使用 2.33.0。

| 项目 | 实测 |
|---|---|
| 正式原生构建 | 两个不同二进制，每份 1,151 个协议输入，33 个构建配置项 |
| 容量业务 | 4 次启动、8 次生成、20 个公开请求 |
| 客户与设备状态 | 客户配置、恢复账本及发行入口等 20 个文件按摘要核对，端口与模型进程均已释放 |
| 资格复核 | 每份独立容量记录验证留存的父资格，并拒绝每项已变更的观察字段、客户字段、模板和入口身份 |

原始请求结果保存在 [TLS 采集](capacity.wire.tar.gz)，各包程序和构建配置见[正式程序身份](programs.json)，设备观察见[容量回执](device.json)与[GPU 租约](lease.json)。从仓库根目录执行 `python3 -IB docs/evidence/serve-tools-stream-release-20261213/verify.py` 可复核。

## 已登记 rev778

Thor 已登记 rev778。长工具调用心跳、程序化工具严格读取与可选宿主定时器清理已进入主包和独立回退包。四组容量与两个受管包共处理 46 个公开请求、14 次生成。两包的真实视频调用耗时 138.5～138.8 秒，分别收到 27 和 27 个心跳，回放与下载一致。设备按 STOPPED 意图登记，切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [实际包](registration/packages.json) · [受管业务](registration/managed.json) · [登记回执](issued.json)

阶段 CI 共 4,277 项合同通过，用时 48.7 分钟，受管业务与其重叠 10.1 分钟。停止态登记的独占租约用时 54.0 分钟。从首个容量租约到登记结束共 113.5 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49093911247)

登记后可使用[操作员入口](registration/operator-readback.json)和发行回执中的 `day.operator`。长稳实跑与设备维护窗口仍由操作者安排。独立私有 MPS 保留 rev776 的原始资格。

## 客户端与运维适用范围

| 入口 | 已验行为 | 证据 |
|---|---|---|
| 主包 Python 2.8.1、回退包 Python 2.33.0 | 通过随包读取器解析真实命名空间工具调用与 SSE，按调用 ID 回填项目资料。同租户可读，异租户收到 404 | [两包 HTTP](registration/managed.http.tar.gz) |
| Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 | 函数、自定义、shell 和补丁工具的父调用及非法输入。三份变动文件与已验六版矩阵逐字节相同 | [证据复用](registration/source-reuse.json) · [原 SDK 结果](../serve-program-tool-contract-20261213/matrix.json) |
| 原生 TLS 与受管网关 | 两份程序的 primary、light 容量均以 TLS 访问。受管长流和文件下载使用隔离网络中的包内回环 HTTP | [容量](device.json) · [受管业务](registration/managed.json) |
| 可选宿主定时器 | 两包带有在已验 CPU 服务存活时成功撤下故障定时器的管理代码。真实宿主重启待设备窗口 | [实机来源](registration/source-reuse.json) · [原 CPU 验收](../serve-host-trigger-removal-20261213/README.md) |

首轮只读保留池查询遇到设备锁，首次登记又在申请租约前遇到旧回执目录。两次均未改变设备登记。修正本轮目录后，只重试了相关操作。[原始诊断](registration/prepublication.json)
