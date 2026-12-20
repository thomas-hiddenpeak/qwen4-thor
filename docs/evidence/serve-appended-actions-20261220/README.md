# 会话追加查回中的命令与补丁原件

[#953](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/953) · A01、A07、A08、A12、Q01 · L1 · [调用方式](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)

## 交付和回退

[八文件独立包](readback.json) `abf5ea204622a2b14705394a49051d7e8b34c01997d2088c2478aff157c50bc9`
更新 Python、Node 的 Responses 读取器与 TypeScript 声明。可按[手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)生成核对。
回退至 `8b83d095098bcb1018d17e10c6913ad7ade67076adf4d5fc197dffd0be77c0fd`
和上一版应用时，保留原件并由应用在本地核对这六类记录。旧包直接传新原件会报协议错误。
设备 rev794 及其内置客户端未替换。

[原生会话投影](../../../src/server/conversation_state.cpp)会给缺少调用 ID 的本地命令结果补入条目 ID。
原件应取自早先确认的公开记录。有已存 ID 时也可能恢复其他原调用 ID。
[输入默认值](../../../src/server/responses_state.cpp)补齐 shell 状态和可空字段，
不会将补丁结果省略的文本改成空字符串。这次沿用公开视图，不把归档片段视作正在运行的执行历史。

## 证据

[样本构造](cases.py)从[原生记录](../serve-conversation-public-shapes-20261218/native.json.gz)取出八组命令、补丁和本地命令调用或结果。
每组先比对原件写入、显式引用追加、同键只查回执的三份响应。保留实际显式引用请求的路径、键和正文。
仅 ID、完整正文、混合页和变异均为离线构造。混合页复用[原六类](../serve-original-result-recovery-20261219/README.md)，同页共 14 条。
SDK 只访问内存传输，不执行回包中的任何操作。未启动网络服务、模型或真实持久化恢复。

[六版观察](observed.json.gz)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步以及 Node 6.34.0、7.47.0。
两端核对请求目标、操作键、禁重试、一次查回标记、原件未加入请求及调用方输入未变。

| 同一批案例 | 不带原件，两版一致 | 带原件，旧包 | 带原件，新包 |
|---|---|---|---|
| 正常记录 250 组 | 接受 | 发送前拒绝 | 接受 |
| 仅凭原请求无法区分的冲突 770 组 | 接受 | 发送前拒绝 | 查回后拒绝 |
| 原正文已能证明的冲突 340 组 | 查回后拒绝 | 发送前拒绝 | 查回后拒绝 |
| 损坏的本地记录 240 组 | 不适用 | 发送前拒绝 | 发送前拒绝 |

带原件共 1,600 组，新旧包直接对比修正 250 组合法记录。770 组是新版带原件相对不带原件新增的识别能力。
不带原件的 1,360 组没有行为变化。调用方应另行保存可靠的原始投影。
新包另复核原六类的带原件和不带原件结果，均与原归档相同。单测覆盖非法环境键、非 JSON 值和嵌套原件。
TypeScript 5.9.3 严格编译[正反例](types.mts)及[原调用示例](../serve-original-result-recovery-20261219/types.mts)。

## 离线复核

在对应提交的根目录运行 `python3 -IB docs/evidence/serve-appended-actions-20261220/verify.py` 核对归档。
如需重放，按[原环境说明](../serve-original-result-recovery-20261219/README.md)设置 `envs`、`w`，
`w/old` 及 `w/new` 分别放解开的回退包和新包。版本文件中的路径指向各版 Python 解释器或 Node 的 openai 包目录。

```sh
d=docs/evidence/serve-appended-actions-20261220
python3 -IB "$d/verify.py" --sdk "$envs" --directory "$w"
cp "$d/types.mts" "$w/new/actions.mts"
cp docs/evidence/serve-original-result-recovery-20261219/types.mts "$w/new/prior.mts"
tsc --strict --noEmit --target es2022 --module nodenext --moduleResolution nodenext "$w/new/actions.mts" "$w/new/prior.mts"
```
