# 35B 普通推理分段计时与单行超连接预取

**四槽预取不采用。** 1K、4K 普通解码中位提高 0.084% 和 0.186%，
均未达到预先规定的 2%。4K 未命中首词和整段中位也未通过。仅保留
[研究代码](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/eab7ef2cde0f64d57aeca36efc4ffe6327c3e3a2)
和回执。主线运行时、Flash、设备 rev800 停机登记不变。

## 严格版耗时

[诊断计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8242246758)
使用[已验收的普通推理程序](../qwen4-35b-prefix-burst-20261231/README.md)。
Thor SM110a，CUDA 13.3，Release，RadixArk `b5e5f103d` 只读。
单槽、预填 4096、长度 17664，取 1K、16K 自然文本各第 2 号样本
（`index=2`），与[无投机 vLLM 原样本](../qwen4-35b-staging-20261230/plain.json)
输入一致。每条生成 256 词元，输出摘要与[未开启计时的严格版](../qwen4-35b-prefix-burst-20261231/natural.json)
一致，均未命中前缀。16K 保存 16383 个词元用时 264.991 毫秒。

[诊断回执](profile-strict-current.json)中的服务日志 SHA-256 为
`0b07c2d024f40a67e2468b9d21213d1f2fbb0d55754e39696d13b923bc6ce922`。
核对原件后摘录两行生效模式，回放器另查启动选项与输出。

```text
[q4t][capabilities] requested=text-greedy mtp=0 media=0 max_seq=1
[q4t][capabilities] effective mtp=0 media_allowed=0 vision_loaded=0 max_seq=1
```

| CUDA 事件，毫秒 | 1K | 16K |
|---|---:|---:|
| 预填层合计 | 1018.15 | 15017.15 |
| GDN 输入及输出投影 | 371.04 | 5703.39 |
| 全注意力输入及输出投影 | 100.58 | 1540.07 |
| 超连接上下投影 | 139.53 | 2131.14 |
| 三类投影占预填比例 | 60.03% | 62.43% |
| 单步 GDN 输入及输出投影 | 9.623 | 9.340 |
| 单步超连接下投影含注入权重 | 3.606 | 3.612 |
| 单步超连接上投影 | 1.811 | 1.811 |
| 单步 MoE | 7.063 | 7.258 |
| 单步输出头 | 4.954 | 5.502 |

按 [2063 行计时](profile-strict-current-timing.txt)分别重算。16K 分块为
4096、4096、4096、4095、1，最后一个单词元属于预填。每条单步均值只含其后
255 步。事件改变调度，开启时单步合计均值 37.675、38.670 毫秒。
该组只用于定位，不能据此对外报告解码速度或把某段当作可节省时间。

## 普通解码先导

[预定条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8242361665)
和[冻结身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8242407438)。
单行超连接下投影中，每个输出需要按顺序完成 8192 次 FP32 乘加，主矩阵
只有 256 个输出。配对核同时计算另外 4 个注入门。研究版将两个共享内存槽
改为四个，从提前一片改为提前三片。末尾提交三个空组，保持固定等待距离。
每个输出仍按原顺序处理 1024 个包，再舍入至 BF16。没有改变多行投影、
缓存、BF16 KV、每步真实 Top-K 或词表。配对核编译报告每块共享内存从
6304 增至 11584 字节，每线程寄存器均为 34。资源变化不能单独证明性能因果。

两端均为 EvalScope 1.12.0 流式 HTTP，单槽、预填 8192、长度 208896。
关闭所有投机，核对[对照](../qwen4-35b-prefix-burst-20261231/pilot-burst-modes.json)
和[试验](pilot-hcstage-modes.json)的请求与实际生效模式。
对照复用[原始先导](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)。
[六条试验](pilot-hcstage.json)输入与完整输出摘要逐一相同。
1K 三条均未命中，实际各 1006 词元。4K 各 4075 词元，后两条恢复 4074。
每条生成 256 词元。两端程序请求的 CUDA 峰值均为 31,455,653,408 字节，
1289 项启动预留均释放。此项不代表统一内存实占。

| 档位 | 程序 | 未命中首词秒 | 普通解码词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 对照 | 0.950847 | 31.2421 | 9.187916 | 9.119774 |
| 1K | 试验 | 0.950649 | 31.2685 | 9.181477 | 9.109209 |
| 4K | 对照 | 3.840469 | 30.1226 | 12.351532 | 8.698847 |
| 4K | 试验 | 3.849894 | 30.1787 | 12.321804 | 8.699199 |

[判定](pilot-hcstage-result.json)按每条 255 除以整段减首词的秒数，再取
各档解码中位。每档须提升至少 2%，首条与中位整段均须缩短，未命中首词
（1K 中位、4K 第一条）不得变慢。4K 首条整段虽缩短 29.73 毫秒，
未命中首词增加 9.43 毫秒，整段中位增加 0.35 毫秒。未通过即停止，不再
调节槽数，不追加 44K、数值、质量、五档或跨参考验收。三条样本和复用
历史对照不足以区分微小变化与波动。下一步优先看多行 GDN 的实际计算量。

## 身份与复核

| 项目 | 严格版 | 四槽研究版 |
|---|---|---|
| 源码 | `66a04789c0442a8994dd20195a5697b114c0dcff` | `eab7ef2cde0f64d57aeca36efc4ffe6327c3e3a2` |
| 工作区 | `cd3e9b079b010fd3e7ce7c52dabf3297953ac568` | `b84fa01284095ef5be7484ef9e3d17e324610c37` |
| q4t SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` | `c346fe07c74c15c8da1c809f5e1a81e8a4dc26be632a06544c83e8bd7c982327` |

研究版父提交 `d9b60282fa57826d2cff79be6b8ae063ff63bcd8`。自严格版以来，运行相关差异仅有
前缀哈希头加入协议身份及独立语音构建的条件编译，常规推理未启用该宏。
先导和诊断的程序身份分别保留。[诊断](profile-strict-current-window.json)
独占 51.06 秒，52 次查询。[HTTP](pilot-hcstage-window.json) 独占
114.27 秒，114 次查询。两次 NVML 记录均正常，轮询不能排除采样间隔内的干扰。

使用[独立工作区](../../DEVELOPMENT_WORKSPACE.md)和
[工具 #143](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/143)
合并版 `f68a4f2b658bb4547d79770c74b138235ef582b5`。在配套工作区离线执行以下命令。

```bash
(cd docs/evidence/qwen4-35b-hc-stage-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-hc-stage-20261231/verify.py
```

保留研究提交时可加 `--check-sources ENGINE_ROOT`，保留 `burst-program/q4t`
和 `hcstage-program/q4t` 的父目录且有 `cuobjdump` 时可加 `--programs DIR`。
主机模拟核对槽复用、尾部排空与输出覆盖，无法替代设备数值验收。
