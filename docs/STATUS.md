# 当前状态（2027-01-01）

## 当前实际默认

本机已登记 **默认 rev800**，使用只读 NVIDIA 标准 NVFP4 权重。[rev800 发行回执](evidence/nvfp4-device-20261229/issued.json)
停机登记核对了 13 份客户与恢复状态。随后从实际安装入口启动 1 次，未认证访问返回 401，
已认证 Chat 返回 200 和 `42`。已核对用量封账、进程和端口，最终意图为 `STOPPED`。

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `125b5fa6fcca2a21431ab872d397e8fb27696a1643fc94303e4953a10ddacb1d` |
| 回退服务包清单 | `71481a5b1d0abbcbed9e8b6542ca31d15579aa48486ee5c404d0d0227ca1b87b` |
| 默认引擎 | `89874d321e49076e552ef8e1b53291365b983418eaf7fab52ab34ff19c1bf19c` |

使用核准的 v30 包内 `bin/q4t service`。管理器、引擎、恢复资格与模型部署记录分别核验。
[设备交接及回退](evidence/nvfp4-device-20261229/README.md) · [管理入口](SERVE_ACCESS.md#rev800-托管操作) · [主备验收](evidence/nvfp4-managed-20261229/README.md)。
本批主备之间可以按登记周期恢复。保留 [rev798](evidence/native-device-20261228/README.md)
和 rev796 的旧程序、核准与历史。旧 SSD-Stream 权重已移除，这两版在本机均不能启动。
[公开独立版 v0.1.0](releases/v0.1.0.md)与[预览版](releases/serve-rev796-preview.1.md)未更新。
[24 小时长稳](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)实跑 **0 小时**，
v1 候选由用户另定。原 rev798 计划只供追溯。
[冷启动维护](SERVE_COLD_START_2026-11-12.md#当前设备与维护入口)继续暂缓。

此前 231 个方法的范围核对中，219 个声明了预期成功状态，其中 217 个完全一致。
这组计数沿用前次接口声明，本次按变更影响验证。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。真实 24 小时运行由用户安排。

## Qwen4-35B-A3B NVFP4 源码适配

[两组输入行共用重算权重](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8266331095)
仅作隔离研究。保持原有筛查判据和逐通道重算。先验证无投机首词与普通解码。
当前没有新的性能结论，主线和设备维持原实现。

[有序投影相邻输出复用](evidence/qwen4-35b-operand-order-20270101/README.md)
按预定门槛停止。六条普通 HTTP 请求均关闭 MTP，输出逐步一致。
相对同调度先导，1K 冷首词缩短 1.98%，4K 冷首词增加 36.18%。
4K 前缀保存与预填重叠，未扣除等待，也无法从本次计时推断单个内核的耗时。
主线保留下方已验收的严格实现。下一步优先减少真实运算或权重读取。

[有序解码与共享前缀分段写入](evidence/qwen4-35b-ordered-prefix-20270101/README.md)
使用同一只读 RadixArk 权重。五档双方预填上限均为 4096，普通解码中位提高 2.78%～3.15%，
15 条请求整段均缩短。8 次前缀命中首词等待增加约 10～133 毫秒。11 条检索均正确。
自然文本 1K、4K、16K 首词分别为 0.892、3.505、14.363 秒，
解码为 37.390、36.810、36.375 词元/秒，整段为 7.712、10.432、21.374 秒。
与同机无投机 vLLM 相比，九项均未追平。首词仍为参考的 3.59～3.76 倍。
16K 还需缩短 10.541 秒首词等待，
每个普通解码步还需减少 3.935 毫秒。
下一步先减少预填投影和单步权重读取开销，MTP 不计入目标。
本轮通过 L2，改进仅限源码。设备登记和发行版保持不变。
[实测程序和回退身份](evidence/qwen4-35b-ordered-prefix-20270101/README.md#程序复核与回退)分列了先导、五档和自然文本的对照来源。

[35B 无投机输出投影试验](evidence/qwen4-35b-screen-outputs-20270101/README.md)
相对上次输入投影研究版，1K、4K 冷首词变慢 5.64% 和 5.36%，先导未过。
固定 4K 的 150 个矩阵逐位一致，新增输出投影仍需重算 21.19%。
按计划停止，未扩展五档或采用筛查。上方验收仅复用了严格有序的逐词优化和无损缓存。

[35B 无投机预填与普通解码](evidence/qwen4-35b-screen-inputs-20270101/README.md)
只在隔离研究版扩展注意力查询与门控、共享专家输入投影。4K 严格轨迹中
110 个矩阵逐位相同，检索 11/11，五档相对严格版的解码中位提高 2.73%～3.24%。
本次相对前一研究版的三档自然文本首词缩短 2.09%～2.99%，普通解码变化 −0.10%～+0.13%。
16K 首词 13.111 秒、解码 36.45 词元/秒，对照同机无投机 vLLM 为 3.822 秒和
42.45 词元/秒。九项均未追平，经验筛查没有普遍等价证明。主线仍按原顺序执行。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
先优化普通预填和逐词解码，MTP 不计入达标。

[35B 无投机投影定位和 GDN 分组](evidence/qwen4-35b-gdn-panels-20270101/README.md)
停在 HTTP 先导。相比上一研究版，1K、4K 冷首词缩短 0.86% 和 0.55%，
均未达到 2%，首条整段均变慢。前版 16K 插桩中普通多行投影累计 6.022 秒，
GDN 有序重算 1.903 秒。诊断末次采样仍见本次进程，正式先导及探针首尾空闲。
下一步优先减少投影和重算开销，继续按关闭 MTP 的首词、解码和整段独立验收。
严格主线和 rev800 停机登记不变。

[35B 共享前缀无损存储与无投机推理](evidence/qwen4-35b-bf16-prefix-20270101/README.md)
通过本轮严格版对照。五档 15 条整段均缩短，11 道检索全对。原始自然文本三档普通解码
提高 2.76%～3.05%，达到同机无投机 vLLM 的 85.77%～87.64%。
首词仍为参考的 3.37～3.51 倍。研究组合改变部分 GDN 预填累加次序，
4K 实测逐位一致，尚无普遍等价证明。保留实验分支，严格主线及 rev800 停机登记未改。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
优先优化预填投影和普通逐词计算，继续独立比较无投机速度。

[首块分层读回和普通解码](evidence/qwen4-35b-first-prefix-20270101/README.md)全程关闭 MTP 和其他投机。
五档普通解码中位提高 2.60%～3.09%，15 条请求整段均缩短。
44K 首次保存 3.301 秒，超过 1.911 秒上限。停在五档，未补样或复测自然文本。
研究程序的协议摘要漏项已在保留分支补列，重建未重测。
4K 逐层 15 亿项按位相同，尚无通用等价证明。严格默认未改。
45 份捕获相同，11 题检索全对。Flash 与 rev800 停机登记未变。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
先定位长前缀的写入波动，降低普通推理的实际保存成本。

[组合预填和普通解码](evidence/qwen4-35b-pair-feed-20270101/README.md)全程关闭 MTP 和其他投机。
五档普通解码中位提高 2.95%～3.42%，15 条中 14 条整段缩短。
4K 冷首词和首条整段分别增加 1.225 和 0.984 秒，按约定停在五档。未采用。
4K 逐层 15 亿项按位相同，尚无通用等价证明。严格默认未改。
45 份捕获相同，11 题检索全对。Flash 与 rev800 停机登记未变。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
先减少短前缀保存对首词的阻塞，继续优化无投机的预填与逐词解码。

[预填卷积与普通解码](evidence/qwen4-35b-conv-window-20270101/README.md)全程关闭 MTP 和其他投机。
五档普通解码中位提高 2.27%～3.24%，15 条中 14 条整段缩短。
200K 冷请求首词和整段分别增加 588.718 和 436.787 毫秒，未采用。
未补样或运行本版自然文本。与同机无投机 vLLM 相比，主线每步仍多用 4.11～4.67 毫秒。
45 份捕获相同，11 题检索全对。Flash 与 rev800 停机登记未变。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
继续优化普通预填中的有序投影，分开核对计算和前缀保存的影响。

[单行超连接与 GDN 布局](evidence/qwen4-35b-hc-feed-20270101/README.md)
在实际请求和生效配置均为 `mtp=0` 时，五档普通解码中位提高 2.76%～3.31%，15 条请求的整段时间均缩短。
44K 冷首词多用 30.741 毫秒，未采用，未追加自然文本。45 份捕获相同，11 题检索全对。
[35B 服务](QWEN4_35B_NVFP4.md#普通解码与参考速度)必须显式指定 `--no-mtp`。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
优先减少普通多行投影的计算和保存等待，继续独立核验无投机速度。

[GDN 成对投影](evidence/qwen4-35b-gdn-pair-20270101/README.md)
停在无投机 HTTP 先导。1K、4K 冷首词缩短 6.63%、33.89%，
4K 保存等待差占首词差约 87%。4K 普通解码中位低 0.059%，整段中位
增加 12.159 毫秒。十组投影差分逐位一致，仍无普遍等价证明。
严格版不变。[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
下一步先定位单行解码，参考对照持续关闭 MTP 和其他投机。

[相邻提示行的 GDN 双点积](evidence/qwen4-35b-known-rows-20270101/README.md)
通过无投机 HTTP 先导、45 份捕获和 11 题检索。五档普通解码中位提高
2.43%～2.70%，但 4K 至 200K 四档冷首词变慢，44K 保存超限，
44K 与 200K 首条整段也变慢，未采用。200K 实测提前写出 550 块。
主线和设备保持原计算。下一步分别定位多行投影和保存等待，
继续独立追赶无投机参考。

[紧凑布局与有序投影](evidence/qwen4-35b-compact-rows-20261231/README.md)
停在无投机 HTTP 先导。1K 和 4K 普通解码中位提高 2.996%、3.077%，
六条整段均缩短。1K 冷首词中位增加 0.065 毫秒，按事前条件未采用。
200K 原始索引提前保存只核对了布局，未实测。主线保留严格版，
下一步优先看主要投影和 GDN 递推的计算量，普通推理继续独立对照。

[4096 上限的普通解码](evidence/qwen4-35b-view-capacity-20261231/README.md)
试验将 GDN 无损副本从 16 层扩至 30 层。关闭所有投机，五档解码中位
提高 2.30%～2.58%，11 题全对，45 份捕获一致。4K、8K、200K 的冷首词
和 200K 首条整段未过，停在五档。200K 保存收尾从 1.924 增至 8.573 秒，
下一步优先查这段等待。保留研究代码，主线运行时与设备不变。
[工具 #207](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/207)
补齐全新工作区的测试目录初始化，34 项验收驱动合同在空目录通过。
[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
继续以无投机首词、解码和整段延迟追赶同机参考。

[2048 通道跨列重算](evidence/qwen4-35b-wide-repair-20261231/README.md)
停在无投机 HTTP 先导。1K 冷首词中位缩短 6.55%，4K 冷首词慢 8.30%，
其中首次前缀保存多用 550.562 毫秒。两档普通解码中位分别下降 0.184%、
0.193%。16 组算子差分一致，其中 6 组对照宽度未有效核验分派输出。
未采用。保留严格主线，下一步按真实预填耗时选择计算优化点。

[共享读取超时诊断](evidence/qwen4-35b-read-deadline-20261231/README.md)
在 Thor 主机复现并修复一次超时误报取消。主动取消、已有复制失败、
暂存区拒绝发布与后续读回复核通过。仅改失败原因，下列速度沿用
`ff6efbd39` 对应的实测版本，未重新启动模型。

[有序注意力与共享 KV 读取](evidence/qwen4-35b-read-overlap-20261231/README.md)
通过 L2，纳入 35B 源码。关闭 MTP 和其他投机后，五档普通解码中位提高
3.21%～6.13%，15 条首词和整段均缩短。200K 两次命中恢复中位缩短
37.52%。独立先导保存 18.36 秒，同序五档保存 8.41 秒，波动原因待查。
11 题检索全对，45 份捕获一致。1K、4K、16K 自然文本普通解码为
36.34、35.79、35.43 词元/秒，达到同机无投机 vLLM 的 83.46%～85.05%。
首词仍需其 3.63～3.83 倍的时间。下一步优先减少预填有序投影与
普通解码耗时。未变更发行和设备登记。

[共享前缀恢复计时](evidence/qwen4-35b-restore-waits-20261231/README.md)
通过 44K 和 200K 合成状态的四次完整恢复。200K 两次用时 4.854、
4.870 秒，校验区间约 2.43 秒，直接读取约 0.91 秒。主机试验没有
复现当时 HTTP 的 9 秒恢复。上面的组合据此将读取和校验重叠。

[单行和多行稀疏注意力](evidence/qwen4-35b-qsa-order-20261231/README.md)
在关闭全部投机后，五档普通解码中位提高 3.15%～6.27%，7 次未命中
的首词都缩短。11 题检索正确，45 份捕获相同。200K 共享恢复分别
多用 4.962、5.159 秒，该档整段中位从 12.711 增至 17.384 秒。
当时停止该候选，未追加自然文本测速。保留原失败和后续组合的独立记录。

[普通解码组合](evidence/qwen4-35b-row-pair-20261231/README.md)
通过 L2，纳入 35B 源码。关闭 MTP 和其他投机，五档解码中位提高
5.85%～10.53%，15 条整段均缩短，8 条缓存命中首词多用 25～78 毫秒。
11 题检索全对，45 份捕获相同。1K、4K、16K 自然文本解码为 35.12、
33.75、33.41 词元/秒，达到同机无投机 vLLM 的 78.7%～82.2%。
首词仍需 3.66～3.92 倍时间。[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
以普通推理独立追赶三项指标，分别跟踪长输入预填、逐词解码和缓存命中首词。
35B 服务要求 `--no-mtp`。Flash 的 MTP 选项保留。设备未更新。

[分离预填筛查与重算](evidence/qwen4-35b-split-mask-20261231/README.md)
记录了两条真实自然输入的 1155 次投影。按重算成本仅保留 2048 通道
的试验后，关闭投机的 1K、4K 冷首词缩短 6.40%、6.08%，通过先导。
44K 冷首词缩短 1.307 秒，普通解码中位下降 0.16%，整段中位多用
27.9 毫秒，停止。两版均未采用。后续优先减少普通解码每步等待，
保留严格版、两项研究和原始失败记录。

[普通预填共用权重](evidence/qwen4-35b-prefix-panel-20261231/README.md)
关闭全部投机后，1K、4K 未命中首词缩短 1.42%、0.99%，解码和整段略有
改善。两档均未达首词门槛。16 组算子逐位通过，未采用。下一步优先减少
长投影重算时的实际工作量，保持严格路径和无投机验收口径。

[只读前缀传输试验](evidence/qwen4-35b-prefix-slot-20261231/README.md)
用同一代隔离进程完成 194 块写入，35 项主机检查通过。无投机 44K 的
普通解码中位提高 7.32%，但冷首词慢 2.440 秒，保存 5026.340 毫秒，
首条整段慢 1.799 秒。停止候选 GPU 验收，未采用。下一步优先优化普通
预填计算与逐词解码，不用 MTP 抵扣差距。该试验沿用
[原三档自然文本](evidence/qwen4-35b-kv-stride-20261231/README.md)作为对照。

[普通推理与共享索引快照](evidence/qwen4-35b-live-keys-20261231/README.md)
关闭全部投机，五档 15 条整段均缩短，普通解码提高 5.61%～10.22%，
11 条检索和 45 份捕获通过。44K 保存 2118.862 毫秒，超过 1911.2056
毫秒上限。保留候选和失败记录，未采用，未追加自然文本。优先降低前缀
保存的同步等待。仍以无投机普通推理对照参考速度。

[首次前缀保存的主机诊断](evidence/qwen4-35b-prefix-waits-20261231/README.md)
覆盖四轮完整写入和恢复。一次慢样本中，增长写合计 539 毫秒，同位置
覆盖合计 554 毫秒。文件增长无法单独解释等待。两类大块占各组写入时间
的 88%～92%。保留 4K 首词失败记录，优先减少首词前同步处理的大块数据，
继续以无投机 HTTP 决定是否采用。未改运行时。

[短上下文索引](evidence/qwen4-35b-short-index-20261231/README.md)
在关闭全部投机的 1K、4K 先导中提高普通解码中位 3.25%、2.75%。
4K 首次保存由 119.473 增至 1052.855 毫秒，冷首词多用 934.060 毫秒，
首条整段慢 705.533 毫秒。未采用。保留研究版。HTTP 前缀日志的
`disk_bytes` 表示缓存池计费。

[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
优先优化无投机的基础路径，关闭 MTP 分别验收首词、普通解码和整段延迟。
不计入投机收益。[三种投影宽度的独立试验](evidence/qwen4-35b-prefix-area-20261231/README.md)
未采用。修正版消除了常规内核的局部访存，1K、4K 首词分别缩短
2.81%、1.75%，未到 5%，4K 解码下降 1.18%。两版各 16 组算子差分
通过，只有首版另验了 45 份模型捕获。主线维持严格 FP32 顺序。
下一步优先减少基本路径的实际计算和重复读取，保持原有质量与保护门槛。

[按层转存](evidence/qwen4-35b-prefix-waves-20261231/README.md)的首块版在关闭
投机后通过 1K、4K 先导，44K 冷首词慢 620 毫秒。跨块版的 44K 冷首词快
495 毫秒，普通解码提高 7.04%，但保存耗时 2109.972 毫秒，超过
1911.2056 毫秒上限。两版均未采用。12 条候选的输出文本及流式分片
与对照匹配，未直接采集内部词元 ID。后续保留无投机口径，重点减少
预填计算与真实存储工作量，不再按写入波动调整事件位置。

[共享前缀合写](evidence/qwen4-35b-prefix-groups-20261231/README.md)
在无投机 4K 实测中将 94 次提交减到 21 次，冷首词仍慢 1.636 秒，
首条整段慢 1.096 秒。普通解码中位在 1K、4K 分别提高 6.75%、6.89%，
未晋级。另用主机夹具确认慢样本的等待集中在写调用中，原因未定。
下一步核算能否在保留完整校验和发布条件下，减少生成时同步等待写入的时间。

[普通解码的单词元归一化组合](evidence/qwen4-35b-norm-read-20261231/README.md)
在 1K、4K 先导中分别提高解码中位 6.58%、6.72%，两端 MTP 均关闭。
4K 首条前缀保存从 119.473 增至 715.759 毫秒，首词慢 559.897 毫秒，
整段慢 17.688 毫秒。未晋级，主线保留已验收的普通路径。下一步区分
前缀保存各段等待，继续优化无投机预填和解码。

[普通预填的 8×16 输出分块](evidence/qwen4-35b-rect-tile-20261231/README.md)
六条输出与对照一致，1K、4K 未命中首词分别慢 5.54%、1.80%，未采用。
主线仍用 8×8。减少共享操作数读取的同时，每线程寄存器增至 220。
下一步评估保持原累加顺序与线程数时，能否减少预填的转换和同步开销。

[共享前缀写入等待](evidence/qwen4-35b-save-latency-20261231/README.md)
在原程序上观测到 44K 保存约 1.91 秒，工作进程约 1.40 秒处于写调用。
新组合把 60 块提前写出，44K 解码提高 4.71%，但保存合计 5.95 秒，
冷首词和首条整段分别慢 2.98、2.58 秒。未采用。下一步保留原缓存路径，
优先减少预填投影和普通解码读取的实际成本。

[单词元复用与多行展开](evidence/qwen4-35b-row-scratch-20261231/README.md)
在 1K、4K、44K 三组先导里，把普通解码中位提高了 4.11%、4.38%、4.66%。
44K 首条前缀保存用时 3327.971 毫秒，超出 1911.2056 毫秒上限。
首词增加 2.253 秒，整段增加 1.835 秒。研究分支保留，主线不采用。
后续诊断沿用首词保护和真实前缀写入，原未插桩请求的等待无法逐段还原。

[4K 普通解码时间线](evidence/qwen4-35b-decode-timeline-20261231/README.md)
复现已通过五档程序的 4075 输入与 256 输出。255 步平均 32.158 毫秒，
可见 GPU 活动并集 30.582 毫秒。每步首组 GDN 临时申请与空档重合
0.456 毫秒。软件追踪可能漏采，这组数据只用于选方向。
当前对照和优化均关闭 MTP 和其他投机。

[同序五档与超长共享前缀](evidence/qwen4-35b-kv-stride-20261231/README.md)采用普通解码的无损 GDN 副本，
超长前缀提前写入已提交的完整 KV 块。相对[严格基线](evidence/qwen4-35b-prefix-burst-20261231/README.md)，
五档解码中位提高 4.84%～5.91%，15 条整段更快，200K 首条整段缩短
15.306 秒。1K 第一条首词多用 1.42 毫秒，无缓存首词中位缩短。
11 条检索和 45 份捕获均通过。44K 首次保存仍有波动。本轮通过 L2，纳入 35B 源码。

该版同机三档自然输入的普通解码为 30.23～32.15 词元/秒，达到无投机 vLLM 的
71.1%～75.2%。首词耗时为参考的 3.76～3.95 倍。该组数据用于后续
[普通解码组合](evidence/qwen4-35b-row-pair-20261231/README.md)对照。
独立语音识别与对齐工具已恢复链接。Flash、rev800 登记和公开版本不变。

[八头稀疏注意力](evidence/qwen4-35b-qsa-heads-20261231/README.md)在无投机
1K、4K 先导中将六条整段缩短 44.94～109.74 毫秒。普通解码中位提高
0.78%、1.28%，均低于 2%。4K 冷首词增加 2.76 毫秒，未晋级。
研究代码独立保留。

[多行预填展开 32 通道](evidence/qwen4-35b-channel-slab-20261231/README.md)
使 1K、4K 未命中首词缩短 1.43%、1.27%，4K 首条整段增加 31.65 毫秒。
按预定门槛停于先导。研究分支保留，主线运行时不变。下一步从减少
实际计算或权重读取量入手，继续比较无投机的首词、解码与整段。

[四行预填试验](evidence/qwen4-35b-quadstage-20261231/README.md)已停止。
关闭 MTP，寄存器预读令 1K 中位和 4K 冷首词增加 10.13%、6.78%。
恢复异步搬运后仍增加 1.19%、1.07%。保留现有普通路径。静态指令减少
没有转化成首词改善，后续优先核对预填中可减少的计算量。

[常驻专家路由与激活打包](evidence/qwen4-35b-route-pack-20261231/README.md)
两档首词及整段中位均缩短。1K、4K 普通解码仅提高 0.03%、1.21%，
1K 首条整段慢 4.18 毫秒，未采用。按相同自然文本计算，主线每步仍比
同机无投机 vLLM 多用 8.63～9.87 毫秒。继续优先核算投影计算与权重读取。

[GDN 可逆存储](evidence/qwen4-35b-gdn-store-20261231/README.md)
使无投机 1K、4K 解码中位提高 5.03%、4.47%，六条请求整段均缩短。
1K 首词中位增加 13.05 毫秒，4K 冷首词增加 23.32 毫秒，先导未通过。
保留研究提交，下一步优先处理多行还原开销。主线继续使用原始 GDN 权重，
按双方关闭投机的同机同输入结果衡量进展。

[GDN 递推预读与可逆存储](evidence/qwen4-35b-gdn-scan-20261231/README.md)
将 4K 冷首词缩短 17.25 毫秒，1K 首词中位仍增加 11.50 毫秒。
两档普通解码提高 5.12%、3.85%，整段均缩短，停于首轮。两次试验均未替换
严格主线，未追加长档或投机测试。后续优先消除多行独立还原的读写开销。

[GDN 预填直接读取](evidence/qwen4-35b-gdn-direct-20261231/README.md)
移除独立展开步骤后，1K、4K 普通解码提高 5.06%、3.91%，六条整段均缩短。
两档未命中首词多用 33.19、84.71 毫秒，停于先导。主线保持严格版。
后续在现有内存预算内核算预填与单步权重分开读取的可行性，继续以双方
关闭所有投机的结果验收。

[超连接下投影与 GDN 还原](evidence/qwen4-35b-gdn-mix-20261231/README.md)
共用一次启动，保持关闭投机。六条整段缩短，1K、4K 解码分别提高
5.35%、3.92%。4K 未命中首词缩短 40.07 毫秒，1K 首词中位增加
8.80 毫秒，停于先导。四轮可逆存储研究都未通过 1K 首词，完整双副本超出
现有内存预算。后续优先看严格版预填，主线未换用研究代码。

[部分和峰值试验](evidence/qwen4-35b-prefix-peak-20261231/README.md)
在九组算子中修正了已知抵消错误，45 份短模型捕获相同。1K、4K 普通首词
增加 8.59%、9.99%，未采用。有限样本不能证明一般等价。后续仍以双方
关闭全部投机的首词、解码和整段时间衡量，优先减少有序投影的计算或读取。

[按行重算](evidence/qwen4-35b-prefix-queue-20261231/README.md)首版有完整组漏列，
已在研究分支修复。六条无投机 HTTP 输出恢复，九组算子无最终差异。
1K、4K 首词比上一试验缩短 7.01%、6.81%，仍比严格版慢 0.97%、2.50%。
不采用，不再调节队列宽度。主线保持原有序算法，未更新跨参考速度结论。

[严格版分段计时和单行超连接预取](evidence/qwen4-35b-hc-stage-20261231/README.md)
均关闭投机。三类投影占 1K、16K 预填层耗时的 60.03%、62.43%。
四槽预取的 1K、4K 解码仅提高 0.084%、0.186%，未达 2%，停止该候选。
下一步优先处理多行 GDN，不用 MTP 弥补差距。

[预填共享转换](evidence/qwen4-35b-prefix-plane-20261231/README.md)
保留每 16 通道的筛查和有序重算。九组算子与六条普通 HTTP 输出相符，
1K、4K 未命中首词却增加 23.78%、26.36%。停止共享展开试验。
下一步先核算减少整轮重算的可行性，保持主线有序路径。

[GDN 列映射与递推](evidence/qwen4-35b-gdn-xor-20261231/README.md)
只在研究版使用。两档普通解码提高 4.94%、3.99%，整段均缩短，
1K 首词中位却增加 8.77 毫秒。按预定条件停止，未替换主线。
五轮可逆读取都未通过 1K 首词。下一步优先降低多行投影本身的成本，
双方继续关闭 MTP 和其他投机，按首词、解码、整段分别验收。

[超连接下投影与注入共享输入](evidence/qwen4-35b-hc-split-20261231/README.md)
未通过 1K 首词，未采用。两条诊断均显示普通解码时 GDN 输入投影
每步节省约 1.9 毫秒，输出反而增加 0.21～0.36 毫秒。超连接两段
合计变化小。

[GDN 八行输入交错](evidence/qwen4-35b-gdn-stripe-20261231/README.md)
已分开处理输入与输出。六条无投机整段均缩短，4K 通过，1K 首词中位
多用 8.40 毫秒，解码提高 1.51%，两项未过。保留严格版。暂停改变交错宽度，
后续以实际有序投影计算成本为重点。MTP 和其他投机均不计入当前目标。

[完整词表对齐读取](evidence/qwen4-35b-vocab-planes-20261231/README.md)
保留所有分数和原累加顺序。单行输出头的静态全局读取从 26 条减到 16 条，
1K、4K 普通解码中位分别变化 −0.02%、−0.34%，停止。下一步需要优先
减少实际读取和中间搬运。继续保留严格版和无投机参考。

[普通解码借用工作区](evidence/qwen4-35b-gdn-shadow-20261231/README.md)
在保留 GDN 原始权重的情况下，按需生成无损副本。11 条检索与数值均通过，
无投机五档解码中位提高 5.12%～6.51%，14 条整段缩短。
200K 首次首词和整段多用 3.433 秒和 3.020 秒，保存多用 6.258 秒。
未采用，未追加自然输入。下一步先核查大前缀保存成本。

[#1777 前向计时](evidence/qwen4-35b-forward-timing-20261231/README.md)
修复中途退出时未释放的诊断事件。34 处创建失败注入和一次单槽无投机
HTTP 通过，未更新速度结论。200K 保存日志的磁盘用量是缓存池累计计费，
单次写入量要另看分段记录。

此前 GDN 试验的 200K 失利仍保留。新组合的冷首词与两次恢复已分开验证。
评审发现可选读回流的创建配额不足会错误传播成设备故障。已分开处理，
16 个主机正反例与[修复版 200K 定向补验](evidence/qwen4-35b-kv-stride-20261231/README.md)
通过。五档和自然输入数据仍归属原实测程序。补登读回流头文件后重建，
相对补验程序仅协议摘要和 ELF 构建标识变化。

### 35B 早期试验与取舍

以下各轮的基线、主线和下一步均指当时状态。当前结论见上方。

[#1732 普通预填分层保存](evidence/qwen4-35b-layer-save-20261231/README.md)
关闭 MTP，11 条检索精确通过，五档普通解码提高 5.36%～7.34%，
15 条整段均缩短。44K 冷首词仅缩短 0.55%，保存耗时 3,807.617 毫秒，
两项未过，未采用。保留[严格基线](evidence/qwen4-35b-balance-20261231/README.md)。
先定位长前缀写入的等待。普通推理仍未达到同机 vLLM 速度。

[#1732 普通推理宽投影写回](evidence/qwen4-35b-projection-store-20261231/README.md)。
关闭 MTP，候选五档解码提高 5.80%～7.25%，15 条整段时间都缩短，
11 条检索精确命中。4K 首词变慢 399 毫秒，44K 保存超过上限
37.0514 毫秒，未采用。主线保留[严格基线](evidence/qwen4-35b-balance-20261231/README.md)。
下一步优先处理普通预填中缓存保存对首词的阻塞。未追加自然文本测试，
同机无投机 vLLM 速度目标仍未达成。

[#1732 普通预填 GDN 求和](evidence/qwen4-35b-gdn-reduce-20261231/README.md)。
全程关闭 MTP，44K 解码中位提高 5.83%，三条输出一致。首条首词慢
3.770 秒，整段慢 3.152 秒，候选已停。原缓存路径的保存耗时增加
4.497 秒。保留[严格普通基线](evidence/qwen4-35b-balance-20261231/README.md)，
后续需分辨保存波动与预填变化，继续以真实冷首词和整段验收。

[#1732 普通预填与缓存等待](evidence/qwen4-35b-prefix-io-20261231/README.md)。
关闭 MTP。严格版 200K 保存 21.086 秒，工作进程处于写调用的估计时间为
18.806 秒。分段保存试验的 44K 输出一致，普通解码中位提高 5.57%，整段
中位缩短 4.07%，但未命中首词慢 116.894 毫秒，先导即停。主线保留
[普通基线](evidence/qwen4-35b-balance-20261231/README.md)，下一步优先优化
未命中的预填计算。与参考项目比较只计入双方关闭投机的结果。

[#1732 无投机预填与普通解码](evidence/qwen4-35b-ordered-stages-20261231/README.md)。
两片预填版首词变慢，已停。保留单行与词表改动的版本五档解码提速 6.02%～7.35%，
11 条检索精确通过，15 条整段有 14 条缩短。200K 首条整段慢 1.449 秒，
其中保存多用 2.022 秒。44K 保存超原上限 2.1364 毫秒。该版仅保留在
`codex/35b-ordered-stages`，主线仍用[严格基线](evidence/qwen4-35b-balance-20261231/README.md)。
下一步优先处理长前缀保存和未命中时的多行投影。双方继续关闭 MTP，
普通解码和首词仍未达到同机 vLLM，未将五档结果换算为自然文本速度。

[#1732 长前缀预留与完整词表](evidence/qwen4-35b-prefix-reserve-20261231/README.md)
未采用。无 MTP，11 条检索精确通过。五档普通解码提高 2.75%～4.18%，
200K 首条整段增加 684 毫秒，44K 保存超出上限 71 毫秒。保留严格主线。
对照同机无投机 vLLM，16K 首词相差 12.10 秒，占整段中位数差的 80.6%。

[#1732 普通推理先于 MTP](evidence/qwen4-35b-vocab-20261231/README.md)。
保持完整词表和严格计算。词表头可逆存储在预填上限 8192 的先导中有
正收益。双布局版 1K、4K、44K 的解码中位分别提高 3.36%、3.11%、
3.34%，但 44K 首条整段增加 826 毫秒，已停止。未验预填上限 4096
的切换。研究分支保留，主线仍为[已验普通组合](evidence/qwen4-35b-balance-20261231/README.md)。

[#1732 多行投影的独立试验](evidence/qwen4-35b-projection-band-20261231/README.md)
在 MTP 请求与实际均关闭时，1K、4K 首词缩短 8.03%、5.37%，普通解码
中位下降 0.43%、0.38%，4K 整段中位增加 70 毫秒。六条输出和 45 份
短模型捕获均一致。成组抵消反例仍有 65,536 项不同，拒绝该版。
保留严格主线。速度达标只计双方均关闭投机的真实测量。

[#1732 无投机单行投影与超连接组合](evidence/qwen4-35b-row-lead-20261231/README.md)
两项均未采用。单独提前搬运的 1K、4K 解码中位提高 1.77%、1.33%。
组合分别提高 2.94%、2.20%，44K 首条整段缩短 249 毫秒，但解码仅提高
1.895%，未到逐档 2% 的门槛。保留原普通推理组合，后续优先处理预填和
单步中占比高的工作，保持 MTP 关闭。

[#1732 无投机 GDN 诊断和单行读取](evidence/qwen4-35b-gdn-sector-20261231/README.md)
显示，异步布局在 16K 预填投影多用 184 毫秒，解码每步少用约 1.20 毫秒。
独立的 32 字节单行直读让 1K、4K 解码分别慢 15.78%、15.39%，先导后停止。
保留行主序和线程协作读取。下一步优先减少普通解码搬运等待。

[#1732 关闭 MTP 的 44K 预填对照](evidence/qwen4-35b-gdn-tiles-20261231/README.md)
完成。三项普通解码中位提高 3.31%～3.70%，首条整段增加 1.07～2.56 秒，
均未采用。父版与候选共 12 条输出一致。继续用普通推理组合，
距同机参考速度仍有差距。

[#1732 GDN 权重布局](evidence/qwen4-35b-gdn-layout-20261231/README.md)
未采用。异步版 45 份捕获一致，11 条检索均命中。关闭 MTP 后五档解码
中位提高 3.34%～4.21%，但 44K 和 200K 首条整段分别增加 0.36 秒和
2.90 秒，按保护条件停止。保留普通推理组合，下一步先保护长输入预填。

[#1732 普通单词元超连接](evidence/qwen4-35b-hc-row-20261231/README.md)
未采用。6 条无投机输出均一致。1K、4K 普通解码中位提高 0.58%、0.43%，
均未达 2%。4K 首条整段增加 83 毫秒。

[#1732 GDN 舍入筛查](evidence/qwen4-35b-rounding-20261231/README.md)
未采用。关闭投机后 1K、4K 首词缩短约 11%，但 4K 三条输出均不同，
整段中位增加 22 毫秒。按严格结果逐层复核，找到一处 BF16 遗漏。
保留原有序实现，继续优化普通预填与解码。MTP 不计入当前速度目标。

[#1732 普通推理组合](evidence/qwen4-35b-balance-20261231/README.md)
四段验收均通过。此次采用普通推理组合，仍未达到参考速度。五档未命中
首词缩短 6.81%～11.40%，普通解码中位提高 5.66%～7.13%，15 条整段均缩短。
11 条检索精确通过。三档自然输入解码为 28.34～29.17 词元/秒，达到同机
无投机 vLLM 的 66.6%～68.2%。下一步优先减少有序投影等待和普通解码的
逐词开销。八条前缀命中请求有五条首词较慢，恢复延迟待查。MTP 继续暂停。
[工具仓 #95](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/95)
提供复算入口。[35B 适配说明](QWEN4_35B_NVFP4.md)列出按行数选择的
专家分组路径。Flash 和 rev800 停机登记未变。

此前[层内复用](evidence/qwen4-35b-arena-20261231/README.md)
在 200K 首词缩短 4.71%，低于 5% 要求。
[单独优化写入等三项](evidence/qwen4-35b-writecheck-20261231/README.md)
中，44K 保存缩短 15.55%，未达 20%。
[异步组合](evidence/qwen4-35b-overlap-20261230/README.md)和
[单行专家输入](evidence/qwen4-35b-moein-20261230/README.md)
在 44K 等档位的整段有回退。以上各项原始停止判定保留。
[保存采样](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8226686137)
区分摘要、提交与实际写入成本。单次采样不足以确定此前回退的原因。

[#1732 联合输入投影与窄投影预填](evidence/qwen4-35b-joint-20261230/README.md)
相对八行超连接版，五档完整预填首次首词缩短 1.08%～2.37%，解码中位提高
9.48%～11.06%。三档自然文本解码为 26.56～27.31 词元/秒，达到同机无投机 vLLM
的 62.4%～63.9%。两步精度、11 条检索和原始输出身份均通过。未追平参考。
八条前缀命中的首词均慢了 4.99～113.75 毫秒，需单独排查恢复耗时。
下一步继续优化长输入预填和普通单步解码。暂停投机研究，设备未部署。

[#1732 单行 GDN 合并调度](evidence/qwen4-35b-gdnrow-20261230/README.md)
五档普通解码中位提高 5.40%～6.49%，11 条检索通过，200K 首条整段
增加 343 毫秒，按原门槛停止。该版本未测自然文本，原始代码见
`ddc52d61c`。单项未独立采用。上方组合已另行验收。

[#1732 无投机预填与解码合批](evidence/qwen4-35b-inject-20261230/README.md)
在上一版基础上同时改进超连接四列投影、固定行读取和稀疏注意力。
五档首次首词缩短 5.36%～9.91%，解码中位提高 4.57%～7.46%。
构建和稀疏注意力审计摘要已按实测源码更新，1,668 项核对与 42 项反例通过。
三档自然文本解码为 23.95～24.68 词元/秒，达到同机无投机 vLLM 的
56.3%～57.8%。输入输出与父版一致，未追平参考。继续暂停投机研究，不部署。

[#1732 普通解码同机基准及五档](evidence/qwen4-35b-staging-20261230/README.md)
按用户要求先优化无 MTP 的基础路径，暂停投机研究。相同自然输入下，
vLLM 无投机解码为 42.45～42.74 词元/秒，当时的四值读取版为 22.46～23.70。
稀疏注意力候选五档提高 3.71%～6.87%，11 题检索通过，但 1K 首条
首词多用 9.55 毫秒，未晋级。固定行与组合试验也未晋级。保留三版证据，
配套回放已复现上述结论。继续优化长输入预填和逐词解码。设备未部署。

[#1732 有序预填验收](evidence/qwen4-35b-quad-20261230/README.md)
连续读取四个相邻结果的操作数，基于上一版再将五档首次首词缩短
7.13%～10.14%，200K 为 277.34 秒。11 道检索、15 条五档性能和
15 条自然文本输出与父版一致。三条前缀复用请求整段增加 5～27 毫秒。
自然文本解码为同机 vLLM MTP3 的 37.7%～40.4%，仍未追平。设备未部署。

[#1732 单槽投机的同机对照](evidence/qwen4-35b-mtp-20261230/streams.md)
仅限研究分支。1K、4K、16K 自然阅读解码为 37.52、35.10、35.37 词元/秒，
达到同机 vLLM 的 58.9%～64.0%，15 条输出均与无投机 q4t 相同。
4K 首词较主线慢约 153 毫秒，16K 整段与 vLLM 仍差 18.81 秒。
已撤出输出不符的普通先行版。主线仍为无投机，原投机测量单独保留。

[#1732 单槽投机与有序投影研究](evidence/qwen4-35b-short-20261230/README.md)
定位并修正研究分支的 GDN 状态分歧。首轮投机慢于无投机，预填成对乘加
和单步稀疏注意力分列未达先导目标。独立改用 Lt 计算 GDN 输出门时，
第二步误差 16.30%，仍超 15% 上限。这些研究实现未合入。

[#1713 的方案和容量账](QWEN4_35B_NVFP4.md)覆盖非投机文本路径。
本机 RadixArk 版已核对全部分片，NVIDIA 版仅核对元数据。两者的权重载荷有差异。
已完成主机资源计划、61 项定向测试及 12 项错误输入检查。Thor 上验证了
直接生成、Flash 回归、双槽解码、40 层同输入计算和单槽 4K Chat。
[实机记录](evidence/qwen4-35b-20261229/README.md)保留整链 logits 相对 L2
为 15.58% 和 19.82% 的原失败。固定 FP32 累加顺序后，同一短提示的两步为
14.42% 和 14.75%，均通过 15% 上限。CUDA 申请峰值 22.68 GiB。
[工具回填补验](evidence/qwen4-35b-20261229/tool-return.json)确认修正模板后
原请求和合成对照均只输出对应版本号。保留先前带多余说明的原答。

[#1730 单流实测](evidence/qwen4-35b-perf-20261229/README.md)对两种超连接
单行投影合并读取，保持有序累加。五档解码中位数从 7.98～8.32 提至
13.04～13.91 词元/秒。两版 11 条检索和 15 条性能请求逐条输出一致。
首次 200K 首词仍约 1,392 秒，验收显式延长了时限。后两条复用前缀。
工具固定[工具仓 #65](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/65)。
[#1732 严格路径及同机对照](evidence/qwen4-35b-speed-20261230/README.md)
五档首次首词缩短 76%～81%，中位解码提升 43%～49% 至 18.70～20.68 词元/秒。
11 条检索和 15 条性能请求与父版逐条一致。200K 有一次前缀恢复耗时 10.87 秒。
同机自然文本解码为 vLLM 三步投机的 33%～35%，参考目标未达。宽投影试验第二步
误差 16.08%，未采用。下一步保留严格顺序，处理解码和前缀尾延迟。
[超连接和单行宽投影合批](evidence/qwen4-35b-hc-20261230/README.md)
在上一组基础上五档首次首词再缩短 3.63%～7.13%，解码再提高
13.74%～15.30%，15 条性能、11 道检索和 15 条同机自然文本输出与父版
分别一致。自然文本解码 22.41～23.62 词元/秒，为 vLLM 的 37.6%～40.3%。
4K 一次前缀恢复 528 毫秒。短批量验证与后续预填验收见上方记录。
复核了 35B 单词元专家分派与原路径的切换条件。数值复测会拒绝禁用
专家快路径的环境变量，避免两次都测通用实现。Flash 单独服务回归通过，
直接生成启动遭遇监控超时，内核内存告警仍需定位。
通用长文质量、采样等价性和托管发行待验。
当前默认仍为上方的 Flash rev800，保持停机登记。

## 全部任务进展与剩余缺口

详细内容与原始证据以[任务表](serve-master-goals-v2.json)为准。

| 范围 | 当前状态 |
|---|---|
| G00 | 用户范围决定已落实；完整推理/应用服务必做，平台管理API不纳入 |
| A02—A06 | 消息模板语义、采样、工具控制、结构化输出及 Completions/Models 已交付 |
| A08 | Chat/Responses 持久对象和会话已交付，Agent 等应用资源仍在推进 |
| A01/A07/A09—A12 | 已有大量实际业务交付；剩余字段/媒体/内建后端、Live及完整客户端组合继续 |
| N01—N07 | 原生接入、TLS/CORS/Key/配额、HTTP、运维和发行已交付；nginx/systemd为可选集成 |
| R01 | 诊断日志读端退出、停读、写入失败与描述符耗尽已隔离；rev592 完成同一模型 Chat、主轻容量及托管恢复短验。 |
| R02—R06/R10 | 既有降级、自监护与恢复流程已交付，新增能力的恢复组合继续。 |
| R07—R09 | 冷准入、物理DRAM边界及压力/宿主组合仍需完成；未获维护交接不干预其他服务 |
| Q01 | 项目资料查询真实闭环已交付，新增后端/客户端/故障组合继续 |
| Q02/Q03 | 已登记的发行和回退包见上表。Q03 记录对应的长稳计划和运行状态。 |

辅助依赖失能不能连带停止健康核心业务；监控恢复不自动重启模型，
真正设备故障仍保留保护。真实云账户验证依赖部署方配置，不能把
本地合同测试写成真实账户验收。长稳工具/交接仍属本任务，实际长跑
由用户开展。

## 接续与本轮选择

* [#1726 标准 NVFP4 托管双包](evidence/nvfp4-device-20261229/README.md)已完成 L3。
  设备登记前完成两档容量、Live、应用、托管 SDK、网关故障接管与耗尽保护、
  双向切换和主线 ARM64 综合检查。管理员独立核准，现场移存三条旧记录并保留恢复检查点。
  本批后续[停机切换](evidence/nvfp4-device-20261229/README.md#接管与停机回退)按当前控制根规划容量，按目标包部署。
* [#1723 托管模型位置迁移](evidence/managed-model-binding-20261229/README.md)完成 L2 短验。
  源码本机实例可停机重绑相同内容，Thor 覆盖真实目录往返、故障接管及 4 条 Chat。
  v30/v13 的独立部署记录、主备格式、存储隔离及暂缓后的核验完成合同检查。
  后续双包验收与设备变更见 #1726。旧签发件保留。[监护诊断](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1724)另行跟踪。

* [#1719 标准 NVFP4 权重](evidence/flash-nvfp4-20261229/README.md)已通过 L2 定向验证。
  新源码直接读取标准版权重，旧版 SSD-Stream 用 `--model-dir` 选择。Thor 验证覆盖标准版
  普通解码、默认 MTP、子集 head、工具回填和旧版 MTP。v0.1.0 和 rev798 的程序保持原状，旧权重随后移除。
  当时仅交付源码，未开始 35B-A3B 适配。

* [本阶段冻结范围](DELIVERY_QUEUE_2026-12-12.md#serve-阶段冻结)以 rev798 和已核验的独立客户端为界。
  [#1712 输入页](evidence/serve-projection-20261228/README.md)核对普通和 beta Responses 的工具调用标识。
  新任务取[工具仓 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/clients.json)的续答或项目标题包，旧操作沿用签发版本。
  本次只增加客户端 L1 证据。13 个任务域仍有未验项，下一步由用户另定。

* [#1710 的 CPU 验收入口](evidence/serve-cpu-contract-20261228/README.md)修复了 Chat 与 Responses
  从空目录生成头文件时共同遇到的错误。两种构建模式生成的 19 个文件一致，保留 METEOR 编译选项及词表检查。
  418 个 Chat 位置共 417 个不同请求，schema 与原生判定一致。679 个本地 Responses 向量通过。
  [工具仓 #49](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/49)增加重放和路径保护。
  [配套版本 39 项](evidence/serve-cpu-contract-20261228/paired.log)通过。原版测试及依赖摘要单独保留。
  其他工具及媒体历史的输出投影仍有未验项。该次检查未更换客户端或设备包。

* [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491) 移走 7,272 个原路径，新增两份入口说明。跟踪文件由 59,299 个减至 52,029 个。
  [独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/README.zh-CN.md)按路径核实了 7,272 项。
  原生构建在本仓进行。研发验证与旧版兼容使用[配套工作区](DEVELOPMENT_WORKSPACE.md)。
  浅克隆复原、配对基线、历史回退和实际登记已核对。
  [跨仓核对](DEVELOPMENT_WORKSPACE.md#跨仓核对发行输入)按真实签发版本读取，保留执行权限检查。设备登记及长稳进度未变。后续功能另排。

* [#1706](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1706) 自动发行记录查询的首轮曾在创建时间改变后仍读取资料。
  [v7 目录](APPLICATION_SERVICE.md#responses-任务记录与手动接续)为两轮保留已核实的轮询记录。[Thor 复核](evidence/serve-lookup-pending-20261228/README.md)覆盖四个写入退出点和八组本地冲突。[工具仓 `bb755f7b5`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/bb755f7b58b92277df1440cf44b8e7088de54957/clients.json)浅克隆复建通过，设备不变。

* [#1704](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1704) 为普通和 beta Responses 增加[轮询断点](SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)。
  已复现仅存 ID 后无法查出模型、时间和输出上限变化。
  已修复数字键和小数跨语言误拒。[六版 SDK 对照](evidence/serve-poll-recovery-20261228/README.md)与[工具仓 `184709354`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/184709354d0907396f05fb2d217c57cc14a2f9b0/clients.json)四包浅克隆复建通过。设备不变。

* [#1702](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1702) Python 和 Node 在流式恢复时核对服务选定的输出上限。
  同 ID 补查首次确认的上限写入 `q4t_rc6`，流位置不变。[六版 SDK 对照](evidence/serve-output-limit-20261228/README.md)与[工具仓 `8d90387fc`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/8d90387fc1006d354a50c254b2e0269594d120de/clients.json)四包浅克隆复建通过。原任务继续使用签发版本。

* [#1700](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1700) 多轮 Node SDK 项目查询已交付到[工具仓 `06b20eca9`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)。
  [两版 SDK 回放](evidence/serve-project-node-20261228/README.md)确认续答中断时仅有一次工具读取，能力文档原文校验挡住了两类错误。配套工作区保留验收桥接，设备登记与四个客户端包不变。

* [#1698](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1698) Python 和 Node 已在交付工具及轮询前分别校验模型与托管工具用量，完整回放核对原终态。旧响应可缺省工具用量。
  [六版 SDK 与三包对照](evidence/serve-tool-usage-20261228/README.md)通过，[工具仓 `6dcc3c09d`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6dcc3c09d0a2298c9730008049db7a0b1cf50a1d/clients.json)四包已复建。首帧用量异常不会绑定空游标，Python 扩展投影与精确十进制原件已复核。设备登记不变。

* [#1696](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1696) 已在工具交付前核对跨轮省略回执并恢复前台 JSON 创建后的流式查回。
  [六版 SDK 对照](evidence/serve-turn-client-20261228/README.md)和三包项目查询通过。[工具仓 `2bab9c374`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/2bab9c374916bc2f52f37aeb447ee749ebebd7c2/clients.json)四包浅克隆复建通过。已覆盖后台轮询和子代理等待。旧版不能读取 `q4t_rc5`。

* [#1694](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1694) 为普通和 beta Responses 增加了跨轮省略回执。
  只返回本客户可见的推理 ID，沿用旧队列原始投影。Thor 实测四次生成，另验原键查回和重启续流。
  已复核输入语义索引的五处来源摘要。[短验回执](evidence/serve-input-transformations-20261228/README.md)已列入主备核验条件，rev800 未验该组合。

* [#1692](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1692) 读取器已补后台选项检查，非法原件在交付工具和访问 SDK 前拒绝。
  [三包对照](evidence/serve-background-client-20261228/README.md)通过。[独立工具仓 `4d9eabf22`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/4d9eabf22ce7c6a3a3cc7acc1ec5cc61a8b55551/clients.json)四包已在浅克隆复建。rev798 不接收新字段。

* [#1690](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1690) 的 Responses HTTP 创建已在源码支持 `background_options`。
  Thor 候选完成两种后台窗口和一次前台生成，按原键查回与冲突拒绝均通过。
  rev798 不接受该字段。rev800 此项组合仍需验收。[L2 记录](evidence/serve-background-options-20261228/README.md)已列入下一批主备核验条件。

* [#1688](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1688) 修复 Python 包装器仅在 SDK 副本暴露请求头时操作中途读取新配置的问题。
  四版 SDK 的 Batch、Evals、Responses 已通过原场景复核。[三包核验](evidence/serve-client-dependencies-20261228/README.md)完成。
  [工具仓 `b37c6143d`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b37c6143d770b8d35dcbf13a80922596dcfb15c2/README.zh-CN.md#batch-结果与-evals)提供独立源码和校验清单。
  四包从公开主线浅克隆复建一致。单轮包更新读取器，续答和项目标题包还更新写入助手。
  两轮查询包 158 项 Python、50 项 Node 回放通过。设备登记不变。

* [#1686](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1686) 已在[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/a3deb78f2f8267d0f9c20cf7c2f3610ecd827062/README.zh-CN.md#写入失联后先核对)交付离线恢复查询及 20 种首次发送方法。
  [逐项复核](evidence/serve-client-guide-20261228/README.md)覆盖六版 SDK、普通和 beta 目标。四个独立包和设备登记不变。
  历史验收与发行脚本按[原提交或匹配的工作区](DEVELOPMENT_WORKSPACE.md#原路径与回退)复核。

* [#1684](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1684) 读取器源码已检查原语音选项、音频事件和预算中止。
  已修复完整流首段音频过早与 Python SDK 扩展字段漏检。
  [六版 SDK 1,360 组离线对照](evidence/serve-speech-contract-20261228/README.md)和三包回放通过。
  已核对[工具仓 `4bffe1b9a`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/4bffe1b9a2fa1a4a8113206c40ceaa6c0ad3ee41/clients.json)四套客户端和[前版恢复要求](evidence/serve-speech-contract-20261228/README.md#恢复前检查)。设备登记不变。

* [#1682](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1682) 修复登记升级后离线 SDK、单次指南和 Responses 错误查询失败。
  [恢复矩阵](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)保留 rev794 的方法声明，另查当前登记。
  9,150 条恢复记录和 120 条建议未变。发行回执变更会触发离线复核。

* [#1680](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1680) 补齐 Responses 续流及完整重放的填充选项。
  在交付工具和查回前核对流式设置、种子、超时与取消参数。[六版 SDK](evidence/serve-stream-options-20261228/README.md)及三包对照通过。
  已核对[工具仓 `f0a38f566`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/f0a38f566d0c9ea1ca40cf814cebad5b540abd76/clients.json)四套客户端和[前版恢复要求](evidence/serve-stream-options-20261228/README.md#恢复前检查)。设备登记不变。

* [#1678](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1678) 已补充 Python、Node 的图像上下文检查。
  使用本轮用户直接提交及提示展开的图像，核对自动选项和显式开关，保留已见策略。[六版 SDK 和跨语言断点](evidence/serve-image-policy-20261228/README.md)通过。
  独立评审在部分选项下复现双图终态缺少策略仍派发的问题。两端已修复。
  [工具仓 `a5a0729f0`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/a5a0729f06975bef0c660d8541057ef845a4aec3/clients.json)的四包已按更正后的源码核对。
  新任务见[客户端清单](DELIVERY_QUEUE_2026-12-12.md#已核验的源码与独立客户端)。
  旧任务保留签发客户端，旧版无法恢复 `q4t_rc4`。设备登记不变。

* [#1676](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1676) Python 和 Node 读取器核对本地历史与返回结果中的媒体。
  保留合法的历史截图隐藏。流中已见错误结果时停止补查。[六版 SDK 回放](evidence/serve-history-contract-20261228/README.md)通过。
  评审复现了结果事件已完成但未带 `output` 时仍会补查的问题。两端已补上检查，三套引擎归档已复核。
  [工具仓 `8e785e658`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/8e785e6589664e01c27ebe3902966d0866deb2f7/clients.json)的四套客户端已用干净检出核对。
  新任务见[当前客户端](DELIVERY_QUEUE_2026-12-12.md#已核验的源码与独立客户端)。原操作保留对应版本和断点，设备登记保持不变。

* 前版 [#1674](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1674) Python 和 Node 源码已在 Responses 交付和恢复前检查提交的函数及自定义工具结果。
  [六版 SDK 回放](evidence/serve-result-media-20261228/README.md)通过。[工具仓 `d6e418130`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/d6e4181305e93e80b32112ef10394db74461c69f/clients.json)核对四套客户端。
  普通和 beta 续读反例均核对具体的媒体错误与原断点。相关 Python 651 项、Node 619 项通过。
  旧任务保持原签发包与操作记录，恢复前另查工具结果的媒体来源。

* [工具仓 `d80bb6ffd`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/d80bb6ffda73ddfd45906fdeb95eb425a16e02c1/README.zh-CN.md#缓存分组与视觉查询) 独立提供缓存分组与视觉查询。
  [L1 回执](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/15#issuecomment-8133773197)核对真实分词器、五请求模拟流程及 CPU 视频采样。引擎旧缓存演示已移出，历史操作保留原检出。
  首页和缓存指南变更会触发交接检查。[历史视觉回退](VISION_SERVICE_V1.md#交接与回退)仅适用于原环境。
  视觉硬解码与实际缓存命中另验，设备登记不变。

* [首个查询包 `84f4e842c`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/84f4e842c45a0e96ef591f0dd794da47ae2a5b58/README.zh-CN.md#恢复两轮发行记录查询) 在原有三包外新增[两轮发行记录查询包](SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)。
  新操作按[当前四包清单](SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)取包，客户机另备资料与 Python。旧任务留在原目录。

* [工具仓 `1ba8a6413`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/1ba8a6413d74970d86edc789d1c48a12a6d23be0/README.zh-CN.md#项目查询日志对账与文件分页) 已独立提供[项目查询、通用工具对账、Files 分页和旧函数转换](SDK_METHOD_COMPATIBILITY.md#工具仓源码客户端)。
  这批随源码提供，原四个归档未变。

* 三套独立客户端对原生快照和有输出的精简终态核对 [#1485 用户标识和风格](evidence/serve-response-echo-20261228/README.md)与
  [#1667 缓存字段](evidence/serve-response-cache-20261228/README.md)。六版 SDK 普通与 beta 的离线回放通过。
  原请求冲突时不认领项目工具。取包与回退见[客户端手册](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。

* [#1491 首版依赖边界](ARCHITECTURE.md#生产依赖边界)已落实到本机托管包。管理程序、工作区和默认 Shell 使用 C/C++。仅隔离执行用户程序时可用 CPython 或 QuickJS。OpenSSL、GStreamer 等原生库暂留，逐项自研替换仍待完成。

* [#1655 原生主备设备交接](evidence/native-device-20261228/README.md)已完成。管理员核准的两包通过[托管工具业务](evidence/native-control-rebind-20261228/README.md)和[故障切换、耗尽保护与媒体](evidence/native-pair-recovery-20261228/README.md)。停机登记完成后核对旧周期检查点和客户状态。未启动生产模型。

* [常规容量及六向接续](evidence/native-admission-20261228/README.md)保持原门槛。[原容量试验](evidence/native-capacity-proof-20261228/README.md)沿用旧 Live 参数且未调用通话程序。新试验已核对三项新摘要，旧实测仅按原业务范围复用。

* [独立客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)与服务程序分别取用。设备不再附带客户端。保留原客户端、旧包与任务账本。只读任务从本批迁回原版没有授权。

* [当前有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)保留全部未完成项。v1 的长稳候选待用户选定，按实际候选核对资格、登记和计划并复查证据盘空间后，由用户执行 24 小时运行。维护窗口、物理内存硬限制、外部资源、试听和剩余 SDK 组合不计为通过。

* [登记前状态原文](HISTORY_STATUS_2026-12-28.md)保留迁移过程、原回退流程和阶段证据。

## 查找交付差异与历史

[英文首页](../README.md) · [简体中文首页](../README.zh-CN.md) · [双语维护要求](DOCUMENTATION.md#先判断哪项事实变了) · [原生入口和可选 nginx 的依赖](../README.md#license-and-third-party-notices)

[登记前进展](HISTORY_STATUS_2026-12-24.md) · [逐项验收与旧版限制](HISTORY_DELIVERY_QUEUE_2026-12-24.md)

[项目资料查询与回归选择](HISTORY_STATUS_2026-12-20_PROJECT.md) · [上一轮接续记录](HISTORY_STATUS_2026-12-20.md) · [交付和验收快照](HISTORY_DELIVERY_QUEUE_2026-12-20.md) · [更早状态](HISTORY_STATUS_2026-12-19.md) · [日志](log/README.md)
