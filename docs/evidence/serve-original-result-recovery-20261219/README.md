# 断线后按原记录核对会话追加

[#898](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/898) 和 [#900](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/900)
· A07、A08、A11、A12、Q01 · L1 ·
[使用方法](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)

在同名并行工具的续聊中，结果可能只有一个条目 ID，或省略了已存的 `call_id`。
旧客户端能检查 ID 和已明确提供的字段，却没有当初的目标和内容。
新客户端可在本地额外核对调用方保存的原函数、自定义工具和 MCP 审批记录。仅对提供的条目生效，
不会从同名调用猜测目标。原记录可信性和所有权由应用核实，服务端仍执行权限和键检查。

## [观察结果](observations.json.gz)

- [原生采集](native.py)校验 [#896 主机探针](../serve-projected-results-20261219/README.md)的摘要，
  在独立临时存储中调用原生会话创建和追加逻辑。两条同名调用对应版本文字和分段正文。
  明确目标、省略目标、空目标、显式引用、仅 ID、结果倒序共六次追加成功，逐项与原生已存页对照。
  另四次追加包含 MCP 同意与拒绝、函数和自定义工具。完整条目、显式引用、仅 ID 和混合输入的公开页一致。
  自定义调用保留 257 字节的历史目标，按原值查回。续聊输入仍有 256 字节限制。
  首次手工构造自定义调用带状态，原生在 `items[4].status` 返回 400。保留该反例，改用会话公开字段后通过。
  原生只采集公开页，未模拟丢包或发送查回请求。
- [变体](cases.py)在成功回执基础上交换或更改目标，改写文本、分段或状态，去掉目标、更改类型或重复使用目标。
  [Python](targets.py) 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步和异步，
  [Node](targets.mjs) 6.34.0、7.47.0 各跑异步。使用真实 SDK 和内存传输，
  核对路径和原查询串、原键、仅查回标记、正文、发送次数、重试配置及原记录不变。
- 旧包与新版不传原记录时 1,340 组判定一致。提供原记录后 100 次合法查回均通过，1,240 次异常均拒绝。
  其中 510 次是新增拒绝。并行函数组包括 100 次目标换绑和 60 次仅引用时的正文或状态冲突。
  混合工具组包括 350 次请求、审批、调用或结果冲突。每次仅发送一次带查询标记的 POST。
  另有 220 次无效本地参数均在发送前拒绝。没有网络连接、工具执行、模型启动或设备改动。
- [首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/899#pullrequestreview-6424205103)
  发现 Node 数组空位、两端孤立 Unicode 代理符可越过本地检查。修复后，零发送反例通过。
  [复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/899#pullrequestreview-6424302414)
  发现本地原结果与调用名称或类型冲突时仍会发送一次查询。改为发送前配对，新增 20 次零发送对照。
  针对性单测 Python 20 项、Node 10 项，另用 TypeScript 5.9.3 严格编译[调用示例和反例](types.mts)。
  [八文件读回](readback.json)仅 Python、Node 读取器及其类型声明变化。

## 复核与回退

```sh
d=docs/evidence/serve-original-result-recovery-20261219
python3 -IB "$d/verify.py"
```

复跑需将[已核验的两个独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)分别解入
独立工作目录 `$w/old` 和 `$w/new`，保留目录结构。`$w` 放在 `.q4t-work/` 下。
`$envs` 为六版 SDK 路径的 JSON 对象，以 `python-2.8.1` 等版本为键，值为 Python 解释器
或 Node 的 openai 包目录。以下从归档样本重放，也可用
`python3 -IB "$d/native.py" "$probe" > "$w/native.json"` 从同一探针重新取样。

```sh
python3 -IB -c 'import gzip,json,sys; print(json.dumps(json.load(gzip.open(sys.argv[1]))["samples"]))' "$d/observations.json.gz" > "$w/native.json"
python3 -IB "$d/run.py" "$envs" "$w"
python3 -IB "$d/verify.py" "$w"
cp "$d/types.mts" "$w/new/types.mts"
tsc --strict --noEmit --target es2022 --module nodenext --moduleResolution nodenext "$w/new/types.mts"
```

新版独立包 `f4366c62ec53` 不替换设备 rev794。回退用提交 `21d406c84a6f32e919127a97bb34feabd7133fd6`
的 `9e8691156593` 和相应应用代码，显式保留原目标并由应用逐条核对。旧版 Node 会忽略新选项，
旧版 Python 不接受该参数。使用发送前校验器时保留相同版本的完整源码。
