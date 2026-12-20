# 按原件核对会话中的工具搜索与补充声明

[#957](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/957) · L1 · [客户端用法](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)

独立客户端 `c4c7f2924e38c335bcd7e3344d2b1965b018ffd1305f067cdc0ddbab13464038` 支持 15 类原件。
回退到 [`ce0b23fbcf3ace03538a44409c5b592eed7e5739dca56e0511e529a472132334`](../serve-discovery-interruptions-20261220/README.md)
时只传原 12 类，另行核对工具发现与补充声明。[新旧包](readback.json)各八个文件，
只有 Responses 的 Python、Node 和 TypeScript 入口改变。rev794 保持原样。

## 判断依据

按 ID 追加后收到的回执只能说明哪个 ID 被引用。调用方可另存此前确认的同一所有者的会话公开记录，
查回时按 ID 逐字段比较。新覆盖 `additional_tools`、`tool_search_call` 与 `tool_search_output`。
沿用[会话存储](../../../src/server/conversation_state.cpp)规则，允许未完成的历史片段、可空的
`call_id` 和任意 JSON 参数。顶层函数的可空字段按公开原件保留，命名空间内的成员按原值核对。
拒绝非公开声明和非法 JSON 原件。原件留在本机，只有原请求和布尔查回标记交给 SDK。

## 证据与限制

[场景](cases.py)从[实机会话记录](../serve-conversation-public-shapes-20261218/native.json.gz)分别取保存条目、
按 ID 追加和按键查回的三个独立回包。样本为 9、10、19 号条目和 function。另构造省略引用类型、完整正文、
字段替换、原件损坏、嵌套声明和 20 条混合页。部分原件只能证明对应条目。查回不能授予执行权限。

Python 2.8.1、2.33.0、3.42.1、3.55.1 各含同步和异步，Node 6.34.0、7.47.0 各一个入口。
六版 SDK 按是否保留原件分别比较前后两包。内存传输核对方法、路径、操作键、正文与请求次数。
每个入口有 89 例。带原件时旧包全部在发送前拒绝。新包共 890 组，
150 组合法记录通过，430 组仅凭正文无法判断的冲突被拒绝，190 组正文可见的冲突仍被拒绝，
120 组损坏原件在本地被拒绝。不传原件时可比较的 770 组与旧包一致。
另用新包重放[前批原件](../serve-appended-actions-20261220/README.md)的两种模式，与原观测逐项比较。
按[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/958#pullrequestreview-6427293002)
补充 Node 本地反例，检查附加属性和缺失下标。这些值不能放入 JSON 回放文件，单独在读取器单测中验证。
未连接实际服务、追加数据或执行工具。

运行 `python3 -IB docs/evidence/serve-appended-discovery-20261220/verify.py` 核对[回放记录](observed.json.gz)。
重新回放可按[版本配置](../serve-discovery-interruptions-20261220/README.md#对照和复核)提供
`--directory` 与 `--sdk`。将 [types.mts](types.mts) 复制到新包解压根目录，
用 TypeScript 5.9.3 运行 `tsc --strict --noEmit --target es2022 --module nodenext --moduleResolution nodenext types.mts`。
[证据清单](change-validation.json)登记各项输入和产物。
