# 分页接续后再交付动态函数调用

[#1265](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1265) · A01、A07、A08、A12、Q01 · L1。
基线 `b01ed818b6e5dc3c64503efc53e199609f2e3d7b`。只改读端，未加载模型、执行真实函数、写入服务端或更换设备包。

## 使用和回退

从[同一提交取得源码和八文件包](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。
[新包](readback.json)前缀为 `e4a1adb3accc`，只改 Python 流式读取器。
Node 的修正在[源码分页助手](pages.json)，单换独立包无法取得该项修复。
在途任务保留签发游标的读取器。退回[上版](../serve-sdk-history-numbers-20261222/README.md)及对应分页助手时，
按原始有效声明复核必填项、参数和回填，无法确定精度时暂停分派，保留原始记录和已确认位置。

例如，历史声明将函数改为接受 `score`，其下限为 `0.25` 且 `strict` 为空。
若原生能推断为严格模式，空对象不能交给应用。Python 从本地历史读出的 `Decimal` 曾使严格推断失效。
Node 解析更精细的下限 `0.25000000000000001` 会把它舍入成 `0.25`，因而可能放过越界参数。
现在 Node 在分页处拦截受影响的约束，仍可读取等值的 `25e-2`。外部代码已经舍入的值无法恢复。

## 逐项核对

在 Thor 上对比[原生声明探针](../serve-inherited-tool-projection-20261221/probe.cpp)的
[90 项结果](native.json.gz)。链接前核对了[1,159 个输入](../serve-compaction-agents-20261221/review-sources.json.gz)，
[本次链接](host-link.json)的引擎和 14 个库与[相应复审版本](../serve-compaction-agents-20261221/review-units-link.json)一致。
用[按需还原入口](../../DELIVERY_QUEUE_2026-12-12.md#按需还原旧实验)校验归档并临时取出三个静态库，链接后核实并清理这三个副本。

[场景](cases.py)覆盖原会话、前序响应、工具搜索、命名空间、空或省略的严格标记、明确严格与非严格、推断回退、上下界、倍数、常量和枚举。
使用专用的进程内传输，在真实 [Python](read.py) 同步和异步客户端四版与 [Node](read.mjs) 两版上各核对普通及 beta 各 262 组。
先读历史，再按原 ID 读取 JSON、流式终态、从序号 5 续读或在断流后查回。每组核对读取顺序、结果、终态标志与最后确认的序号。
成功指读取器可交付调用并构造回填。失败可发生在执行前，或发生在检查回填的阶段。

| 每版 5,240 组 | [旧版](old.json.gz) | [修订版](new.json.gz) |
|---|---:|---:|
| 完成交付与回填构造 | 3,192 | 2,088 |
| 调用参数不符 | 1,148 | 2,172 |
| 结果不符 | 900 | 884 |
| 历史约束会丢失精度 | 0 | 96 |

Python 修复 1,056 次缺少必填项仍交付的问题。Node 的 96 组均停在分页，其中旧版有 48 组完成交付（含 16 组下界冲突），
32 组到参数校验才停止，16 组到回填才停止。其余对照结果及位置未变。断流查回保留序号 1，末帧拒绝时保留序号 5。

## 首审后的历史兼容检查

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1266#pullrequestreview-6449911990)提出两处精度边界。
用[相同探针分开规划](nested.py)另 12 份声明，原生接受五份，拒绝六份重复枚举和一份旧式 `definitions`。
其中相邻小数、布尔值和整数、有效 `$defs` 引用均可用。原生拒绝的输入不计入以上 90 份有效声明。
[首版](nested-first.json)对旧数据中的嵌套小数按尾零区分，造成四次推断差异。
[修订版](nested-final.json)按数学值和类型递归比较，维持不能推断时的原字段检查。
Node 原先遗漏沿旧指针才可达的下限，现核对转义指针和数组项，循环可终止，无关字段仍可读取。
这两项只验证本地历史兼容。正式交付包复跑 5,240 组，与首版逐字节一致。

## 复核入口

在对应提交根目录执行以下检查。复核脚本还校验原生输入摘要、SDK 版本、检查点与两次交付的文件身份。

```bash
d=docs/evidence/serve-history-declarations-20261222
python3 -IB "$d/verify.py"
python3 -IB -m unittest tools.serve_responses.test_stream_client.ResponseCallTests.test_exact_history_numbers_keep_implicit_strict_arguments \
  tools.serve_responses.test_stream_client.ResponseCallTests.test_historical_nested_enums_compare_values_without_rounding
node --test --test-name-pattern='structured history distinguishes|history preserves exact function|history checks constraints reachable' tools/serve_responses/test_write_client.mjs
```

重新取样时，`cases.py` 接受探针路径及输出路径。按上表两次提交准备独立包及解包目录，
分别命名为 `old-q4t-chat-responses-handoff.tar.gz`、`new-q4t-chat-responses-handoff.tar.gz` 和 `old`、`new`。
把两版分页助手按仓库路径放入同级 `page-old` 和 `page-new`。在独立工作目录执行
`python3 -IB "$d/collect.py" "$sdk" "$root" "$side" "$out"`。
`sdk` 为[版本键](collect.py)到 Python 解释器或 Node SDK 目录的 JSON 映射，`root` 为准备目录，
`side` 取 `old` 或 `new`，`out` 写入新的压缩回执。保留先前证据。
