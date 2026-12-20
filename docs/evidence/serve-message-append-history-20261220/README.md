# 查回会话追加时区分旧回执与新写入

[#1047](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1047) · A01、A08、A12、Q01 · L1。
当原始消息和回执含有相同错误时，旧读取器可能误报成功。例如，消息阶段为整数或同时包含输入和回答分段。
[独立包](readback.json) `4215bc84acac` 在补齐公开字段或转换文本前，按只查合同核对原消息。
条目引用只允许 ID 和可选类型，按条目身份及可见字段核对。仅凭 ID 无法还原原始内容。

## 使用与回退

按[验包步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取本提交的八文件包。
[查回](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)使用同一租户、原键、查询路径与未经改写的正文。
保留原始角色、阶段的省略或空值、消息类型和分段。旧版非助手消息可能带有
`commentary` 或 `final_answer`。这些历史记录仍可查回，当前版本禁止按该形式新写。
协议错误时保留未决状态并核对原始资料，禁止自动重发。
退回 [`703b81f96ad5`](../serve-explicit-media-receipts-20261220/README.md) 或设备随包版本时，由应用另查消息形态和阶段。

## 证据

[89 批原生对照](../serve-history-phases-20261219/observations.json.gz)中，两版都接受 34 批，
仅旧版接受 19 批，仅新版接受 7 批，两版都拒绝 29 批。
[现行合同](contract.py)逐批核对普通追加和按键查回，分别接受 41 和 60 批。
用接受过的公开条目构造列表，对始终拒绝的输入则模拟一份带同样错误的成功回包。
重复 ID 已由旧读取器拒绝。
[跨版本回执](../serve-history-phases-20261219/lookup.json)沿用原提交内容与原键，
在本地固定的会话路径回放。另测三种引用、阶段替换及一批中混入错误消息。
[样本](cases.py)包含上一轮全部 162 条媒体与引用对照。

### 原格式的引用与 token 概率

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1048#pullrequestreview-6430364508)指出嵌套元组误拒和带额外字段的引用误收。
在 Python 原请求里，元组按 JSON 数组处理。回包仍须是标准 JSON。
另在复查[旧写入](../serve-history-text-metadata-20261217/README.md)时发现首版候选套用了后加的数值边界。
[保留的失败](first-trace.json.gz)按 10 个入口各复放 88 例，首版候选各误拒 38 条原键追加，误收 6 条引用。
该结果与前一独立包的对照分开计算。

[原生对照](upgrade.json.gz)使用同一[进程内探针](../serve-history-phases-20261219/probe.cpp)。
写侧在[主包构建库](../serve-combined-delivery-20261217/primary-linked.json)之前链接
`7f2f9540d` 的 `responses_input.cpp` 和 `responses_item_shape.cpp`，只复现旧元数据准入。
首次编译缺少私有头文件目录，补上原源码的 `src/server` 包含路径后成功。
读侧用[当前服务库](../serve-container-expiry-20261220/after-link.json)。编译前逐文件核对两套源码清单，
链接前核对库摘要。此处没有把整套旧版或 rev794 本身作为旧规则写入方。

- [26 条消息](../serve-history-text-metadata-20261217/cases.py)各走创建、追加隐藏概率和追加公开概率。
  原生对象进程重开后，78 次按原键查回与原写入结果相同，78 次换键和 78 次变更正文都返回 409。
  旧错误元数据的 72 次重新写入全被拒绝。测试目录内 236 个文件在查回和拒绝后逐件核对，摘要不变。
- [两份声明](contract.py)分别用标准与项目校验器核对这 78 个只查请求和响应。
  新写、续聊和条目引用沿用现有约束。标准 Schema 无法独立判断相对文本的偏移，5 种偏移错误仍由项目校验器或原生写入拒绝。
  旧输出仅可用于复核已提交的操作。只查的静态形态不能证明回执属于该正文，服务负责核对键、路径、身份和请求。
- [采集脚本](upgrade.py)接收构建目录和新的输出文件路径。构建目录提供 `early`、`current` 以及对应的 `*-link.json`。
  用各自的主机探针配方与 C++23、`-Wall -Wextra -Werror` 构建。仅在独立临时目录中创建测试状态，不使用网络或 GPU。

[新旧包对照](observed.json.gz)每个入口 351 例，四版 Python 各有同步与异步，两版 Node 各有异步。
3,510 对中纠正 400 次误收，保留 1,950 次成功与 1,160 次拒绝。
逐次核对单次请求、路径、正文、原键、`q4t_replay_only` 与原始请求不变。
生成器 5 项、读取器 Python 321 项和 Node 314 项通过。
SDK 使用内存传输。未写入用户会话或更换设备包。消息形态核对不证明引用指向的资料真实，也不验证 token 的预测质量。

从仓库根目录运行 `python3 -IB docs/evidence/serve-message-append-history-20261220/verify.py` 复核记录。
用项目合同解释器运行同目录 `contract.py` 可复核新写与只查的判定，需要保留对应 Git 历史。
要重新执行 SDK 对照，给验证器传入 `--sdk` 和版本映射 JSON 路径，以及 `--work` 和复核目录。
目录中提供验过的 `old.tar.gz`、`new.tar.gz` 和各自的 `old/`、`new/` 解包目录。
