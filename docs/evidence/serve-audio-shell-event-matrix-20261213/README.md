# Responses 音频与托管 shell 的 SDK 事件矩阵

在已核验的 49 种原始事件基础上，六版 SDK 的表格新增 4 种音频／转录事件与 2 种托管 shell 输出事件。354 行中更新了 36 行，已有 MCP 拒绝和三种 shell 命令事件的记录全部沿用。剩余 4 行事件类型属于图像生成，每种各有 6 个 SDK 组合等待真实回包。 [完整 CSV](matrix.csv) · [上版矩阵](../serve-stored-tool-wire-20261212/matrix.csv)

音频使用 Thor 持久记录的 24 帧，重组得到的 PCM 字节摘要和转录与当时六个客户端分别对齐。shell 使用 Thor 的 31 帧实时流，三段 stdout/stderr 和结束事件与先前各版本的接收记录逐字段一致。两份业务的 12 份原 SDK 回执直接复用。 [音频原件](../serve-responses-audio-20261212/wire.json.gz) · [shell 原件](../serve-hosted-shell-output-20261212/wire.json.gz)

补查默认 SDK 的具体类型与完整传输字段使用 12 次本机 HTTP 回放，共读取 330 帧，新增 GPU 启动 0 次。四版 Python 都以声明的事件类型读取四种音频事件。Python 2.8.1 和 2.33.0 以回退类型读取两种 shell 输出，字段均保留，项目的 `CompatibleStreamEvent` 可用于类型分派。Python 3.42.1 和 3.55.1 已有原生类型，两版 Node 均收到原始 JS 对象。 [逐版结果](summary.json) · [原始客户端观察](stock-events.json.xz)

从仓库根目录执行 `python3 -IB docs/evidence/serve-audio-shell-event-matrix-20261213/verify.py` 可离线重建表格。提供 `--sdk-plan` 可用相同六版客户端重放这两条流。
