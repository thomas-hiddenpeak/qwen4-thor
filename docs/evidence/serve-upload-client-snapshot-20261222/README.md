# 上传核对和 Batch 下载沿用同一份客户端配置

[A09、A12、Q01 · #1345](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1345)
· [调用和恢复](../../SDK_METHOD_COMPATIBILITY.md#多步核对文件时固定客户端配置)
· [文件清单](readback.json) · [变更回执](change-validation.json)

## 发生了什么

[修复前](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/ff17d5207cb5eb47dadc1fdb8709bc9c506aedd8)，
应用在多步读之间改变配置后，后续请求可能使用新的入口、项目、组织、静态密钥或默认请求头。
即使新入口返回相同字节，摘要一致也不能证明请求发往同一项目。
[修复提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/796a30d9e019d4da4cb90f02bd7b549cafab0932)
在一次操作中复用私有 SDK 配置，每个请求各自限制重试与重定向。
保留动态凭据提供方，调用方须确保提供方始终代表原租户。传输与钩子仍由应用控制。
此处只验证更改 SDK 配置及 Python 共享 HTTP 默认头，不推断任意外部传输或凭据来源都安全。

## L1 对照

四版 Python 各做同步和异步，两版 Node 各做一次。复用[上传原件](../serve-upload-completion-20261221/README.md)
和[混合批次](../serve-batch-download-20261221/README.md)，包括原始 9,103 字节、两行 200 和 502 的结果，
按原始请求头、路径、路径前缀、原键、查回标记、上传和文件标识、长度、摘要及行内容核对。
所有 SDK 传输均在本地内存完成。没有发送真实业务请求、执行写入、加载模型或更换设备版本。

| 场景 | 组数 | 原实现 | 当前 |
|---|---:|---|---|
| 配置未变 | 20 | 原入口 | 原入口 |
| 单项、组合、动态密钥、两文件之间变更 | 140 | 后续请求配置改变 | 沿用原设置，动态密钥逐次获取 |
| Python 传输默认头变化 | 16 | 新头进入后续请求 | 第一次响应后停止 |

[原始轨迹](before.json.gz)共 646 个请求，[修复后](after.json.gz)共 606 个。轨迹只记录凭据是否符合预期。
[复核脚本](verify.py)逐条推导预期，另以原驱动复跑上传 160 组和 Batch 140 组，保持原结果，
包括未完成、过期、断线、摘要错配和第二个文件出错。四套单元测试 239 项。
Python 和 Node 探针见 [probe.py](probe.py) 与 [probe.mjs](probe.mjs)。

### 补验构造副本时的环境默认项

[独立初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1348#pullrequestreview-6461938984)后，
在[第一版候选](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/44817031a14f9f0ad3752fa15ef2c43318f5de7f)
的 SDK 子进程中，分别在查回上传、读取批次和读取首个文件后设置原先不存在的
`OPENAI_PROJECT_ID`、`OPENAI_ORG_ID` 和 `OPENAI_CUSTOM_HEADERS`。
四版 Python 均能引入新项目和组织，Python 3 与 Node 7 还会加入新头，Node 6 沿用原值。
[补验原始记录](environment-before.json.gz)有 27/30 组改变。
[修复后](environment-after.json.gz)全部 30 组保持未设置，重复的 16 组传输头变化仍停止。
此项仅在各自独立的测试进程内设置合成值，未改变服务进程或实际账户。

## 完整源码与独立包

上传核对可从完整源码或[工具续答独立包](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包)的
`write_client` 使用。`q4t-responses-tool-followup.tar.gz` 的 SHA-256 为
`a4ea2735d26ef03a5b8129703be29ed4ab015a57ed4d034b32ee13a5d94b68fd`。相比[前版](../serve-followup-client-20261222/README.md)，
仅两个语言的 `write_client` 实现变动。解包到独立空目录后，用[独立包复核](package.py)
重放上传 160 组和续答 1,760 组，按原键 1,140 组、已知 ID 620 组均与原记录相同。
Batch 的完整结果核对依赖同版检出的 `batch_results` 和 Chat 等模块，十文件包未包含这些依赖。
八文件客户端未变。rev794 没有上传创建查回能力，升级客户端不能单独启用该功能。

离线用 `python3 -IB docs/evidence/serve-upload-client-snapshot-20261222/verify.py`。
在项目独占租约内用绝对路径指定六版 SDK 配置表作为末尾参数，可重新采集当前源码对照。
同一租约内给 `package.py` 依次传入新归档和配置表，核验归档后读取。原件从仓库加载，客户端从解包目录加载。

回退时保留原件与最后确认的位置。在包含完整历史的可信检出运行
`python3 -IB tools/ci/client_handoff.py --source-commit ff17d5207cb5eb47dadc1fdb8709bc9c506aedd8 --tool-followup --build`，
将 `--build` 换成 `--check` 和归档路径可验前版实物。回退后给每个操作隔离客户端配置，核对期间不得变更。
