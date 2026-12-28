# Flash NVFP4 双布局验证

[引擎 #1719](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1719) 按 L2 交付源码。
[加载与预算](../../MODEL.md#权重文件布局-观察)基于本机只读模型。程序不提取或另存 PLE，
不会为旧版服务更换模型。回到原权重时直接向新程序传入 `--model-dir` 和完整
SSD-Stream 目录，使用独立的缓存、对象和状态目录。原设备继续用核准的 rev798。

## 模型与程序身份

| 权重目录 | 根索引 SHA-256 |
|---|---|
| Qwen3.8-Flash-Next-NVFP4 | `660414e8300728ba80062e6a3c81cb76a65e2ab136ac9e9ceb450ba0c51c3c0d` |
| Qwen3.8-Flash-Next-NVFP4-SSD-Stream | `aa702aa8cadb463b728cfd6829e172b1124114080231c75712155e2490f8c607` |

这些摘要识别索引。没有对全部权重文件做内容哈希。两个独立本机实例均通过
`service init` 和 `service status`，均保持 [STOPPED](local.json)。
实机 HTTP 使用隔离构建的 `q4t serve`，托管实例没有启动模型。
设备登记核对结果在测试前后相同。

| 回合 | q4t SHA-256 | 启动与业务 |
|---|---|---|
| [首轮](run1-lease.json) | `d7e8db80d23159560d78ca9bad9184f33628c587184539d9a6bdc100feb868cc` | 标准版关闭 MTP，标准版默认 MTP，旧版显式路径 MTP。共 8 条 Chat |
| [预算复验](run2-lease.json) | `8172afd3fa71fd07100d443b0ee6e1bfe51ac117bd8f0059a61c36df12e1f1ed` | 标准版默认 MTP，4 条 Chat |

首轮仍按旧版为标准 MTP 计入 3,355,443,200 字节临时缓冲。复验版根据实际加载方式
按 62,914,560 字节计。两轮设备草稿权重均为 5,214,301,696 字节。普通解码没有
草稿开销，旧版仍使用原缓冲下限，这两条路径沿用首轮实测。预算不代表整机峰值。

## 复核步骤

按[工作区说明](../../DEVELOPMENT_WORKSPACE.md)准备配套工作区。运行
`python3 -IB docs/evidence/flash-nvfp4-20261229/verify.py` 离线核对
[CPU 结果](cpu.txt)、[HTTP 响应、请求、程序身份与日志摘录](observations.json)、
两份租约和本机状态。路径已去掉设备前缀，HTTP 响应保留原始换行和摘要。
核验器在[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/53)。
直接推理和服务不需要它。

- 使用 Thor、CUDA 13.3、GCC 14 的 Release 构建。CPU 测试链接
  `q4t_io`、`q4t_ple`、`q4t_runtime` 和 CUDA 运行库，入口为 `tests/test_main.cpp`。
  用 `Q4T_FLASH_STANDARD_MODEL` 和 `Q4T_FLASH_LEGACY_MODEL` 指定两套只读目录。
  运行 `flash_checkpoint`、`ple_page_reader`、`io_safetensors`、`io_weight_loader` 与
  `runtime_memory_budget` 五组 `_test.cpp`。共 47 项通过，无跳过。旧有 I/O 用例依赖本机旧版路径。
- 初次顺序假设被标准版 98 至 101 片的排列否定。修正后逐片比较首行、片内第 583201 行
  和末行。以另一套换算函数逐元素核对专家 0、256、511 的 9 个投影，共 14,745,600 个数值。
  同时覆盖错误缩放、无效值、缺片、重复键、反序分片及跨页。实测最大临时张量为
  MTP 的 `q_proj`，早期用例对其字节数的估计有误，已按张量头更正。
- 实机每轮以 `gpu_exclusive.py` 持有同一把跨工作区租约，开启 NVML 会话。
  回环端口与对象目录按实例隔离。使用 `--max-seq 1 --max-len 8192 --max-prefill 2048
  --max-tokens 128 --max-inflight-requests 8 --max-queued-requests 2`，按表传入
  `--model-dir` 和 `--no-mtp`。标准版默认组不传这两个选项。各次均检查
  `/readyz` 和 `/v1/models`，按记录向 `/v1/chat/completions` 发送贪心请求。
  算术及英文复述通过，MTP 组可见 k=3 的真实接受。标准版 MTP 另验严格工具调用、
  回填 `7319` 和唯一 SSE 终止。退出码为 0，监听关闭，预留分配和 CUDA 记账均归零。

范围限于上述样本。未证明两套量化权重在其他提示下等价，也未复验视觉、子集 head、
多路、长上下文、吞吐、24 小时稳定性或签发部署。GPU 监控轮询有采样间隔。
