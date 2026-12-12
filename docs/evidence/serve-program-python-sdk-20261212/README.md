# 程序化 Python 的六版客户端回放

同一个 Thor 响应包含密封程序、Python 容器子调用和程序结果。六版官方 SDK 的默认读取器均读到同一项目文件内容、子调用、容器 ID 和连续的 36 帧。Python 3.55.1 与 Node 7.47.0 复用已有默认读取回执，其余四版使用原始正文。Python 通过 MockTransport，Node 通过注入的 fetch 读取数据。 [设备原始结果](../serve-program-python-20261212/README.md) · [逐版回执](matrix.json)

| Python 版本 | 官方原类型严格校验 | 随包程序化类型严格校验 |
|---|---|---|
| 2.8.1、2.33.0 | 详情失败，36 帧通过 29 帧。缺少程序输出的原生类型，7 个失败帧的序号和事件名已保留。 | 详情和全部 36 帧通过。 |
| 3.42.1、3.55.1 | 详情和全部 36 帧通过。 | 详情和全部 36 帧通过。 |

四版 Python 均拒绝移除程序结果父调用 ID 的反例。两版 Node 的 TypeScript 5.9.3 消费者另有严格编译和同一响应回放。 [可编译示例](node-types/consumer.mts) · [类型与反例回执](node-types/node.json)真实处理、取消、恢复沿用同一源码的 L2 回执，本次模型启动为 0。 [受影响的业务路径](../serve-program-python-20261212/change-validation.json)

运行 `python3 -IB docs/evidence/serve-program-python-sdk-20261212/verify.py` 核验记录。复测入口为同目录 `observe.py --sdk-plan <包含四个 Python 和两个 Node 包路径的既有 SDK 清单> --output build/<新回执>.json`。
