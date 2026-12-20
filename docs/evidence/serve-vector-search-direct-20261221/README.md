# 首次搜索向量库

2026-12-21 · [#1113](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1113) · A08、A12、Q01 · L1 · [调用说明](../../SDK_METHOD_COMPATIBILITY.md#首次搜索向量库)

完整源码中的 Python 同步、异步和 Node 入口绑定原库路径和请求正文，只发一次 POST。
按原查询、筛选条件、命中上限、分数下限和排序检查终页。允许空结果、同文件多段和显式改写。
回包没有原库标识。客户端无法仅据它断定库归属、改写等价、相关性或命中全集。
断线后保留未知。查活动时间不能还原结果，重复搜索可能延长保留期。

## 实际检查

[原始搜索记录](../serve-vector-file-filters-20261130/capacity.json)提供三份项目查询。
[用例](cases.py)保留命中及空结果等合法响应，另改查询、文件属性、排序、阈值、正文和 HTTP 条件。
四版 Python 的同步与异步、两版 Node，按支持的密钥与工作负载认证组合共 18 组，每组 75 项。
[内存传输观测](observed.json.gz)共 1,350 项。交付 180 页，拒绝 900 份冲突回包，126 次在发送前中止，
18 次断线，另有 126 次 307、308、401、404、409、429 和 503。各组均未自动补发、跳转或分页。
本轮未请求运行中服务，未启动模型，未更新设备。

[单次发送表](guide.csv)补齐六行。其余 114 行与[上一版](../serve-unconfirmed-direct-20261221/guide.csv)一致。
120 个组合保留原断线条件。1,080 条抽核为各方法的历史样本，不能与上述观测相加。
[解析入口](imports.json)按实装 SDK 版本加载，Python 绑定同步和异步形参，Node 核实具名导出可调用。
116 个组合通过助手直接发起，四个 Node 压缩组合先保护发送再读取结果。
另通过 39 项 Python、17 项 Node 检查及 [TypeScript 严格类型检查](types.mts)。
[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1114#pullrequestreview-6433017499)发现大整数舍入和计费边界。
Python 按整数核对，Node 拒绝超出安全范围的整数。筛选条件按发送时的数字长度计费。
可见结果按片段摘要、查询、正文、文件与属性核对进入语料和排序所需的最低字节数。未返回的语料只能由服务端核实。

在本提交根目录执行以下命令。第二行另需本机 JSON，键为表中的六个 SDK 标识，值为 Python 解释器或 Node 包目录的绝对路径。

```bash
d=docs/evidence/serve-vector-search-direct-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS"
tsc --strict --module nodenext --target es2022 --noEmit "$d/types.mts"
```

## 取包与回退

[八文件包](readback.json) SHA-256 为 `8f95429f921c966af4608c61fdf1b36a3dde882bdd2ba90b8f54c47c6c979927`。
按[取包和验包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核实原件。仅更新两种语言的原文读取器和类型。
发送助手及指引需要完整源码。回退到 `cee77eb21` 和[上一独立包](../serve-prompt-tool-dispatch-20261221/README.md)
时保留原始请求与回包，手动核对，继续禁用自动重试和分页。已发出的搜索不能再次交给首次入口。
