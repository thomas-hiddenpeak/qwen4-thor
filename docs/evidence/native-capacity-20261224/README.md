# 本机原生服务容量与就绪检查

[#1507](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1507) 面向可信单用户回环环境。
登记版 rev796 的登记、程序、控制面、停止意图及自动启动设置保持不变。

## 使用与边界

按[本机说明](../../../README.zh-CN.md#从源码运行本机监护服务)初始化新目录。
无容量文件时保持原配置格式和原启动参数。显式配置由[原生读取器](../../../src/service/native_capacity.cpp)
校验并持久化。文件必须为普通文件，不能是符号链接，最大 16 KiB。拒绝未知或重复字段。
[实测输入和补全值](business.json)覆盖版本 2。版本 1 省略媒体字段。

| 字段 | 可用值 | 省略值 |
|---|---|---|
| version | 整数 1 或 2 | 必填 |
| max_seq / max_prefill | 1–8192，前者不超过后者 | 1 / 2048 |
| max_len / max_tokens | 1–2147483647 | 8192 / 256 |
| max_inflight_requests / max_queued_requests | 1–4096 / 0–4096，队列不超过在途数 | 8 / 2 |
| request_deadline_ms | 1000–10800000 | 1200000 |
| mtp_enabled / mtp_k | 布尔 / 1–16 | true / 3 |
| allow_media | 仅 v2 布尔，启用时仅一槽 | false |
| min_available_memory_mib / memory_recovery_margin_mib | 0–1048576 / 1–1048576 | 2048 / 512 |
| startup_memory_headroom_mib | 0–1048576 | 2048 |
| cuda_allocation_limit_mib / cuda_async_pool_limit_mib | 0–1048576，前者还接受字符串 auto | auto / 0 |
| require_cuda_mps | 布尔，要求运行环境满足 MPS 检查 | false |

数值只接受整数。输入合规仍须满足模型与硬件资源条件。显式配置要求结构化后端，
本轮使用 `Q4T_ENABLE_XGRAMMAR=ON`。每代首次就绪核对实际容量。确认不符时持久隔离，
响应中断时等待重试，受现有加载超时约束。原生控制器不启动私有 MPS 服务，
不接管其限额。私有 MPS 所有权、TLS、多客户与配额等登记能力继续由
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491) 跟踪。
启动许可绑定容量摘要。升级和回退只允许相同配置，旧程序拒绝显式配置。
如需切回旧版，应保留并使用原来的状态目录和配对程序。

## 复核

```sh
cmake -S tests/native_service_host -B .q4t-work/capacity-host -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build .q4t-work/capacity-host --parallel
ctest -V --test-dir .q4t-work/capacity-host
python3 -IB docs/evidence/native-capacity-20261224/verify.py
```

[20 组主机合同](checks.json)含默认和显式两组版本切换。首次容量裁剪用例等待超时，
原生 Guardian 拒绝了账本允许的隔离原因，导致重新启动。共用分类后确认仅启动一代并清理。
[生产程序](business.json)与旧版分别在新目录做离线操作。六项合法、八项非法与原管理器
在共同范围内一致。旧版到新版，以及新版到同内容独立路径的升级、回退均保持账本并恢复
原配置字节。首次离线脚本还要求选择标识相等，违反原防重放约定。复核确认仅标识不同，
修正脚本后同时验证标识轮换和拒绝重放。

独立评审发现未编译结构化后端的构建可能接管显式配置，启动后才持久隔离，
使旧版回退后同样无法启动。修正后初始化、升级和启动提前拒绝不兼容组合。
两项新增主机检查覆盖缺失后端时的显式拒绝、旧版切换、账本与配置哈希。
复核构建前后，启用后端的引擎和 Guardian 逐字节相同，复用下列硬件记录。

在 Thor 上构建严格链接目标 `q4t_strict_direct_links`。在一个带
`--nvml-session --inherit-lease` 的[独占租约](lease.json)内，使用新的私有状态目录，
移除输入文件后执行前台 `service run`。进程 PATH 指向不存在的目录。就绪和 Chat 后
采样核对四个角色的程序、进程和映射。核对 `/v1/config` 和重复启动拒绝，
两个线程同时提交 `temperature=0`、`reasoning_effort=none` 的请求。
两条回复各有独立 ID，均返回 42。控制器、模型各一代。停机后 1606 笔启动预留已释放，
进程内 CUDA 配额余额归零，端口关闭，租约释放。采样无法排除短暂加载。
该结果只覆盖本机启动与短请求，不证明批调度公平、整机内存上限或长期稳定性。
