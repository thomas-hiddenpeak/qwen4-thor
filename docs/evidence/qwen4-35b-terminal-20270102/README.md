# 35B 普通推理的跨算子依赖

## C13 · 超连接投影后激活与共享专家就绪

[合测条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8304390789)
和[候选 90b9850c0](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/90b9850c00462722ed164247a4819036a62f25af)。
复用[两份 16K 轨迹](../qwen4-35b-lattice-20270102/README.md#c--普通解码每步的-gpu-空档)
的最后 225 步，按相邻有效词表结束之间的内核名和网格计数。
两版各有 18000 次独立单行激活，[耗时](hc-time.json)分别为每步
0.120649 和 0.125249 毫秒。候选把两种激活放到对应投影的末端，
保留 BF16 舍入和原激活表达式。采集和分段计时仍读取原始投影。
同时复用 [C6](../qwen4-35b-ordinary-flow-20270102/README.md#c6--共享专家提前获得输入)
的就绪事件。合测无法单独归因。

Jetson AGX Thor，RadixArk `b5e5f103d`，工具 `6867ee39d`。研究开关
`Q4T_STUDY_GDN_PAIR=1`。[运行日志摘要](pilot-actpair-modes.json)确认
激活、事件位置、30 层解码视图、单槽及投机关闭。4096/208896，
每档三条、各输出 256 词元。1K 三条冷，首词取中位。4K 首条冷，
其余两条命中 4074 行，首词为 245.197 和 246.036 毫秒。

| [HTTP](pilot-actpair.json) | 冷首词秒 | 解码词元/秒 | 首条整段秒 | 整段中位秒 | 解码增量 | 整段中位变化 |
|---|---:|---:|---:|---:|---:|---:|
| 1K | 0.798475 | 39.0032 | 7.413397 | 7.339892 | +0.4143% | −31.001 毫秒 |
| 4K | 3.088383 | 38.4295 | 9.719752 | 6.882440 | +0.6581% | −39.717 毫秒 |

相对[共享专家版](../qwen4-35b-ordinary-flow-20270102/pilot-side.json)
两档解码增量均低于 1%，停止，不补样。相对[严格版](../qwen4-35b-ordered-prefix-20270101/pilot-ordered35.json)，
冷首词缩短 12.50%、13.48%，解码提高 4.05%、4.21%。
六条[流式片段](fragments-actpair.txt)与严格版相同。
CUDA 申请峰值 30456303904 字节，退出清零。[独占](pilot-actpair-lease.json)
内 [110 次监控](pilot-actpair-queries.jsonl)正常。

[独立探针](actpair.cu.in)用候选构建目录的 `hyperconnection.cu` 编译参数
和 `q4t_text_capture` 链接参数，按 CUDA 源码构建。先用 CPU 顺序
`std::fma` 对照 2600 个原始 BF16 结果，再用原 GPU 激活对照
2600 个融合结果，含随机、抵消、舍入中点、饱和、首尾列、预取开启
与关闭、错位拒绝和独立保护区。[逐位通过](probe-actpair.json)。
[无模型独占](probe-actpair-lease.json)内三次查询均正常，未采到计算进程。
采样不能排除间隔内干扰。恢复共享专家版源码和实测程序。
本轮未进入三档自然输入，九项判定保持 0/9。
