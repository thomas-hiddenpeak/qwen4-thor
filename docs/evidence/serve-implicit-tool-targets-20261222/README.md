# 在回填回执丢失后核对隐式函数目标

[A07、A08、A12、Q01 · #1322](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1322)
按 L1 核对独立客户端。使用方式见[省略调用 ID 时如何查回](../../SDK_METHOD_COMPATIBILITY.md#省略调用-id-时如何查回)。
[八文件独立包](readback.json) `0d3163fc5e1709e80749037aacbfa8ae03e9bc2eb6a153b0294b1fc9ef039061`，
回退 [#1321](../serve-original-tool-feedback-20261222/README.md)
`af225d09d68e0a76ca7fd5967da0f76b20fc70bf5dd48001acb184f56ac8fb7e`。
三处变化是 Python 和 Node 的 Responses 读取器及 TypeScript 声明。
旧版不能核对这些隐式目标。保留新版与原件，无法核对时暂停处理，不能补写字段重新发送。
rev794 主备未换包。模型启动 0 次。

## 合同和来源

[挂起集合](../../../src/server/tool_result_contracts.cpp)在每个提交位置取当时尚未回答的已完成函数。
直接调用和各个父程序分开，按提供的名称和命名空间筛选。独立保存的目标必须与唯一候选相同。
[原生存储](../../../src/server/responses_state.cpp)可先按已有条目恢复原值。
[会话页](../../../src/server/conversation_state.cpp)隐藏自定义工具状态，Responses 输入页保留它。
核对只操作副本，原路径、身份、键和授权仍由应用保管。

从[丢失回执记录](../serve-tool-followup-recovery-20261221/README.md)取项目版本查询、文档和视频结果，
派生缺省、空值、引用、逆序、歧义和换绑。程序和同名并行追加沿用合成样本。
从首次写入已结束的时点开始，不重做首发。普通及 beta 取版本号，追加路径查文档、视频、程序与并行结果。
混合自定义结果、异步确认和 MCP 混排另有两端单元测试。
可变会话续答的输入页来源由应用核对，[组合读取](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1326)另计。

## 结果

[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 各用同步和异步模式，
[Node](client.mjs) 6.34.0 和 7.47.0 各一种模式。旧包两端各拒绝 12 个合法样本。
新包[记录](observed.json.gz)共 470 项，80 次 GET，210 次带原键和 `q4t_replay_only` 的 POST。
传输限内存，不代表新服务实机写入。

| 结果 | 次数 | 核对内容 |
|---|---:|---|
| 结构化答案 | 120 | GET 或原键取回 `publication_revision=794` |
| 追加回执 | 60 | 调用目标、原始结果和提交顺序 |
| 本地中止 | 180 | 目标、执行值或继承历史不符，或误传本地字段，未发请求 |
| 绑定冲突 | 60 | 目标不同、条目 ID 已占用或在当时有多个候选 |
| 回包异常 | 50 | 父对象错误或已存条目被换绑 |

首次对照停在旧文档样本缺少 `reasoning.context`。沿用[完整回显](../serve-original-tool-feedback-20261222/feedback.py)
后核对。中途包 `0836952fc908` 在两端把续答页当会话页校验，
误拒带媒体的函数结果与自定义结果。新增同一路径的反例后按目标分别核对，重验本组并保留旧包。
两版 Node 均以 TypeScript 5.9.3 验证[返回类型及四个反例](types.mts)。

## 独立评审修订

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1327#pullrequestreview-6458787596)
的 `499915bf3d43` 未交付。原请求只有指令时，Python 曾误删继承输入，接受有歧义的结果。
两端都可能复用历史条目 ID，或把展开到顶层的本地字段带入查回。单元复现后分别修订。
保留首次 380 项，新增两种继承状态的 20 项、一组历史 ID 冲突的 10 项，以及
绕开本地核对直接调用恢复入口的 60 项。后 60 项均在传输前停止。
条目 ID 独立于调用 ID，合法同名用例保留。

本地复审还发现 `7b6441bfe088` 在两端把 `instructions: null` 和省略 `input`
当作新请求。原响应有上一轮而本地没有父对象时可能漏判。两端均已复现。改用原有新请求判定，
缺失字段、显式空值和带真实继承的纯指令请求均有针对性回归。重采 470 项，与上次的操作和结果一致。
声明和类型用例未变，沿用上次两版 Node 的验证。

## 复核

从仓库根目录运行 `python3 -IB docs/evidence/serve-implicit-tool-targets-20261222/verify.py`。
[校验器](verify.py)重建输入，核对版本、操作、目标和结果。输入及产物见[检查记录](change-validation.json)。
重新采集时在独立目录的 `old` 和 `new` 中分别解包，在同一项目租约内为脚本追加 SDK 路径表和独立目录。
表的键为版本名，值为 Python 解释器或 Node 包目录。类型检查在与 `new` 同级的临时目录放置
`types.mts`，让 `node_modules/openai` 指向相应版本，使用
`tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts`。
