# NVIDIA 标准 NVFP4 原生主备资格

此目录记录 [#1726](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1726)
的独立构建、隔离实机业务与恢复。只有[当前状态](../../STATUS.md#当前实际默认)
所指向的设备回执可以说明已登记的版本。这里的程序清单、物理位置记录和发行核准
用途不同。公开摘要不授予部署权限。

## 如何复核

在[配套验收工作区](../../../CONTRIBUTING.md)运行
`python3 -IB docs/evidence/nvfp4-managed-20261229/verify.py`。
工具来自[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/57)。
[输入与产物](change-validation.json)固定程序、文档和回执的摘要。
离线程序核验脱敏结果间的一致性。复现私有发行还需要原始封存文件、管理员记录、
同一只读权重和独占设备。

* [引擎源码](source.json)和[控制程序来源](sources.json)分别记录输入。
  主备以同一主线为基础，复核上批两条 Git 来源后独立生成两棵 3,023 文件的私有构建树。
  1,215 项协议输入中，备包只保留清单列出的三项 Evals 实现。两者均用 GCC 14、
  CUDA 13.3、Release、SM110a，开启原生 TLS 和 XGrammar，关闭旧版 Shell 与服务。
  先分别构建 `q4t_engine_pack`，再按[独立托管包](../../SERVE_ACCESS.md#独立托管包)
  的方式构建 `q4t_control_pack`。模型、客户端 SDK、凭据和私有应用状态不进入公开包。
* [程序对照](binding.json)和[控制摘要](host.json)标明实际使用的两个控制构建。
  从两组已通过核验的构建产物取用各程序及其 CMake 生成的链接摘要。
  保留实测的推理、Live、入口网关、设备控制、资源控制与 CUDA 探测程序。
  分发器、Guardian、资源入口使用本次修订。重新编译包外签发工具并复查直接链接，
  两个发行角色使用相同的一组控制程序。只复用逐字节未变的被测程序的证据。
  重建全部入口而导致网关身份不一致的一组输出未用于签发。
* [容量记录](capacity.json)及其[租约](lease.json)覆盖主备各两档，合计 52 个
  HTTP 请求和 14 次生成。常规档包含原生 Shell、委托工具与 SDK 请求。
  [内存账](budget.json)中主张量减少 5,253,461,958 字节，与启动估算的差额一致。
  常规和轻量分别要求 115,529,546,726 和 108,980,554,094 字节，内含 2 GiB
  启动余量。每次预检保留两版中更高的要求再加 512 MiB，连续四次达标。
  CUDA 申请量配额不能用作整机物理内存硬上限。
* [Live 和应用证据](review.json)核对每组的程序、模型、进程和独占租约。
  分别检查 HTTPS、Node SDK、WebRTC OPUS、跨租户拒绝、中断与恢复，
  以及严格 JSON、工具回填、向量和视频。16 项保留记录来自前期专项。
  它们不构成本次对全部语音质量、SDK 方法和外部后端的重新验收。
* [候选摘要](candidate.json)来自原生工具完整复读后的回执。
  [托管业务](managed.json)使用隔离网络和测试状态。每个角色分别验证
  Python SDK 项目查询、工具回填、流式结果、存储、租户隔离及 Node WebRTC。
  [恢复记录](recovery.json)单独绑定同一程序对、两个方向的停机切换和重放、
  客户状态、版本故障自动接管和预算耗尽保护。试验用资格只在隔离挂载内可读，
  不可用于实际设备核准。

## 主机回归入口

在 Thor 已完成独立控制构建后运行以下命令。使用新的私有测试目录。
最后一项只读检查要求本机留有完整 rev798 核准。独立 v1 用例仅在测试挂载中
用另一份已验证、对应同一对旧包的原始核准运行 `retired-approval alternate`。
禁止改动主机核准文件来运行该用例。

```bash
set -euo pipefail
umask 077
b=.q4t-work/native-control-build
out=$(mktemp -d .q4t-work/issuer-host.XXXXXXXX)
cmake --build "$b" --target q4t_control_pack
libs=("$b"/libq4t_{native_state,ingress_access,guardian_journal,guardian_process}.a)
options=(-std=c++23 -O2 -Wall -Wextra -Werror -Iinclude -Isrc/service)
objects=()
for unit in capacity business image service; do
  objects+=("$(find "$b/CMakeFiles/q4t_control_pack.dir" -name "native_${unit}_pack.cpp.o")")
done
g++-14 "${options[@]}" tests/native_service_host/qualification_model.cpp \
  "${objects[@]}" "${libs[@]}" -o "$out/qualification-model"
"$out/qualification-model" "$(realpath "$out")/model"
g++-14 "${options[@]}" tests/native_service_host/retired_approval.cpp \
  "${libs[@]}" -o "$out/retired-approval"
"$out/retired-approval" device
```

## 保留的失败与范围

两次容量、一轮应用因 NVML 超时中止。原始失败按租约单独保留。
成功轮次仍执行原监控时限、独占、准入和资源清理检查。测试驱动可对已核对的
只读权重文件发出 Linux 文件页缓存释放建议，未改全局缓存策略、修改权重
或引入生产守护脚本。未证明 NVML 根因已消除。

最初停机规划因缺少历史模型参数失败。修正后按原清单解析历史参数，
退役入口不能启动该模型。第一次完成双包托管的控制程序在评审后被替换，
原记录只供追溯。正式操作需核对旧主发行、管理员签发原件和当前主备程序。
早期旧版 SSD-Stream 已移除，恢复旧包的运行资格需要另行验收和登记。
本轮无完整性能对照或 24 小时稳定性结论。
