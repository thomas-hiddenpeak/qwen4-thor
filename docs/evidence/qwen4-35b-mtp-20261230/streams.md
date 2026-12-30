# 35B 单槽投机的自然文本对照

[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732) ·
[上一轮合成先导](README.md) ·
[主线无投机](../qwen4-35b-quad-20261230/README.md) ·
[本轮研究回执](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/1823a76b19fe0deab5e1d12f75d9c5be91c7e415/docs/evidence/qwen4-35b-bonus-20261230/README.md)

仅研究分支使用显式单槽完整词表 MTP3。主线仍用 `--no-mtp`。
本轮在同一台 Jetson AGX Thor 上重放 vLLM 先前实测的 RadixArk
`b5e5f103d` 自然阅读请求。各档 5 个不同提示，前 2 条预热，后 3 条
分别取各列中位数。15 条均预检输入 ID，完整输出 256 词元，用量及终态
一致。原始输入逐条对齐 vLLM，输出摘要逐条对齐无投机 q4t。

| 输入 | 程序 | 首词秒 | 第二分块秒 | 解码词元每秒 | 整段秒 |
|---:|---|---:|---:|---:|---:|
| 1K | vLLM MTP3 | 0.278 | 0.331 | 58.620 | 4.630 |
| 1K | 主线无投机 | 1.214 | — | 23.703 | 11.973 |
| 1K | 研究版 MTP3 | 1.217 | 1.312 | 37.521 | 8.014 |
| 4K | vLLM MTP3 | 0.975 | 1.027 | 59.600 | 5.256 |
| 4K | 主线无投机 | 4.824 | — | 22.464 | 16.197 |
| 4K | 研究版 MTP3 | 4.977 | 5.051 | 35.104 | 12.360 |
| 16K | vLLM MTP3 | 3.906 | 3.953 | 58.602 | 8.252 |
| 16K | 主线无投机 | 20.261 | — | 22.675 | 31.503 |
| 16K | 研究版 MTP3 | 19.851 | 19.919 | 35.370 | 27.061 |

按客户端非空分块计时，解码为 255 除以首末分块间秒数，整段计至 DONE。
旧记录缺少第二分块。q4t 使用 W4A4、BF16 KV、逐步真实 256 选 8、
按需 PLE 和正常 EOS。vLLM 使用 W4A16、常驻 PLE 和忽略 EOS。
均无前缀命中。q4t 的 4K、16K 研究请求均有前缀写入。研究版与无投机
使用 8,192 和 4,096 预填块，上下文容量均为 17,664。CUDA 申请峰值分别为
31,619,387,288 与 25,800,582,944 字节。没有单独隔离预填块大小影响。

研究版整段比无投机缩短 14.10%～33.07%，4K 首词增加约 153 毫秒。
两端接受率中位数均在五成附近，但 q4t 解码只达 vLLM 的 58.9%～64.0%。
按当前每轮验证提交量和 vLLM 解码速率估算，需要每轮约 42～44 毫秒。
16K 首词中位数与 vLLM 差 15.94 秒，占整段中位数差距的约 85%。
短输入仍需减少主验证开销，长输入应优先优化预填。

## 失败、修正和复核

[无损草稿头](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/4628b737e85d4fddb8fac4918331b4dc8b8424fa/docs/evidence/qwen4-35b-sector-20261230/README.md)
把 1,006 输入的**合成**先导解码提升至 37.64 词元/秒。额外先做一次普通
解码时，三次输出都在前 123 个字符后偏离。已撤回该步骤。
研究引擎 `637de5b1f87e189b0e93f9e8df06530652791e76` 恢复原分组，
只提前发送已确认的下一输入，合成最长间隔从 164.36 降至 98.95 毫秒，
仍高于无投机的 43.31 毫秒。15 条边界请求包括 3 次取消，其中一次
第六块后取消仍收到第七块。未出现成功终态或成功用量，槽位可继续使用。

[工具 #77](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/77)
固定 `0add664e4d89332223565338a3cd2ee063a31b90`。验收时分别检查普通
先行输入、投机提交和普通尾部，保留真实输出校验。工具仓的
`tools/qwen4_reference_speed.py` 加 `--frame-timing` 可复算留存的
vLLM 原始分块。按上方研究回执的清单核对
[natural-bonus.json](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/1823a76b19fe0deab5e1d12f75d9c5be91c7e415/docs/evidence/qwen4-35b-bonus-20261230/natural-bonus.json)，
筛选 kind 为 measure 的行，与[原无投机记录](../qwen4-35b-quad-20261230/natural.json)
按 length 和 index 对齐。原始提示和模型留在设备上。

此交接仅更新文档与验收工具版本。研究版的质量、五档和同场景
pico-thor 仍待验证。生产程序、Flash 主备、rev800 STOPPED 均未变更。
