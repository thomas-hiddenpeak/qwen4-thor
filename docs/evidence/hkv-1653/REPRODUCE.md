# #1653 复算与证据索引

[工程报告](README.md) · [本次设备回执](raw/device.json) · [源数据摘要](SHA256SUMS)

## 默认复算

在本研究分支根目录执行。无需模型、网络、服务或其他工作树。C++ 使用现有头文件和预算实现。Python 仅为本报告的离线提取与复算工具，不接入构建、部署、启动或恢复。不要用 Python 的 `-O` 关闭断言。

```bash
d=docs/evidence/hkv-1653
w=.q4t-work/hkv-1653
mkdir -p "$w"
(cd "$d" && sha256sum -c SHA256SUMS)
g++-14 -std=c++23 -Iinclude -O2 -Wall -Wextra -Werror \
  "$d/budget.cpp" src/runtime/memory_budget.cpp -o "$w/budget"
"$w/budget" > "$w/budget.csv"
cmp "$w/budget.csv" "$d/budget.csv"
python3 -B "$d/evaluate.py"
python3 -B "$d/check.py" -v
python3 -IB tools/ci/check_change.py --base 2585f800e --head HEAD
git diff --exit-code -- "$d"
```

`evaluate.py` 从冻结输入重建同目录派生表，不调用探针。仓库检查以独立分支的分叉点为基线，[验证回执](change-validation.json)绑定输入、脚本和结果。原图已附，可选用 Matplotlib 3.6.3 与 Noto Sans CJK 运行 `python3 -B "$d/plots.py"` 重画。不同字体或渲染器版本可能改变 PNG。图表数据在 CSV 中保留原始精度。

## 输入身份与可选源核对

- [两份选择](rows.json)来自 2026-10-14 的 `topk-verify-20261014`。目录 commit.txt 记录 `cdcdfbe7620c522532d964a923ad429ad93644ea`，binary.sha256 记录 `d4a223df6fffe31fcaeed3154d757d229d14ba8e8484fbab26c5d2f9e32509be`。当时测试钩子尚未提交，不能仅靠 commit 重建二进制。run 脚本指定序号 0、k3、单槽 208896、P=8192。两个文件分别为 53272 / 213064 B。位置、分数组数、有效长度和顺序保存在记录内，不包含 prompt 或 KV 内容。
- [提取器](replay.py)按小端 int32 读取四项头，随后读取全部 float32 分数与 int32 选择。核验整文件 SHA、有限分数、截断间距、512 组集合和带尾的顺序摘要。仓内紧凑记录按每组四个连续位置重建实际顺序。仅用仓内记录即可重算所有热窗和传输量。重新核验分数仍需原转储。
- [HTTP 摘录](raw/http.json)保留来源相对路径、文件摘要、历史指标和重叠请求的 token 数。9 月六档来自 `moe-residency-20260930/e2e-baseline-s0-1806-build`，另有当时的工作树补丁，身份以程序摘要为准。10 月取 `prefix-seed-20261028` phase-d 的 01-full-on、05-plain-on 与 phase-c 的 01-full-on、04-full-on。结果按原 HTTP 请求重新核对[仓内保护回执](../prefix-seed-20261028/protection-review.json)。未提交输入、回答、原始 token、密钥或主机绝对路径。

可选地指定已有归档的父目录，在隔离工作树中只读原始材料。以下命令会核对源数据和紧凑记录一致性。没有归档时跳过此段。

```bash
python3 -B "$d/replay.py" --verify-dumps "$ARCHIVE/topk-verify-20261014"
python3 -B "$d/history.py" --verify-archive "$ARCHIVE"
```

## 数据字典

