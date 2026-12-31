# 无投机 35B GDN 输入权重的八行交错

**1K 首词和解码未过，停止。** 不合入[研究实现](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/1c4b187f23e186eef7c13b4bbcbed332ea2b8e2c)。
[计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8243777940)
要求各档解码中位至少提高 2%，未命中首词不增加，首条整段和整段中位均缩短，
输出、缓存、资源及监控合同满足。没有补样、追加计时或执行 44K、数值、
检索、五档和自然输入验收。主线仍以[严格版](../qwen4-35b-prefix-burst-20261231/README.md)
对比同机无投机参考。Flash、rev800 停机登记和公开版本不变。

## 普通 HTTP 先导

Jetson AGX Thor SM110a，CUDA 13.3，Release，只读 RadixArk `b5e5f103d`。
EvalScope 1.12.0，流式单槽、预填 8192、上限 208896。双方显式 `--no-mtp`，
[生效能力](pilot-gdnstripe-modes.json)同为 `mtp=0`。每档三条请求，
[六条记录](pilot-gdnstripe.json)的输入、输出摘要及缓存路径与
[严格对照](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)逐条对应。
每条正常生成 256 个词元，普通解码吞吐按 255 除以整段与首词的秒差计算。

| 指标 | 1K 严格 → 八行 | 4K 严格 → 八行 |
|---|---:|---:|
| 未命中首词 s | 0.950847 → 0.959247 | 3.840469 → 3.839904 |
| 普通解码中位 词元/s | 31.2421 → 31.7154 | 30.1226 → 30.8524 |
| 首条整段 s | 9.187916 → 9.039517 | 12.351532 → 12.172345 |
| 整段中位 s | 9.119774 → 9.022361 | 8.698847 → 8.514033 |

[逐条判定](pilot-gdnstripe-result.json)中，1K 实际输入 1006，三次未命中
首词分别增加 11.00、8.40、9.31 毫秒，取两组中位之差为 +8.40 毫秒。
4K 实际输入 4075，首条未命中首词缩短 0.56 毫秒，保存 4074 词元用时
117.183 毫秒。随后两次复用，首词分别增加 8.86、23.17 毫秒。
普通解码中位增幅分别为 1.51%、2.42%。六条整段缩短 82.55～184.81 毫秒。
各一次启动，共用历史对照，不能据微小差值认定存在稳定优势。

CUDA 申请峰值均为 31,455,653,408 字节。候选 1289 项预留全部释放，
销毁后计费、存活、待处理与未知字节均为零。[独占租约](pilot-gdnstripe-lease.json)
持续 113.24 秒，113 次监控查询正常，未报告竞争。轮询不能排除短于采样间隔的干扰。

## 改动和判断

[上一轮计时](../qwen4-35b-hc-split-20261231/README.md)中，单步 GDN 输入比
严格版快，输出更慢。本轮从严格主线出发，GDN 输出、两个窄门和超连接矩阵
均为原行主序。仅在加载时将 QKV 与 Z 的 BF16 设备副本原位重排成
`[N/8, K/8, 8, 8]`，无需压缩、第二份矩阵或预填时展开。每个线程块读齐
八行再覆盖，调试导出还原顺序。单行输入投影的每个线程预取并消费自己的两槽
数据，窄门仍按单位步长取包。多行保持主线共享区和标量乘加顺序。
另沿用[预填递推的列映射](../qwen4-35b-gdn-xor-20261231/README.md)。
BF16 KV、完整词表、逐步真实 Top-K 及 FP32 有序累加要求不变。

该组合没有独立还原成本，1K 首词仍未过。不能用还原一个因素解释各轮结果，
也不能从中分离布局与递推的贡献。暂不继续换交错宽度。后续优先考察有序投影
的计算吞吐。只有能同时减少单步读取和多行计算成本的新证据才重开该路线。

离线核对原位映射、分块尾行、共享区、异步两槽、递推树及研究源码。
编译的单行交错核每线程 148 个寄存器，每块 9216 字节共享区。两种多行写回
均为 128 个、50176 字节。所查五个内核栈和局部内存均为零。静态覆盖及六条
输出相同不能代替设备逐位差分和全模型质量验收。

## 复核

| 身份 | [先导前冻结记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8243818402) |
|---|---|
| 父提交 | `6566fc11ab88197389066b0ce19f91a12ca7ee85` |
| 工具 | `547990112951168c55561677a73c3cf77caca84d` |
| 严格先导程序 SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` |
| 研究分支 | `codex/35b-gdn-stripe`，提交 `1c4b187f23e186eef7c13b4bbcbed332ea2b8e2c` |
| 研究工作区 | `b3b76b5d8395802e4c5941835e294ba0408bf14b` |
| 候选程序 SHA-256 | `b8bab2441770af624f98c626ddd1801e7baa97b25b7e331d2c1e1937ecd9fa8d` |
| 构建缓存 SHA-256 | `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e` |

按[开发工作区](../../DEVELOPMENT_WORKSPACE.md)准备含
[工具 #151](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/151)
的配套目录。保留研究提交时可加 `--check-sources ENGINE_ROOT`。
有 `DIR/gdnstripe-program/q4t` 和 CUDA 13.3 时可加 `--programs DIR`。

```bash
(cd docs/evidence/qwen4-35b-gdn-stripe-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-gdn-stripe-20261231/verify.py
```
