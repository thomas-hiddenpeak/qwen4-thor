# 35B 普通预填中转存已完成的层

**两版均未采用。** 首块版通过 1K、4K 先导，独立 44K 冷首词慢
620.131 毫秒。跨块版将 44K 冷首词缩短 495.367 毫秒，首条整段缩短
1114.529 毫秒，但保存超过原上限 198.7664 毫秒。保留两份研究提交及全部
12 条流式 HTTP 结果。没有继续数值、检索、五档或自然文本验收。
[追赶同机参考的目标](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
仍开放。Flash、rev800 停机登记和公开程序不变。

## 条件与身份

沿用 Jetson AGX Thor SM110a、CUDA 13.3、g++ 14 Release、
只读 RadixArk `b5e5f103d`、EvalScope 1.12.0。单槽、预填上限 8192、
总长上限 208896。所有实测均显式关闭 MTP，核实请求和实际能力为
`mtp=0`，没有其他投机。每条生成 256 词元。复用 35B 先前的
[普通归一化组合](../qwen4-35b-norm-read-20261231/README.md)，包括工作区复用
与有序投影展开。不使用[合写试验](../qwen4-35b-prefix-groups-20261231/README.md)。
保留通道 FP32 顺序、BF16 KV、真实逐步 Top-K 和完整词表。

| 版本 | 引擎 | 配套工作区 | 程序 SHA-256 |
|---|---|---|---|
| [对照](../qwen4-35b-kv-stride-20261231/README.md) | `c28b7c890cb05165d68af79f376fa8be10b3450f` | `9a8bc55415f7993db083fb53d0ff6e45d406b520` | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` |
| [首块](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/f558bf0355a86b209e913c4bd68845a1238a2637) | `f558bf0355a86b209e913c4bd68845a1238a2637` | `6ea24751591c38ac988736c23b99b92ac6c05ff8` | `a5a9870d14f682200202ed458b33d869d51401a56f9753c88097ee830e5e064d` |
| [跨块](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/29dde2e1b0b790b6f76f4d9021e6a4d0b6224800) | `29dde2e1b0b790b6f76f4d9021e6a4d0b6224800` | `b56574869665c18ad214d3f423727bdbfeae3b2e` | `5f8be1d1d5acd0354135d4a8a28bc7eb1fbc228187e13e9c8522ab58f73b4b3b` |

两版均从 `bb854877a` 起步，实测工具为 `d6078bc54`。
按[首块计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249630790)
和[程序记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249720157)
先做 1K、4K，达标后单独启动 44K。发现此前未覆盖跨块续算后，
[跨块计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249846412)
和[新程序记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249881600)
规定先做独立 44K。未通过即停，两版的短档结果不能互认。

## 客户端判定

首词取 1K 无缓存三条中位，4K 和 44K 取各自首条未命中。解码逐条
用 255 除以整段与首词之差，再取中位。整段中位包含重复前缀的两次命中。
提示文本和输出文本的摘要、输入输出词元数及终态逐条相符。
下表为秒及词元每秒。

| 实际输入 | 版本 | 首词 | 解码中位 | 首条整段 | 整段中位 |
|---|---|---:|---:|---:|---:|
| 1006 | [对照](../qwen4-35b-kv-stride-20261231/pilot-kvstride.json) | 0.946303 | 32.8947 | 8.787447 | 8.697483 |
| 1006 | [首块](pilot-waves.json) | 0.932013 | 35.0701 | 8.278239 | 8.203454 |
| 4075 | 对照 | 3.792240 | 31.6230 | 11.873488 | 8.300996 |
| 4075 | 首块 | 3.659449 | 33.7669 | 11.189915 | 7.789055 |
| 45050 | [独立对照](../qwen4-35b-kv-stride-20261231/cold-kvstride.json) | 41.245019 | 31.4937 | 49.420232 | 9.199083 |
| 45050 | [首块](cold-waves.json) | 41.865150 | 33.7950 | 49.388685 | 8.660461 |
| 45050 | [跨块](cold-latewave.json) | 40.749651 | 33.7114 | 48.305704 | 8.676015 |

各档解码中位至少提高 2%，未命中首词不增、首条和中位整段均缩短，
短档还要求每条整段缩短。44K 另要求保存不超过 1911.2056 毫秒。
[首块短档](pilot-waves-result.json)解码提高 6.61%、6.78%，六条整段缩短
480.85～683.57 毫秒。[首块长档](cold-waves-result.json)解码提高 7.31%，
首词增加 1.50%，停止。[跨块长档](cold-latewave-result.json)解码提高
7.04%，冷首词和三条整段均缩短。第三条命中首词增加 9.09 毫秒。
实际保存 2109.972 毫秒超过上限，即使首词更快也不能采用。不能将组合收益
归于单个算子，也不能用五档中的另一条较慢对照替代独立长档。

### 流式分片复查

[采集器](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/d6078bc54d768ddf70c3492005cd360fb79afb90/engine/tools/evalscope/run_acceptance.py#L741)
对完整输出文本的 UTF-8 字节取摘要。公开回放用这个摘要核对文本。
另在本机按响应 ID 从原始 EvalScope 数据库逐条核对 9 条对照和 12 条候选。
每条去掉角色和结束事件后有 256 个非空内容分片。逐片字节、拼接文本摘要
及结束原因匹配。原始数据库未公开。

交叉核对 `tiktoken.model` 与 `tokenizer-compat/` 中的 `tokenizer.json`、
`vocab.json`，248044 个普通词元的字节与编号一一对应。
本组每片均可直接查到一个普通词元，无特殊词元或替换字符。按发送顺序
将每条的 256 个查表编号写成无符号小端 32 位整数，再取 SHA-256。
同档的对照与候选一致。该检查只反映本次客户端观察到的分片，
没有直接采集模型内部的 ID，也不假设其他请求逐词元分片。

| 实际输入 | 分片查表编号的 SHA-256 |
|---:|---|
| 1006 | `fd8af910129514660e026c41dca2b0a6de20c1a891b0c16b89b131ae35fcbab6` |
| 4075 | `39f6258ea8e44e3c62cfa05fce196dd788c31c6e3317426dbd2841e1eae98d1b` |
| 45050 | `f6074725c5958745d3cde5f624b9a53293e0a5a7b575682bb641f3524c80b92a` |

## 状态保护和测量边界

每个共享池 RAM 上限 32 MiB，含一个 8 MiB 中转区，SSD 上限 8 GiB。
仅 30 层 GDN 和一层 PLE 可变状态就有 64,536,576 字节。研究版持有模型锁
和槽位，在一个非阻塞读回流上复用原缓冲，保留原始文件顺序、补齐、
逐块摘要和隔离写入。只覆盖单槽普通文本冷未命中、一次共享写入、无私有
会话及草稿的请求。单次到达保存点的预填块至少 1024 行。已有超长 KV
分段准备路径不使用这些事件。

1. [首块 4K](pilot-waves-modes.json)按第 12、24、32、36、39 层的完成事件
   依次读回，主序列提交前传输 151,360,512 字节。写入总量含对齐
   161,087,488 字节。2191.812 毫秒保存窗口中包含 1792.575 毫秒事件等待。
   [首块 44K](cold-waves-modes.json)未用层事件，集中保存从对照的 622.170 增到
   1706.033 毫秒。
2. [跨块 44K](cold-latewave-modes.json)的最后一个前缀块续算 4089 行。
   第 24 层完成才进入共享池，随后等待第 28、32、36、39 层。参照
   [已有层保存口径](../qwen4-35b-layer-save-20261231/README.md)，先等首批数据
   可用 595.847 毫秒，随后保存 2109.972 毫秒，后者含其余事件等待 118.268
   毫秒和序列提交。两个窗口合计 2705.819 毫秒。早期读回 1,024,620,288
   字节，总写入 1,131,880,448 对齐字节，池计费 1,131,884,544 字节。
   两次命中均恢复 45,049 词元。

两版都在默认流完成、主序列提交、位置和完整历史复核后才读最后一层和
三行位置状态。请求失败或取消不发布。计时与预填的 GPU 工作重叠，
客户端延迟保留所有等待。记录不能区分磁盘、驱动与调度的因果。
[短档](pilot-waves-lease.json)、[首块长档](cold-waves-lease.json)和
[跨块长档](cold-latewave-lease.json)各自全程独占，限时 520、320、320 秒，
实际约 109.14、101.94、101.07 秒。109、102、101 次 NVML 采样均完成。
未发现竞争，不能排除轮询间隔内的短暂影响。三次 CUDA 申请峰值均为
31,448,666,400 字节，对照为 31,455,653,408 字节。各次 1289 个预留项全部释放。

## 离线复核与回退

[工具 #178](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/178)
配合[独立工作区](../../DEVELOPMENT_WORKSPACE.md)使用。
运行 `python3 -IB docs/evidence/qwen4-35b-prefix-waves-20261231/verify.py`。
附加 `--check-sources ENGINE_ROOT` 核对源码时，本地引擎仓需包含 `main`、
`codex/35b-prefix-waves`、`codex/35b-norm-read` 和 `codex/35b-row-scratch`
的提交历史。可将证据和工具固定版本一起退回上述起点，无须更换运行程序。

[首个主机夹具](events-first.txt)未接入隔离工作进程入口，打开缓存失败。
按原路径补入工作进程分派并给出绝对目录后，[首块检查](events.txt)通过。
[跨块夹具首次生成](continuation-first.txt)缺少闭合括号，修正后
[两条路径](continuation.txt)均通过。夹具用 CUDA API 替身和真实缓存进程，
用 94 个单字节区间验证事件顺序、提交、拒绝分配、设备错误、取消和恢复，
不能替代 GPU 故障实测。首块版另通过[缓存合同 33 项](contracts.txt)、
[读回流 16 项](stream.txt)和[超长分段转存检查](probe.txt)，这些源文件在
续算修正中未再改动。

重建事件检查时，先把 `record` 设为本目录的绝对路径，在各自的研究源码根
执行。首块使用 `events`，跨块使用 `continuation`。以下只需主机和 CUDA 头文件，
输出目录须支持匿名直接写入。

```bash
set -eu
umask 077
mkdir -p .q4t-work
out=$(mktemp -d "$PWD/.q4t-work/layers.XXXXXXXX")
case "$(git rev-parse --short=9 HEAD)" in
  f558bf035) name=events ;;
  29dde2e1b) name=continuation ;;
  *) exit 1 ;;
esac
flags=(-std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude
       -Itests -Ithird_party -isystem /usr/local/cuda-13.3/include
       -DQ4T_GRAMMAR_PROCESS_TESTS=1 -x c++)
src=(src/server/{cache_io,cache_worker,grammar_process,worker_io_broker,session_cache}.cpp
     src/trace/sha256.cpp src/io/json.cpp)
g++-14 "${flags[@]}" "$record/$name.cpp.in" "${src[@]}" -o "$out/test"
(cd "$out" && ./test)
```