| 文件 | 粒度与处理 |
|---|---|
| [http.csv](http.csv) | 每版本、模式和名义档三请求。每请求 decode=(输出−1)/(耗时−TTFT)，取算术均值。TTFT 与 TPOT 来自 EvalScope 汇总，ITL 和 TPOT 分位来自原 percentile 表。空白表示没有 MTP 直方图 |
| [d2.csv](d2.csv) | 每组事务分父阶段与三子阶段。只计 12 个目标层。假设已提交的单份前缀可被三个子请求安全共用，不留独立父副本 |
| [budget.cpp](budget.cpp) · [budget.csv](budget.csv) | 当前预算器分别用真实总量算是否缩容，用虚拟大上限取得原请求的未截断估计。只调用 CPU 计算函数，不申请所列内存。plain、k3、explicit、mixed 分别为关、开、开并指定同长槽、开并指定非等长槽。主 workspace=128 MiB+270240P，草稿=96 MiB+403048P+2048，限定这三个 P。复核 [2048](../serve-adaptive-profile-qualification-20261111/primary-model.log)、[4096](../main-reaudit-fixes-20261031/measurement/http/candidate-full/server.log)、[8192](../b1a-ab60-20261018/A-on/server.log) 的两工作区、forward、PLE 字节。只复核这些分项，历史额外功能与版本不同 |
| [capacity.csv](capacity.csv) | 总预算情景。D3 替换 target KV，额外计每槽 96 字节/token、尾页与进程共享 64 MiB，整 MiB 预算取整偏保守。实际服务需另验 |
| [prefill.csv](prefill.csv) | 每容量、P、热窗的扫描情景、写量、给定吞吐换算及激活。容量端点用于内存规划，不代表可提交等长 prompt 再生成 |
| [locality.csv](locality.csv) · [split.csv](split.csv) | 每原始位置、窗口、块大小、允许跨越空隙。额外钉最后未完成页。split 首部取 0、1024 token、预算的 1/8、1/4、1/2 或全部，其余留给最近页。无 miss 时放大留空 |
| [ssd.csv](ssd.csv) | 每种请求形状及 QD，整批 min/median/max 与按总字节、总操作数除以合计批时间的 MB/s、IOPS。读请求 p95/p99 用最近秩，p50 为中位数。不是批尾或服务尾 |
| [frontier.csv](frontier.csv) | 按原始位置计算非支配标记。以 10 月同名义档无 MTP 的平均 TPOT 加 12 倍单行批中位做串行情景，constant_shift 字段仅为历史 ITL 加固定延迟，不作统计预测。全驻留点读时为定义上的零新增 I/O |
| [sensitivity.csv](sensitivity.csv) | 200K，k3 暂按相同单行成本乘验证并集倍数，再除以平均提交数；未收回的预测错误也占带宽。情景按线性服务时间计算，未估计队列饱和后的排队 |
| [power.json](power.json) | 父盘 sectors × 512。VIN 微瓦转瓦，首批开始到末批结束按单调时钟梯形积分，包含批间空隙，准备写单列 |

## 本次小文件实验的重现条件

**以下是可选的板端 CPU 文件测量，默认复算不会重复执行。** 只在本机 NVMe 空闲、无在途验证且空间可用时运行。实际记录为 g++-14、Linux 6.8.12-1021-tegra、固定随机种子 1653。程序与请求计划摘要保存在 [device.json](raw/device.json)。未启动 GPU、模型、HTTP 或 profile。不要将它放进在线服务。

```bash
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror "$d/probe.cpp" -o "$w/probe"
python3 -B "$d/measure.py"
```

[驱动](measure.py)在独立忽略目录生成请求计划、创建新的时间戳回执。只读检查共享租约、恢复标记、相关进程、磁盘计数、文件系统和 VIN。空闲检查约半秒，剩余不足 2 GiB 时拒绝，执行中每约五次采样检查占用，超时或冲突只停止自己的探针。轮询无法排除更短干扰。**不持有或改写生产锁。** 未来涉及真实 GPU/HTTP 的阶段须另报负载，按仓库整阶段互斥要求执行。

[探针](probe.cpp)在工作目录的匿名稀疏文件按位置初始化实际会读的 4 KiB 页和独立的 16 MiB 随机区域。写入上限 40 MiB，关闭即回收。每页首字校验绝对偏移标记，另在离线反例中核对完整替代字节顺序。没有使用模型文件或实际 KV。独立实验使用内核 AIO，现有 PLE 是原生 io_uring，不能把这次系统调用开销赋给生产实现。首个随机档后续复用同一介质，顺序未做交叉平衡，7 轮实际形状则每轮洗牌。全程不清页缓存，未探测闪存真实物理布局或 NAND 写量。

- [bursts.csv](raw/bursts.csv)无表头。前 8 列依次为 case、从零起的轮次、QD、操作数、总字节、其中 KV 形状字节、开始 ns、结束 ns。其后是按提交序排列的逐操作提交至用户态收割 ns，同一收割批次共享时间戳。批时还含描述符准备和标记检查。
- case 由 `位置_窗口MiB_读单位KiB_允许空隙KiB` 构成；random 后缀是字节，proxy 1/2/3 代表先发模拟 PLE / 专家 / 两者。 [init.txt](raw/init.txt) 为准备写， [vin.csv](raw/vin.csv) 为单调时钟与整机输入微瓦。
- 若需分析新回执，在另一个证据副本中替换这四个测量文件，先保留原始测量和失败记录。校验脚本的固定结论断言针对本次冻结数据，不能据此要求未来噪声逐位相同。
