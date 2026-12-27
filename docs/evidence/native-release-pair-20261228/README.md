# C/C++ 主备程序核验与容量阻塞

[#1655](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1655) 的 L2
交付为[主备程序核对命令](../../SERVE_ACCESS.md#托管程序组装)。
整组发行资格未通过。设备沿用 [rev796](../serve-tool-registration-20261224/issued.json)
的 v28/v11 登记，STOPPED。前后复查 42 个文件和五项锁，rev794、原数据和控制程序保留。

## 复核程序来源

1. [来源清单](source.json)记录两条独立的离线提交链、树摘要、编译开关和协议。
   导出主线 `c0e67f2dca592ad802d5e3a72c0172e8f3b9db6f` 的
   `release_preflight.NATIVE_ROOTS`。原生与旧 Shell 的实际 CMake 清单相差
   `inactive_legacy_shell` 中的四个文件，仅从这两个发行快照剔除。原仓库保留旧入口。
   根据[原主备源](../serve-tool-delivery-20261223/README.md)恢复对应父提交，
   回退沿用 `retained_fallback_inputs` 中的三份 Evals 文件，主包与原主包
   的三份输入相同。每套校验 6,273 个文件、1,215 项协议来源。独立 Release
   构建，两种旧版开关均关闭。提交身份只适用于离线发行仓库。
2. 按[托管程序组装](../../SERVE_ACCESS.md#托管程序组装)分别组装。两个目录
   按原角色及反序核对。[主机记录](host.json)中七个管理程序、三个 Live 程序
   和各自引擎均绑定到清单。控制构建核对 125 项来源、26 个反例。
   控制封包器独立于这 22 个文件。设备观察后仅完善外置校验工具，复核两份原始
   目录，前后工具摘要分别在 business.json 和 host.json，两套程序和清单未变。
   使用非特权账户在项目根目录运行以下检查，输出须为新路径。反例只改临时副本。

   ```bash
   python3 -IB tests/managed_generation/release_pair.py \
     "$control_pack" "$PRIMARY_IMAGES_SHA256" "$PRIMARY_IMAGES_DIR" \
     "$FALLBACK_IMAGES_SHA256" "$FALLBACK_IMAGES_DIR" \
     .q4t-work/verify-native-pair.json
   python3 -IB docs/evidence/native-release-pair-20261228/verify.py
   ```

3. 首项覆盖两套目录、反序和 47 种拒绝。第二项可离线重算已公开的清单和回执关系，
   不读取实际设备。[直接依赖](direct.json)由两侧每个 ELF 的 `readelf -dW` 对照，
   同名路径结果相同。SIP 仍直接链接 OpenSSL，WebRTC 仍链接 GStreamer。
   此检查未覆盖所有运行时加载和插件。
4. 将[评分交接用例](../serve-rollback-sources-20261217/handoff.cpp)
   分别链接两套实际静态库。首次独立测试入口漏调 `MaybeRunObjectWorker`，
   创建返回 503。补接对象子进程入口，在新目录运行原用例。以每一侧为写方，
   依次执行创建、异侧回读、原侧回读，状态为 201、200、200。每次仅一条记录，
   异租户 409，默认区间均为 [0, 1]，精确阈值之下的 0.5 均不通过。
   主包私有记录保存默认区间，备包允许省略。此项只验证 Evals。

## 两轮 GPU 观察均未通过综合验收

[实测记录](business.json)保留两轮失败、设备准入和清理。沿用
[前次业务](../serve-tool-delivery-20261223/capacity.py.txt)的容量及应用参数，
更换为两套独立目录中的引擎和原生 TLS 入口。使用隔离目录、临时凭据和本机回环。
引擎 PATH 指向不存在的目录。开发驱动和 SDK 在服务进程之外运行。
首次主包轻量配置因仍期待旧版能力值中止。对照[上传](../native-crypto-20261224/README.md)
及[结构化输出](../native-grammar-20261224/README.md)后，除已固定的协议摘要外，
仅接受[三处精确可逆的标识变化](delta.py)，对其余能力逐项比对。

第二轮同一租约先跑两个轻量配置。OpenAI Python 2.8.1 和 2.33.0 分别核对项目查询、
工具结果、流式结束、同租户存储回读和异租户 404。共 10 次 HTTPS、4 次模型请求。
两轮共启动 3 次，正常退出，CUDA 记账归零、端口释放，20 个保护文件不变。
NVML 分别完成 37 和 210 次查询，租约均释放。

常规配置需 120,783,008,684 字节，驱动另留 512 MiB，连续四次达标才启动。
120 秒内最高 120,450,924,544 字节，未启动常规配置。不可拼接失败轮次签发资格。
后续需要能满足原门槛的窗口，按原要求完成整组容量业务，另核对六向只读任务迁移、
原生格式业务记录、独立的主备自动恢复批准及实机切换。保留阶段 CI、设备登记、
回退与 STOPPED 复核。当前未签发部署许可，也未发布二进制。
