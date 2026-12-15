# 十二组随包需求的阶段发行

本轮将 12 项交付条件并入一次综合发行。已冻结 [72 份回执和两包差异](freeze.json)。冻结提交为 e85f8814，独立主备各保留 1,152 个协议输入和原构建选项。原有回退评分差异保持。两份增量源码包需各自的父提交。[来源](native.json) · [构建](programs.json) · [相对 rev782 的分发差异](distribution-plan.json)

## 实机业务与迁移

原生 TLS 的 primary 和 light 分别跑在两包各自的程序上。Python 2.8.1 省略子调用 ID，2.33.0 显式传 null。工具读取真实项目模型定义，核对父子调用、答案、引用、SSE、持久读回及跨租户 404。四个不同进程正常退出，端口释放，受保护文件未变。[20 个请求](device.json) · [原始捕获](capacity.wire.tar.gz) · [复核程序](verify.py)

原管理器拒绝从旧式串行工具声明升级。[原始失败](before.json)与[修复后](after.json)都保留。只允许显式增加并行选项，默认继续串行。视频仅增 MKV，编解码器与其他配置保持。自动切换要保留相同能力。两包各拒绝 78 个篡改，包括工具默认值、容器列表、媒体程序、模板、别名、客户回执和入口身份。[主包](primary-verification.json) · [回退包](fallback-verification.json) · [迁移测试](migration-tests.log)

两包 WebRTC 的默认构建字节与此前单独验收的版本不同。使用同一冻结源码按独立配方重建，6 个媒体程序的摘要全部与已验版本相同。[选取记录](worker-selection.json)保留两种结果。CUDA 探测器重新编译的字节也有差异。已核对其源码和配方未变，沿用上一版实物，未运行探测。[来源与摘要](support.json)

72 份回执保留各自的 L1 或 L2 范围。冻结后更改的两份管理器源码单独绑定到本次资格和签封审核。R07 维护窗口按用户决定暂缓。

## 签封后的迁移

两份[实包](packages.json)均允许从同角色旧包显式升级。新版主备之间的双向自动切换许可通过，拒绝反向丢失能力及跨代自动切换。[主包](migration-primary.json) · [回退包](migration-fallback.json)。[任务协议](transitions.json)与预审完全对应，6 个方向的[真实中断和续答](../serve-runtime-task-continuity-20261215/README.md)已通过。

## rev784 登记与交接

rev784 主包与独立回退包均已登记，意图为停止。12 组随包需求共用一次综合发行。两包四组 TLS 容量业务及两次受监护业务合计 42 个请求、14 次生成。另用 12 条 TLS Chat 验证 6 次任务中断续答，工具结果均只读取一次。 [设备登记](issued.json) · [交付条件](registration/conditions.json)

旧式函数继续默认串行。显式并行沿用 tool_calls 和 tool 回填。两包都验证了 MKV 上传、红蓝画面顺序、输入用量、流式结果和持久读回。外来 EBML 和仅音频文件返回 400，跨租户读回返回 404。Python 随包读取器通过 149 项，Node 6.34.0 与 7.47.0 各通过 177 项。四版 Python 的同步和异步入口及两版 Node 完成 80 次错误或读回回放。另用两包原始报文验证 100 组流式读取，其中完整流和缺失终态后按同 ID 取回各 20 组，另 60 组无恢复的截断、改写和事件缺失均拒绝。这些 SDK 回放未再次请求模型。 [业务回包](registration/managed.http.tar.gz) · [80 次错误或读回](registration/mkv-error-sdks.json) · [100 组流式读取](registration/mkv-stream-sdks.json)

服务可在新版主备包之间自动接管。升级从 rev782 显式执行，拒绝自动切回会丢失能力的旧包。SQLite 项目任务用源码工具分别审核和应用，服务切换不会代为改写任务。 [在机迁移预检](registration/installed-task-transitions.json)

阶段 CI 用时 47.5 分钟，4,353 项合同通过。签封业务与 CI 重叠 5.8 分钟。停止态登记用时 55.8 分钟。从首次容量验证到登记完成共 114.0 分钟。

旧版文件清单漏选新增的媒体进程头文件。后续使用 [operator_sources.py](registration/operator_sources.py) 按目标 Git 树计算准备范围。本次交接核对 [793 个文件](registration/operator-sources.json)，[登记后只读检查](registration/operator-readback.json)通过。长稳、R07 冷启动和宿主重启均未执行。

### SDK 读取的复核

L1 复用了签封服务的 SSE 和同 ID 的 GET 原文。两个包携带的读取器摘要一致。使用四版 Python 的同步及异步客户端和两版 Node，通过内存传输逐项比对请求正文和 SDK 返回的对象。正常读取时游标到达 19。移除最后一帧后，调用方显式提供查询方法才允许取得已保存的回答，游标保留在 1。另两组反例改写一段可见文本或少发一个增量，均不能提交尚未核实的输出。每个案例只提交一次创建请求。此项不证明真实断网后的网络可用性。

用 `python3 -IB docs/evidence/serve-runtime-safety-release-20261215/registration/mkv_stream_matrix.py` 离线复核结果。已准备六个 SDK 环境时可传 `--plan` 和本机 SDK 路径清单重放。
