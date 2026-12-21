# 保存注册提示的工具设置

[#1135](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1135) · 2026-12-21 · A01、A07、A12、Q01 · L1

[用户说明](../../SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) · [回执](change-validation.json) · [文件清单](readback.json) · [原包](old.json.gz) · [候选](new.json.gz) · [单测](units.json)

## 适用条件

注册提示可以决定客户端省略的选项。原版在进程内比较回显值，保存再恢复游标后丢失这组约束。
新包只在观察到相关设置后使用 `q4t_rc2`，记录选择器摘要、并行开关、次数上限和由模板提供的格式类型。
区分上限未出现、显式空和正整数。只保存观察到的值，不能从摘要恢复原文、授予执行权限或取代本地校验。
数字位置和 `q4t_rc1` 缺少这些信息。仍需单独留存可信原请求、执行记录和首个快照，
核对模型、创建时间、父响应及会话，必要时[按原 ID 复核事件](../serve-stored-tool-order-20261221/README.md)。

每项进行中的任务留存原签发包、作用域和可信 ID。只给新任务切换读端。
前一包 `c1900b55043a` 不能读取新格式。回退后这些任务继续用 `f1ea1a6752fd` 或先暂停，不能剥掉字段、降为数字位置、重复创建或擅自执行工具。
设备包、服务端状态和密钥不变。

## L1 对照

在 Thor 上从[项目查询](../serve-prompts-business-20261110/background-tool.request.json)中只取创建请求体，配合[原流](../serve-prompts-business-20261110/background-replay.wire)
前 3 帧。另有上限为 2、空和 2147483647 的短流。Python 2.8.1、2.33.0、3.42.1、3.55.1 各同步和异步，Node 6.34.0、7.47.0 各异步。
两端使用另一语言生成的检查点。每项用内存传输检查一次普通或 beta GET，核对 ID、查询参数、无重试、无请求体。
没有真实网络、工具调用、模型启动或设备发行。

| 每个版本的独立包 | 续读 | 断流查回 | 显式完整回放 |
|---|---:|---:|---:|
| 设置不变，两包均交付 | 80 | 80 | 80 |
| 分别改动四项之一，原包交付，新包拒绝 | 320 | 320 | 320 |

项目流贡献 300 组。只有成功续读会确认 SSE 终态，查回和完整回放保留原游标。
冲突后所有原检查点仍逐字节相同。以上是对[恢复矩阵](../serve-stored-tool-order-20261221/matrix.csv)内现有操作的补充，
不增加方法或改变写入恢复承诺。另有 11 组双向检查点样本，其中 10 组改用新格式，
未观察到设置的 1 组字节不变。新包可读本次对照的 11 个旧令牌，不表示能还原未存的选项或兼容更早的请求摘要。

## 独立评审后补验

[首轮](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1136#pullrequestreview-6434240285)指出两个问题。
[首版](review-first.json.gz)接受项目终态的空文本设置、缺失的已知格式、空格式和未知类型。
[修订版](review-new.json.gz)在 300 次读取中拒绝 240 次，保留 60 次有效结果。冲突时未越过第 2 帧。
第一次修复还误拒了尚未见到格式的等待快照，现有单测拦下。修正后仅要求已确认的格式在原生快照中保留。
Node 本地可选属性值为 `undefined` 时按省略处理，单字段和带并行开关的检查点均可正常恢复。两端 743 项单测通过。
原 1,200 组对照的签发结果与六版 SDK 读回无变化。

## 复核

从仓库根执行。直接检查固化结果只需第一组命令。复跑前将两份已核实的独立包解至 `$old` 和 `$new`，
各自下含 `tools/serve_responses`。用本地 JSON `$sdk` 把 `python-版本` 映射到解释器，
把 `node-版本` 映射到 openai 包目录。驱动只使用测试夹具。

```bash
d=docs/evidence/serve-prompt-checkpoint-20261221
python3 -IB "$d/verify.py"
```

```bash
out=.q4t-work/prompt-checkpoint-repeat
mkdir -p "$out"
python3 -IB "$d/run.py" "$old" "$sdk" "$out/old-sdk.json"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/new-sdk.json" "$old"
# $first 指向首轮 6e03bca9c 的独立包解包目录或等价源码树
python3 -IB "$d/run.py" "$first" "$sdk" "$out/review-first.json"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/review-new.json"
python3 -IB "$d/verify.py" "$out"
python3 -B -m unittest tools.serve_responses.test_stream_client
node --test tools/serve_responses/test_stream_client.mjs
```
