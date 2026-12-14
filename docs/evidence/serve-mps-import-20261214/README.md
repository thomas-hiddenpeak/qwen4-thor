# 外部 CUDA 存储导入失败后的占用

2026-12-14，Thor 上两次独占 GPU 租约，未加载模型。直接 CUDA 进程创建并写满设备存储，通过 POSIX 文件描述符转给受私有 MPS 限制的另一个进程。每次只传一块，程序关闭发送和接收的描述符，解除映射并释放全部成功取得的 CUDA 句柄。未把失败调用的未定义输出当作有效句柄。

## 观察

在 256 MiB 客户端额度下，初始余量为 111,862,832 字节。首次试验中 16 MiB 导入、双向写读和释放成功。128 MiB 在 `cuMemImportFromShareableHandle` 返回 CUDA 错误 2。同一 PID 随后可再次使用 16 MiB，客户端余量也回到初值。直接进程却在下一次申请前少看到 135,778,304 字节的全局可用量。于是增加了一次带关闭对照的定位试验。

| 定位试验中已完成的操作 | 256 MiB 档客户端 NVML 增量 | 512 MiB 档客户端 NVML 增量 |
|---|---:|---:|
| 关闭描述符，未调用导入 | 0 | 0 |
| 第一次 128 MiB 导入 | 128 MiB | 0 |
| 第二次 128 MiB 导入 | 256 MiB | 0 |
| 第三次 128 MiB 导入 | 384 MiB | 0 |
| 16 MiB 成功并释放 | 384 MiB | 0 |

256 MiB 档的三次大导入都返回错误 2，客户端报告的余量一直为 111,862,832 字节。客户端的 NVML 计量从 105,598,976 增至 508,252,160 字节。512 MiB 档三次均成功，导出方解除映射并释放后，导入方还能读回写入的首尾字节。释放前其余量仍扣除 128 MiB，释放后恢复。各进程在前六个检查点的设备描述符计数均保持不变。

表中使用每个观察区间的最后一次采样。第三次失败区间先出现 374,034,432 的旧值，再出现 508,252,160。两者都在[完整计量](observations.json)中。另取直接进程的 CUDA 余量减去同次 Linux `MemFree`，仅用于比较本次差值变化。紧限额组较自身基线分别下降 128、256、384 MiB，宽限额组各次为零。客户端退出后，两组差值相同，私有服务器仍然存活。服务器也退出后两组仍相同。该差分没有被用作通用的物理内存计量公式。

## 部署含义

- 此处存在超额拒绝后持续到导入进程退出的计量增长。客户端自报余量与一次 OOM 不能证明所有资源已释放。现有证据不足以确定驱动内的具体引用或精确物理页数。
- rev782 的两个 q4t 主 ELF 均未直接链接该导入符号。两套阳性对照探针均能识别该符号。主线的三个计算源码目录未检出它。此前两次带 127 个公开 API 跟踪的文本业务也未观察到该调用。检查不能排除库内部行为、动态解析或其他业务路径。[程序身份](audit.json) · [既有业务路径](../serve-mps-aggregate-20261213/README.md)
- 如后续接入外部设备存储，须在调用前有可信的大小与额度约束，验证拒绝路径及完整释放。无法证明的导入需在可独立清理的受限进程中完成，并验证退出后的回收和核心业务连续性。整服务硬上限仍需覆盖驱动及并发进程，保留 R08。未在服务中新增强制依赖或基于 NVML 的停模行为。

## 复核及复现

离线执行 `python3 -IB docs/evidence/serve-mps-import-20261214/verify.py`。该脚本复核两份租约、登记身份、直接链接符号、历史采集、两档回收及六组记录变异。校验失败或外部干扰的测量不可用于内存结论。轮询有采样间隔，无法排除更短的干扰。[原始记录及首次探针源码](runs.tar.gz)

在对应提交的设备上，使用空的结果目录执行下列定位试验。构建目录参数需指向保存当前登记状态的真实构建根目录。设备登记必须与发行回执相符。若工作区仅用于开发，请单独指定登记所在的构建根目录。

```bash
set -eu
s=tools/serve_cuda_quota_integration
r=build/vmm-import-replay
mkdir "$r"
g++-14 -std=c++23 -Wall -Wextra -Werror -O2 -I/usr/local/cuda/include \
  -L/usr/local/cuda/lib64 -Wl,-rpath,/usr/local/cuda/lib64 \
  "$s/vmm_import.cpp" -lcudart -lcuda -o "$r/probe"
python3 -IB tools/evalscope/gpu_exclusive.py --compute-backend nvml \
  --nvml-session --inherit-lease --output .q4t-work/vmm-import-replay/lease -- \
  python3 -IB "$s/vmm_import.py" --probe "$r/probe" --build build \
  --issued docs/evidence/serve-inference-contract-release-20261214/issued.json \
  --output "$r/observations"
```
