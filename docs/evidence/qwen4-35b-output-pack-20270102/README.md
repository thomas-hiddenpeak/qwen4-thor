# 35B 普通推理的输入分区和输出权重

[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732) 延续
[同机时间线和首批先导](../qwen4-35b-ordinary-flow-20270102/README.md)。
同一台 Jetson AGX Thor、SM110a、RadixArk `b5e5f103d`，工具
`6867ee39dee29e1b0f99dac20929088421a20ae2`。研究对照为
[共享专家版](../qwen4-35b-ordinary-flow-20270102/pilot-side.json)，
另逐条核对[严格版](../qwen4-35b-ordered-prefix-20270101/pilot-ordered35.json)。
仅在研究分支启用 `Q4T_STUDY_GDN_PAIR=1`。未更改主线、Flash 和 rev800。

EvalScope HTTP，单槽 4096/208896，关闭投机，每档三条贪心流各输出 256。
1K 实际 1006 词元，三条冷首词取中位。4K 实际 4075，首条冷启动计时，
其余两条命中 4074 行。解码与整段中位计入同档所有请求。
这些输入和缓存条件只适用于短档先导，不能填入三档无命中对照。

## B6 · GDN 分区

[事前约定](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8302449214)。
`8a091a15c` 每组至多 1024 行、3072 列，先筛查再重算。32 MiB 的
L2 容量来自既有 16K 轨迹的 TARGET_INFO_GPU。每组 BF16 输入加权重最多
16 MiB，另有 6 MiB 输出。4096 行时每次从两次提交变为 32 次。
没有缓存命中与总线实测，无法从时延变化判定具体原因。

| [六条 HTTP](pilot-panelflow.json) | 冷首词秒 | 解码词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---:|---:|---:|---:|
| 1K | 0.807465 | 38.4327 | 7.523820 | 7.442432 |
| 4K | 3.143783 | 37.8391 | 9.936926 | 6.989396 |

对共享专家版，冷首词多 7.438、51.773 毫秒，首条整段多 83.111、
90.367 毫秒。两档都未达到冷首词缩短 1% 且首条整段缩短，**撤下**。
[配置与退出](pilot-panelflow-modes.json)及[分片](fragments-panelflow.txt)
核对通过，计费峰值 30456303904 字节。104 次[监控](pilot-panelflow-queries.jsonl)
仅见本次进程，首尾空闲。秒级采样不能排除间隔内的干扰。

HTTP 后进行有序投影差分。第一次[退出](probe-panelflow-lease.json)
为 COMMAND_FAILED，完成[16 例](probe-panelflow.json)后触发
[原夹具](panelflow.cu.in)的宿主 512 行上限。保留原件，按
[修正范围](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8302507158)
调整[夹具](panelflow-rest.cu.in)的行数上限并只执行[余下 35 例](rest-panelflow.json)。
覆盖 1025、2051 行、密集重算、跨 QKV/Z 分界和三种投影宽度。
两次分别采样 7、8 次，首尾空闲。共 124753920 个 BF16 输出逐位相同，
带与不带跟踪的写入、独立标志重算、反例和保护区通过。经验筛查
仍未证明任意输入等价。未补跑 HTTP。

## C7 · 直接解包输出权重

[方案与门槛](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8302542044)。
已有 16K 记录的最后 225 步中，64 个块的 ProjectWide 平均每步 41 次，
累计 3.209 毫秒。研究版 `293d1892a` 改动其中 40 个注意力输出矩阵。
沿用 GDN 输入的指数差值和原始位存储，形状为 2048×4096。仅改设备上的
权重副本。不能缩小则不写回，单行读取时解包，多行先还原到原工作区。
40 个矩阵从 671088640 字节编码到 512782208 字节，少 23.59%。
原有分配不变，未测物理带宽。加载时另有逐层同步，不计入 HTTP。

| [六条 HTTP](pilot-outpack.json) | 冷首词秒 | 解码词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---:|---:|---:|---:|
| 1K | 0.803970 | 37.9620 | 7.626333 | 7.521206 |
| 4K | 3.157852 | 37.3670 | 10.103027 | 7.071865 |

对共享专家版解码降低 2.266%、2.125%，整段中位增加 150、150 毫秒。
对严格版提高 1.275%、1.333%，均未到 2%。**停止晋级**。
[分片](fragments-outpack.txt)和[资源](pilot-outpack-modes.json)核对通过。
独占采样 104 次，后续差分 4 次，首尾均空闲。

[原生差分](output.cpp.in)按单张量只读载入实际矩阵，不启动推理模型。
[40 层回执](probe-outpack.json)的编码字节合计与服务日志相同。
335544320 个 BF16 复原值及每层 1、2、129 行的 10813440 个投影输出，
分别与权重原件和逐通道有序实现逐位相同。包含全部 BF16 位型的构造输入、
无法缩小与暂存不足的原样回退、重叠与非法尺寸拒绝、首尾保护区均通过。
