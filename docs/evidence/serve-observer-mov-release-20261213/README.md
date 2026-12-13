# 四项修复的双包综合发行

主包和回退包均从各自的 rev778 原生来源编译，保留独立回退路径。两份源码包带有 Git 先决提交，可用 `native.json` 中的 `prerequisite`、`ref` 和 `tree` 核验并还原角色源码。每份正式程序核对 1,152 个协议输入、33 个原构建选项和 11 份公开 schema。两份入口程序与各自原包相同。 [构建与 SHA-256](programs.json) · [源码绑定](native.json) · [分发差异](distribution-plan.json)

Thor 在同一独占租约内启动两份程序的 primary、light 容量。每次通过两版官方 Python 客户端之一完成真实项目资料查询、工具回填、SSE、存储及跨租户 404，合计 20 个公开请求和 8 次生成。四个模型均正常退出，登记文件逐项核对。 [业务计数](device.json) · [原始 HTTP、配置及进程采样](capacity.wire.tar.gz) · [复核程序](verify.py)

两份变化的客户端继承此前的历史分页验收。最新读取器另回放 13 个真实工具请求，四版 Python 和两版 Node 的业务字段与先前验收逐项相同，包含 194 个流帧。两项新增单测使 Python 每版计数从 18 变为 20，旧脚本的固定计数失败单独保留。 [新矩阵](qualified-async.json) · [首次诊断](earlier-reader-count.log) · [历史页](../serve-tool-history-20261213/README.md)

观测线程降级、真实低内存保护、资源域配置与旧式 MOV 的先导实机记录继续有效。 [观测故障与资源域](../serve-observer-thread-capacity-20261213/README.md) · [旧式 MOV 与原始失败](../serve-quicktime-legacy-20261213/README.md)

## 已登记 rev780

已登记 rev780。主包和独立回退包都能从实际安装的管理器生成 v6 资源域启动配置。两包均通过真实项目工具回填与旧式 MOV 上传、流式识别及持久读回，错误视频返回 400，其他租户读取返回 404。四组容量与两次受管业务共 40 个公开请求、14 次生成。停止态切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [当前主包和回退包](registration/packages.json) · [公开业务原件](registration/managed.http.tar.gz) · [无模型启动的资源域检查](registration/installed-resource.json)

同一提交的阶段 CI 通过 4,280 项，用时 51.8 分钟。受管业务与 CI 重叠 5.5 分钟。停止态登记用时 54.4 分钟，从第一组容量到登记结束为 115.4 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49119333485)

四版 Python 的同步／异步入口与两版 Node 在阶段 CI 运行期间完成 60 次本机 HTTP 合同回放。两包的截断视频均留下原始 400 代码及字段路径，同租户可读回已存响应，异租户得到 404。默认重试没有产生额外请求。复用签封设备的原始回包，新增 GPU 启动 0 次。[SDK 结果](registration/mov-error-sdks.json) · [回放命令](registration/mov_error_matrix.py)

客户端计数按用例身份核验。原有 18 个方法及共享辅助代码完全相同，新增两项历史合同。[用例身份](registration/client-case-identities.json)

24 小时长稳的操作员入口已经只读核验，实际运行由用户安排。完整宿主重启、NVML 不可用冷启动、整服务物理内存硬上限、私人供应商授权、语音试听与缺少后端的 12 个方法分别保留在有限队列。 [发行](issued.json) · [操作员预检](registration/operator-readback.json)
