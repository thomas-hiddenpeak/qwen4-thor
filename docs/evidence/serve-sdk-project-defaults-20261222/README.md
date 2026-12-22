# Python SDK 写入和 Responses 恢复使用原项目

[A07、A08、A12、Q01、Q02 · #1354](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1354) ·
[使用与限制](../../SDK_METHOD_COMPATIBILITY.md#为一次写入或恢复保留原项目)。

## 交付与回退

[八文件包](readback.json)的 SHA-256 为
`31189308e7bf4975daee94d3c577dd801724e1179249db69866d04a760e68ca0`，只更新 Python 的 `stream_client`。
按[生成与复核](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取用。
完整源码另有 `write_client`、`eval_client`、Chat 历史和 Files，分别按提供的模块使用。
独立恢复读取器、写入助手和 Evals 允许分别交付，均只用已有 SDK 和系统能力。
Chat 及 Files 的 Python SDK 助手复用恢复读取器的检查，版本须配套。

需要回退时使用提交 `8c503a6fb676a4f7d0fd19cec342d2fc54989c47` 及
[八文件包](../serve-chat-history-project-20261222/README.md)
`c772d3528d2d30e0bc3e9cbd5abf9b5fb02bfc89320776c3d2eae4ab5989311b`。旧版按租户隔离 SDK、HTTP 客户端和进程环境，
保持地址和请求头不变。未决写入仍按原键、原请求和原租户处理。这个改动没有更新设备或验证真实账户。

## 请求对照

在本机项目独占租约内使用官方 Python SDK 2.8.1、2.33.0、3.42.1、3.55.1，
各跑同步和异步模拟传输。创建、删除、按键查回、按 ID 读取、续读和取消分别使用普通入口和带多代理头的 beta 入口。
另有已存写入和 Evals 回执查回。合计每种客户端 14 条路径。
逐次核对应用前缀、方法、原操作键、仅查回标志、beta、请求体、凭据来源和游标。无真实网络写入或模型启动。

* [基线 784 组](before.json.gz)有 392 组偏离。未设项目和组织、取密钥时修改原客户端默认头、修改共享 HTTP 头各 112 组。
  3.x 复制 SDK 时另有 56 组带入环境中的自定义头。
* [修复后 1,120 组](after.json.gz)含相同的 784 组，已无配置偏离。560 组到达预定的 404，112 组断线，112 组共享传输变化后停止。
  另加 336 组幂等键、重试计数和 beta 反例。3.x 的 168 组在发送前拒绝。2.x 没有带入环境默认头，168 组按原请求到达 404。
  每个 404 都是有意的传输观察点，不代表业务成功。
* 首版直接覆盖副本默认头，使[应用预检](../serve-sdk-operation-headers-20261221/late.py)原本应拒绝的
  [8 个反例被放行](initial-preflight.json)。修正后先检查复制期间新增的保留头，[8 个停止、4 个正常](final-preflight.json)。
* 702 项相关单元通过。四版 Python SDK 的[普通及 beta 实录和故障对照](../serve-sdk-beta-recovery-20261219/README.md)336 组、
  [工具续答](../serve-followup-project-20261222/README.md)288 组、
  [容器和 Files](../serve-page-project-20261222/README.md)200 组和
  [Chat 分页](../serve-chat-history-project-20261222/README.md)184 组逐条相同。
  八文件包隔离解压后重跑 720 组，单独取出 Evals 助手重跑 80 组。未变的 Node 文件复核摘要。

## 复核

仓库根目录运行 `python3 -IB docs/evidence/serve-sdk-project-defaults-20261222/verify.py` 可离线核对。
重新采集时把 [collect.py](collect.py) 放在项目租约驱动中，依次传入 SDK 路径表和不存在的 gzip 结果路径。
[regression.py](regression.py) 依次接收同一路径表和含 schema 校验依赖的 Python 解释器。
路径表以 `python-版本` 为键、安装对应 SDK 的解释器绝对路径为值。重放使用完整源码和既有业务实录。
