# 单次前向计算的诊断事件生命周期

[#1777](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1777) 修复
`RunLayers` 在层循环提前返回时遗留的 CUDA 事件。仅启用分段计时才会
创建事件。以前主计时在创建失败或到达末尾时释放，普通子计时可能在下次
前向计算时继续使用上次的部分记录。显式 QSA 原有独立的早退保护。

现在同一次调用持有主事件和子计时作用域。层、专家和超连接分别使用
线程本地的记录。层循环内提前返回或抛出时只释放，跳过计时汇总和等待。
正常完成层循环后先报告子计时，再处理主干输出与输出头。输出头返回失败时
仍按原路径同步主计时并传递失败状态。
保留 QSA 的中止标记、创建主事件失败时的原错误，以及已有独立调用入口。
本次不改变模型数学、缓存、解码策略、推理失败处理或默认诊断开关。
运算位置、视觉前缀和序列状态代码未变。核对生产程序仍链接
`__wrap_cudaEventDestroy` 和 `__wrap_cudaEventSynchronize`，事件销毁和同步
继续受[生产清理边界](../../../cmake/CudaCleanupBoundary.cmake)保护。
据此更新[服务输入清单](../../serve-input-semantics-v1.json)中模型源码的摘要。

## 主机故障注入

在 Thor 上以 g++ 14 编译[原生测试](../../../tests/forward_timing_owner_test.cpp)。
使用 CUDA 类型和本地事件计数替身，不链接 CUDA 运行库。在引擎根目录运行下列命令。

```sh
mkdir -p .q4t-work/timing-test
g++-14 -std=c++23 -Wall -Wextra -Werror -I. -Iinclude \
  -isystem /usr/local/cuda/include tests/forward_timing_owner_test.cpp \
  -pthread -o .q4t-work/timing-test/timing
.q4t-work/timing-test/timing
```

[主机结果](host.json)覆盖全部关闭、34 个创建位置逐个失败、仅主计时中止、
含 QSA 的中途返回、抛出异常、独立工作线程以及下一次成功汇总。
成功创建的事件逐个检查销毁，重复销毁、漏销毁、失败路径等待或状态残留均失败。
故障由测试替身触发，未在设备驱动内制造故障。

## 一次真实前向序列

按[事前范围](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1777#issuecomment-8244804554)
对 Thor SM110a 上的 35B RadixArk `b5e5f103d` 做一次普通流式请求。
独立 Release 构建无警告。模型只读，单槽，开启四个诊断开关，
命令和实际能力均关闭 MTP。[程序与输入](http.json)和[源码身份](identity.json)
记录实测版本，与[基线](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)
第一条的提示、完整输出摘要和容量一致。未命中前缀。
不以诊断计时判定性能或整模型正确性。

- [1,024 行诊断](diagnostics.txt)依序覆盖 1 次 1,006 词元预填和 255 次
  单步解码，共生成 256 词元。QSA 只在预填报告，覆盖 10 层。专家细分只在单步报告。
- [独占窗口](window.json)34.77 秒，[36 条查询](queries.jsonl)中
  10 条在请求内，均只观察到本次服务。轮询不排除间隔中的短暂干扰。
  [租约](lease.json)正常结束，1,289 项启动预留全部释放，CUDA 剩余记账为零。
- [配套工作区](../../DEVELOPMENT_WORKSPACE.md)离线执行
  `python3 -IB docs/evidence/qwen4-35b-forward-timing-20261231/verify.py`。
  [文件摘要](SHA256SUMS)和[分级回执](change-validation.json)保留来源。
  源码可回退到 `069ea89b4`。Flash、rev800 停止态登记和公开版本均未替换。

## 相关观测口径

[保存日志](../../../src/server/chat_generation.cpp)打印的是整个池的
[`SessionCache::Bytes()`](../../../src/server/session_cache.cpp)，累计每项逻辑长度
与实际磁盘分配中的较大值。它不能单独表示一次写入量。只有分段计时中的
`SessionSaveTiming::disk_bytes` 逐块统计有填充的写入长度。
[历史 200K 诊断](../qwen4-35b-prefix-io-20261231/worker.json)中该项为
4,916,412,416 字节，分配量为 4,916,416,512 字节。后续批次若只保留
累计计费，则不能据此直接推算存储带宽。原始测量和客户端耗时判定保留。
