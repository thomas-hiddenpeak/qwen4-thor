# Responses 初始声明、旧会话和延迟发现

[#1131](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1131) · A07、A08、A12、Q01 · 2026-12-21 · L1

## 使用与回退

[客户端手册](../../SDK_METHOD_COMPATIBILITY.md#responses-向业务交付工具参数)
· [独立包八文件清单](readback.json)
· [验收回执](change-validation.json)

主线源码及独立包 `65bdfb02a7709430b9dfd8436d75143e0f23e7ef678d6a7356a6263811dd2d49` 包含两个 Responses 读取器的修正。
既有操作保留原包、游标、已执行的调用和原始请求。回退包 `d9fef1cfb2445ca312aeeafa2cdb1808a0362f5aff92bc317a0892270d8ea42f`
及 rev794 随包版本需要业务在派发前自行核对省略严格标记的初始声明与发现结果。
本次未改变服务、工具执行、存储、权限或设备登记。

## 同一个函数名对应哪份声明

[原生准备](probe.cpp)分别读取初始目录、按已解引用的历史合并后的可用工具和服务器发现结果。
可见的 `tools` 应匹配初始目录。可信历史可将同名查询从输入路径、返回字符串改为输入行号、返回整数。
该替换只影响后续调用及回填。回包里出现的声明不能成为本地授权。
[输入](cases.py)同时覆盖非严格、显式严格、隐式严格、缺省、空值、嵌套数组、引用与不能推断严格的声明。
仅隐式生成的必填字段列表允许按属性集合核对，显式列表和其他数组仍保留顺序。

在 Thor 主机上核对[已有来源](../serve-mcp-mixed-resume-20261221/sources.json.gz)中的 1,157 项摘要及
[本次链接](host-link.json)的 14 个库。复用现有构建，仅编译 CPU 对照程序。
[168 条可用规划](native.json.gz)含初始目录 24 条、上轮响应、对话、命名空间或搜索替换 96 条、延迟发现 48 条，普通与 beta 各半。
最初的一个历史用例使用了布尔值作为注释，原生拒绝该输入，见[保留的拒绝](rejected.json)。另以有效的嵌套开放对象覆盖回退。
首次读取夹具遗漏完整响应的用量，被现有检查拒绝，补齐计数后所有有效输入均可进入读取与回填对照。

## 实际结果

[前版](previous.json.gz)与[本版](verified.json.gz)分别从隔离目录加载。
两种语言每包各检查 1,284 组，逐组独立检查工具认领与回填，共 5,136 次。
下表按每种语言的回填判定计。期望允许 258 组，拒绝 1,026 组。

| 每种语言 | 原允许中错误放行 | 原拒绝中误拒 | 修正后差异 |
|---|---:|---:|---:|
| 初始严格标记被更改 | 112 | 0 | 0 |
| 发现结果的严格标记更改或缺失 | 44 | 0 | 0 |
| 发现结果的描述被替换 | 48 | 0 | 0 |
| 隐式必填列表的顺序变化 | 0 | 20 | 0 |

另用 [Python SDK](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步及
[Node SDK](read.mjs) 6.34.0、7.47.0 异步，分别按 ID 读 JSON、完整流、只剩终态的续流和清洁断流查回。
仅使用内存传输和 GET，未访问在线服务。历史快照只传给读取器。

| 每包 3,600 次 | 前版 | 本版 |
|---|---:|---:|
| 合法读取和回填 | 560 | 800 |
| 误拒合法结果 | 240 | 0 |
| 错误放行 | 880 | 0 |
| 按预期拒绝 | 1,920 | 2,800 |

首批 2,080 次是表中子集。初始声明冲突在首帧即失败，发现或函数参数冲突不会确认终态。
合法响应之后的错误工具结果在构建回填时拒绝，保留先前已确认的游标。
[单元结果](units.json)含 Python 369 项和 Node 359 项。两个读取器还重放了[项目资料查询](../serve-prompts-business-20261110/background-replay.wire)并注入严格标记变化。
回放不能证明实际历史来源、工具权限和模型质量。错过托管完成事件后的顺序问题仍见[逐截点边界](../serve-constrained-function-arguments-20261221/README.md#连续续流的全部截点)。

## 离线复核

在仓库根目录执行第一条检查命令即可核对回执。重新回放时，`root` 取校验过的独立包解压目录，`sdk` 取本机六版 SDK 路径映射，
键为 `python-版本` 或 `node-版本`，值为对应 Python 解释器或 Node 的 openai 包目录。

```bash
d=docs/evidence/serve-inherited-tool-projection-20261221
python3 -IB "$d/verify.py"
out=$(mktemp -d .q4t-work/catalog-check.XXXXXX)
gzip -dc "$d/native.json.gz" > "$out/plans.json"
python3 -IB "$d/direct.py" "$root" "$out/plans.json" "$out/direct.json"
python3 -IB "$d/run.py" "$root" "$sdk" "$out/plans.json" "$out/sdk.json"
```
