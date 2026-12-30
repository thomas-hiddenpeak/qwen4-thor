# 35B 单槽投机研究交接

[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732) 的主线仍为
[无投机文字推理](../qwen4-35b-quad-20261230/README.md)。
[首轮](../qwen4-35b-short-20261230/README.md)的有序四行计算慢于无投机。
修正窄投影和超连接调度后，合成短请求的解码已有收益。第二分块延迟、
内存成本、五档与同场景质量尚未收口，研究代码未进入主线。

## 同机流式 HTTP

Jetson AGX Thor，RadixArk `b5e5f103d`，常驻 NVFP4 W4A4 专家，每步
256 选 8，BF16 KV、贪心、单槽。四个研究版本均为全词表 MTP3。
同一合成提示 1,006 输入、256 输出，三条请求，每列独立取中位数。
解码用 255 除以整段减去首词的秒数。分块取自 EvalScope 的首块和后续
间隔，分块与词元数量不保证相等。

| 版本与回执 | 首词秒 | 第一间隔毫秒 | 第二分块秒 | 解码词元每秒 | 整段秒 |
|---|---:|---:|---:|---:|---:|
| [无投机](../qwen4-35b-quad-20261230/pilot-quad.json) | 1.220875 | 42.16 | 1.263032 | 23.677 | 11.990814 |
| [窄投影](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-narrow-20261230/README.md) | 1.425504 | 66.99 | 1.492416 | 35.810 | 8.546348 |
| [提前交付已确定首词](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-first-20261230/README.md) | 1.219862 | 271.93 | 1.491789 | 34.757 | 8.571371 |
| [末行计算](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-last-20261230/README.md) | 1.219903 | 170.50 | 1.389999 | 36.033 | 8.299367 |
| [专家调度](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-group-20261230/README.md) | 1.222509 | 166.76 | 1.389273 | 36.751 | 8.156740 |

只提前交付首词时，第二分块几乎原地不动。末行计算保留全部行的注意力、
KV 和索引，只对需要的输出执行后续层。与前一版比，首词后的第一次等待
缩短 37.30%，CUDA 申请峰值减少 486,578,656 字节。专家调度把四行主验证
中同一专家的输入合并，单行草稿的八个专家改由设备同时提交。
解码仅再增 1.99%，低于[预设 3%](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8218723665)。
该版第二分块仍比无投机晚 126 毫秒。CUDA 申请峰值 36,531,080,344 字节，
比无投机高 5,021,109,880 字节。这里测量程序的申请账，物理内存另计。

四组先导的三条请求均与无投机输出摘要一致。每条请求执行 101 轮，
其中 30、25、11、35 轮接受 0、1、2、3 个草稿，共接受 152 个草稿，
加上每轮一个主模型词元和普通尾部三个词元。最后一版另核对 10 行主模型
输出与状态、四种恢复续写、14 组草稿差分及 79,872 个专家 FP32 输出值。
草稿对照包含缓存、所需残差和首选 ID，未证明全部草稿分数相等。

## 下一步依据

[单独计时](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-group-20261230/diag-group.json)
的每轮均值是草稿 12.25 毫秒、主验证 47.89 毫秒、接受及回填 7.14 毫秒。
若每轮仍产出 253/101 个词元，按 58.62 词元/秒估计，整轮预算约 42.7 毫秒。
主验证单独就已超过这个估算。应优先拆解当前四行路径的主要投影和访存，
同时跟踪第二分块与最长停顿。初版 96.9 毫秒使用更细的插桩，两次数据不能
用来推导内核加速比。

58.62 来自同机 vLLM W4A16 MTP3 的 1K **自然文本**，只作预算参照。
[工具 #75](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/75)
合入的独立工具版 `a8a8b3e5719ffa92eefca4394dc6bd5d0b9db1db` 可用
`python3 -IB tools/qwen4_reference_speed.py RESULTS output.json --frame-timing`
复算 vLLM 分块间隔。输入目录 RESULTS 需包含留存的 vLLM 自然文本流记录。
本次引擎固定的工具版 `229bcd4a1f8e2466541a698fcb9995fb4ad536d1` 无此选项。
本页合成结果不能与自然文本直接算加速比。尚缺研究版的五档、整模型质量、
1K/4K/16K 原始自然请求及同场景 pico-thor 对照。没有部署或长稳结论。

## 核验

研究分支 `codex/35b-mtp-verification` 的回执固定在
`a0f72e2df2f7d6603a08eb7a75906eca10683741`。各目录的 README 给出受测源码、
固定工具、门槛和清单摘要。取回此提交后，可将对应证据目录导出到空的
`.q4t-work/` 子目录，复核清单自身摘要后执行 `sha256sum -c SHA256SUMS`。
[五组逐请求分块](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/a0f72e2df2f7d6603a08eb7a75906eca10683741/docs/evidence/qwen4-35b-group-20261230/frames.json)
保留 q4t 时序和原始数据库摘要。按版本对每列的三条记录取中位数，
把 `gap` 从秒换算为毫秒即可复算上表。摘要无法还原原始客户端数据库。
主线程序、托管 Flash 及 rev800 登记未变。
