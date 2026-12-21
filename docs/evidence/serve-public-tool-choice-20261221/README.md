# 直接选择 Shell 与补丁工具

[#1170](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1170) 的 L1 验收。基线 `f02e9b366bc699a56fe07c6368456b6a0dd5e428`。
[调用方式](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)适用于源码校验器。回退到基线时由服务确认工具选择，旧预检对直接选择 `local_shell` 有误拒绝。

## 保存的对照

* [76 个惰性请求](inputs.jsonl)按[样例生成器](cases.py)排序。三种工具各用显式选择和允许列表。区分缺失、重复、同名函数、目录更新与直接调用资格。没有发送命令、补丁或执行工具。
* [原生计划结果](native.txt)来自[已核验探针](../serve-native-computer-20261221/probe.cpp)，运行前比对[二进制摘要](../serve-native-computer-20261221/revised-probe-link.json)。每个请求依次记录生成、注册、输入计数与独立输入历史解析。前三项均接受 34 例、拒绝 42 例。第四项只解析输入，不能代替工具检查。
* [修订前](before.json.gz)和[修订后](after.json.gz)分别保存每个请求在十个本地入口的判定。两个常用校验器，加上创建和计数在普通及多代理、应用合同及打包合同的八种组合。每个入口原有 36 个误放行和 3 个误拒绝，修订后与原生计划一致。重复检查同一请求不增加场景数。跨字段与历史检查依赖 q4t 扩展，通用 JSON Schema 校验器仅检查结构。
* [六版 SDK 的声明](pinned.json)经[类型检查脚本](sdk_shapes.py)读取。创建与计数均能表示 `shell`、`apply_patch` 和 `allowed_tools`。三者与 `local_shell` 声明分开检查。直接选择 `local_shell` 是原生请求扩展，输出仍用必选的单项允许列表。这里只读固定版本类型文件，不作 SDK 在线调用结论。

## 离线复核

仓库根目录运行下列命令。第一条只检查已存对照。第二条要求使用含项目协议依赖的 Python，重新检查当前源码。若后续合同已变更，应在对应提交回放。

```bash
d=docs/evidence/serve-public-tool-choice-20261221
python3 -IB "$d/verify.py"
"$Q4T_SCHEMA_PYTHON" -IB "$d/replay.py" | cmp - <(gzip -dc "$d/after.json.gz")
```

生成合同测试另覆盖程序专用声明与更新、延迟函数、未知前缀、混合选择、200 与 201 条本地技能及输出合同。服务端负责加载缺失的历史和实际运行环境。未启动模型、服务或 SDK 会话，未替换设备和独立包。搜索工具另跟踪 [#1172](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1172)。
