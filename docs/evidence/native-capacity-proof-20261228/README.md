# #1655 四档实测容量记录的 C++ 生成

2026-12-28，L2，Thor CPU。复用[原有实机业务](../native-admission-20261228/README.md)
和[两套程序](../native-release-pair-20261228/README.md)。没有追加推理。
[现场摘要](host.json)和[独立对照](comparison.json)只保留散列、计数、依赖与检查项。
设备 rev796 仍为 STOPPED，42 份文件、5 把锁和原候选已复核。

## 实际生成

按[封包步骤](../../SERVE_ACCESS.md#生成原生容量记录)独立提供四个受审 SHA-256。
前三项固定公开审核表，第四项固定实际四次执行的原始记录。
工具对照两个角色和两档配置，检查已核准的能力变化与旧摘要，校验进程顺序、
NVML 采样、准入、SDK 与委派和 Shell 结果、CUDA 清算。
四份有效配置与原有独立读取结果逐字段相符，容量、模型身份、能力和启动要求一致。
首次核对原始执行数据时发现轻量档省略 Shell 摘要，旧试验只在常规档执行该业务。
改为常规档强制提供完整记录、轻量档检查省略，重新处理同一批输入。

输出 `q4t-native-capacity-evidence-v1` 保留四份观测，记录上一版来源，
不含 API Key、请求正文和进程号。完整内容只留在设备私有目录。
其身份见 [capacity_evidence_sha256](comparison.json)。后续签发仍需补齐
Live 及其他受影响业务、依赖与隔离核对，并在完整服务包上验证托管与回退。

## 工具身份

独立 Release 构建对照 126 个 C++/CUDA 输入。七个程序中六个与原候选一致。
新 `q4t-cuda-probe` 只有 NVCC 生成的临时文件名中五个字节不同。
比较定位差异时检查了去除该文件名后的相等性。程序核验始终比较完整文件，
新工具拒绝原候选。没有改写程序、清单、编译头或既有发行身份。
最初构建驱动在链接成功后因末尾引号缺失退出，修正驱动并核对构建日志。
正式处理这组旧候选时，从原控制构建保留的七个头文件逐个核对原始程序和
已批准的清单，只重新编译外置工具的控制入口，链接同版 CMake 生成的其他对象和库。
正常同批构建直接使用该批的 `tools/q4t-control-pack`。

在保留旧控制构建的场合，以下命令仅适用于已独立复核的原始编译输入与可信构建目录。
`original` 是原控制构建，`current` 是已完整构建本提交的控制构建，两者均为绝对路径。
`out` 为新建的私有工作目录。先核对原程序、头文件及包身份，禁止从待验程序生成批准头。

```bash
objects="$current/CMakeFiles/q4t_control_pack.dir$PWD/src/service"
g++-14 -std=c++23 -O3 -DNDEBUG -Wall -Wextra -Werror -Iinclude \
  -I"$original/control-pins/Release" -c src/service/native_control_pack.cpp \
  -o "$out/control.o"
g++-14 -O3 -DNDEBUG "$out/control.o" "$objects/native_image_pack.cpp.o" \
  "$objects/native_capacity_pack.cpp.o" "$current/libq4t_native_state.a" \
  "$current/libq4t_ingress_access.a" "$current/libq4t_guardian_journal.a" \
  "$current/libq4t_guardian_process.a" -o "$out/q4t-control-pack"
```

## 范围与反例

两个不同路径的观测副本生成相同字节。无参数与缺参数均列出容量入口。
43 次拒绝覆盖等长三次达标采样、两列长度不同、错绑、丢监控、错 PID、
超限、租户拒绝消失、能力变化、启动门槛、输出重名与符号链接。部分反例重新计算
夹具摘要，验证内容检查。另有控制包 26、原始主备 47 和组装 50 次拒绝，
v28 双向旧资格仍可核对。实际命令在无可用 PATH 下执行。
这里的 Python 仅为独立的开发测试和离线复核工具。

```bash
python3 -IB docs/evidence/native-capacity-proof-20261228/verify.py
python3 -IB tests/managed_generation/capacity_evidence.py \
  "$control_pack" "$primary_images" "$fallback_images" \
  "$previous_primary" "$previous_fallback" "$business" "$lease" \
  "$out/check.json"
```

第二条须具备私有原件，使用新输出路径。失败保留原件，忽略未通过核验的输出。
