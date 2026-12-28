# 独立查询写入失联后的可用信息

[#1686](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1686) ·
[工具仓 #28](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/28) ·
[操作步骤](../../SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果) · A07、A08、A12、Q01 · L1

## 交付和限制

从[工具仓主线 `a3deb78f2`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/a3deb78f2f8267d0f9c20cf7c2f3610ecd827062)
可查询首次发送入口、丢失确认后的读取范围和 Responses 错误。
工具仓 [PR 检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/actions/runs/52218598065)和
[主线检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/actions/runs/52218712031)通过。
交付对象是工具仓源码。原有四包的归档、解压内容和既有调用方式均未改变。
只取查询工具时保留 `tools/recovery.py` 与同目录的 `recovery_index`。运行客户端时使用完整工具仓源码。

按方法、含查询参数的路径模板和 SDK 精确关联[业务与恢复索引](../serve-loss-read-index-20261222/sdk.csv)、
[错误记录](../serve-loss-read-index-20261222/errors.csv)和[单次建议](../serve-compute-selectors-20261221/guide.csv)。
这三份公开合同表与引擎 `f43b9b143` 逐字节相同。原始[恢复明细](../serve-loss-read-index-20261222/matrix.csv)
及需要历史夹具的 5 项压缩测试留在引擎仓。
方法声明沿用 rev794，设备登记为 rev798。未启动模型、切换设备包或重新验收真实账户。

* 231 个参考方法和 8 个扩展方法各对应 6 版 SDK。1,434 行中 882 行有恢复观测。
  对照 9,150 条明细复算各行计数、访问方式、操作、来源、结果与证据。
  其中 42 行 beta 对应 2,114 条观测。84 行 Responses 错误另按原键关联。
* 19 个纯单次发送方法计 114 行，另有 6 行 beta 删除。普通删除单独查表。
  120 行首次发送建议中只有 36 行关联当前状态读取，配对 GET 共 1,420 次。
  例如 beta 删除在 Node 6.34.0 上的 110 条 GET 观测中有 15 条涉及删除后的可见性。
  不据此判断原写入是否成功。上传和 ChatKit 的后续证据不改变旧声明。
* 公开浅克隆的完整导出与评审源码导出一致。十个独立反例分别更改声明版本、SDK、
  自动重试、写入确认、错误、首发入口、GET 选择器、配对数、重复行及缺行，均被拒绝。
  评审后另模拟刷新回执时混入顶层写入确认、版本号变成浮点数的两种情况。
  首版对照程序能接受这两种变体，现已分别拦截。原始导出未变。

## 客户端核验

[身份清单](identity.json)固定公开表、引擎来源、MIT 许可、13 个补齐的源文件与声明、
6 个共用读写文件、工具仓查询程序和四包清单。源文件以引擎对应 Git 对象为准。
对照原来的九组内存传输，探针从独立工具仓路径加载客户端。使用 Python SDK 2.8.1、
2.33.0、3.42.1、3.55.1 的同步与异步接口，以及 Node SDK 6.34.0、7.47.0。
按原脚本核对 SDK 版本及每个调用的完整记录。下表是回放记录数，与上面的恢复索引分别计数。

| 首次发送场景 | 方法与版本组合 | 与原件相同的记录 |
|---|---:|---:|
| [语音](../serve-audio-results-20261221/README.md) | 18 | 1,728 |
| [向量与审核](../serve-batch-results-wire-20261221/README.md) | 12 | 2,070 |
| [取消任务](../serve-cancel-direct-20261221/README.md) | 24 | 3,078 |
| [Completions](../serve-completions-result-20261221/README.md) | 6 | 1,260 |
| [计数和压缩](../serve-compute-selectors-20261221/README.md) | 24 | 2,520 |
| [Decisions](../serve-decision-results-20261221/README.md) | 6 | 756 |
| [删除](../serve-delete-direct-20261221/README.md) | 6 | 2,592 |
| [上传与会话](../serve-unconfirmed-direct-20261221/README.md) | 18 | 1,926 |
| [向量搜索](../serve-vector-search-direct-20261221/README.md) | 6 | 1,350 |
| 合计 | 120 | 17,280 |

工具仓 `01ed6be78` 的干净检出发现 171 项测试。其中 144 项通过，基础环境没有安装 SDK，
跳过的 27 项随各版 Python SDK 的 48 项直接客户端测试分别通过。Node 子测试 38 项通过。
两版 Node 分别以 TypeScript 5.9.3 严格检查九组类型用例。四套归档与原件逐字节一致。
复审提交 `c519dc271` 只补充中英文说明，与上述结果沿用同一份代码。

## 复核与回退

在引擎仓根目录执行 `python3 -ISB docs/evidence/serve-client-guide-20261228/verify.py`，
可用[公开导出](dump.json.gz)独立核对四份原表。[L1 回执](change-validation.json)绑定对应来源。
引擎构建、检查、部署和运行均无需工具仓。另核对实际工具仓时，指定已核实的同级检出。
下列命令同时核对客户端文件身份，以及导出是否与留存的 JSON 逐字节相同。

```bash
d=docs/evidence/serve-client-guide-20261228
t=../qwen4-thor-tools
mkdir -p .q4t-work
python3 -ISB "$t/tools/recovery.py" --dump > .q4t-work/client-guide.json
python3 -ISB "$d/verify.py" "$t" .q4t-work/client-guide.json
```

若出现来源或内容差异，保留原始未决操作和原客户端，核对[身份清单](identity.json)。
可回到工具仓 `665d1ea3a`，首次发送与失联核对沿用[原引擎入口](../../../tools/serve_audit/single_attempt_guide.py)。
未决操作保留原包、请求、操作键和断点，禁止借首发工具自动补写。
