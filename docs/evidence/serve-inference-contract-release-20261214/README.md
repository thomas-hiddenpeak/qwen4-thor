# 七项预构建需求的阶段发行

主包与独立回退包基于各自的 rev780 来源编译。每包核对 1,152 个协议输入、33 项构建选项、4 份变动声明和 7 份未改声明。两份增量 Git 包保留各自的先决提交和源码树。五份随包客户端随同交付。恢复器和迁移器还要按本阶段审核提交核验。[来源](native.json) · [构建](programs.json) · [初始分发差异](distribution-plan.json)

## 已验证的业务

原生 TLS 上验证两包各自的 primary 和 light。Python 2.8.1 省略子调用 ID，2.33.0 显式传 null。每次都用真实项目工具读取模型定义，核对父子调用、引用、SSE、持久读回和跨租户 404。四个不同模型进程正常退出，释放端口，设备登记未变。四次启动、八次生成和 20 个请求共用一次独占租约。[业务计数](device.json) · [原始捕获](capacity.wire.tar.gz) · [独立复核](verify.py)

旧版缺少 model_aliases。迁移时只把空列表视为等价，仍比较实际名称及顺序。每个角色和容量额外检查缺失观测、调用证据变化、模板变化、未核准别名及入口程序变化。[复现](aliases-before.log) · [定向回归](aliases-after.log) · [主包反例](primary-verification.json) · [回退包反例](fallback-verification.json)

## 复用范围

音频缓存和 Batch、Chat 历史、预检与可空格式、模型名与任务、WebM 时序、审核及语音和工具等 Responses 读取、无 ID 回填合为本次交付。各项依据冻结在 [验收输入](change-validation.json)。局部行为保留原 L1 或 L2 边界，GPU 的容量业务不替代这些验证。

## rev782 已登记

rev782 主包与独立回退包均已登记。七组预构建需求已逐项核对。两份包各验证两种容量配置，加上两次受管业务，共完成 40 个原生 TLS 请求、14 次生成。停止态登记启动模型 0 次，13 份客户与恢复状态保持不变。 [设备登记](issued.json) · [清单](registration/packages.json)

原生预检可核对媒体输入、协议与模型名称。Chat 和 Batch 可在已转写的录音上设置缓存断点。Chat 支持历史语音引用、空工具字段与可空响应格式。Python 和 Node 客户端可以核对审核、语音、工具与流式文字。使用 Responses 时，只有在同一授权历史中能唯一匹配待回填函数，才可省略调用 ID 或传空值。未提供封装总时长的 WebM 需要可靠的末帧时间区间。 [每项证据与两包身份](registration/conditions.json)

主包与回退包分别以 Python 2.8.1 和 2.33.0 完成真实资料查询，在回填时分别省略子调用 ID 和显式传 null。受管服务还各自识别了红转蓝的 VP9 WebM，预检和实际使用均为 983 个输入 token。随包管理器已在空的临时资源域中生成两份 v6 控制器配置，未启动模型，随后移除了临时域。 独立源码任务工具已逐项复核两包的六条主名迁移路径。实际切换仍需显式审核和应用迁移计划。 [原始 HTTP](registration/managed.http.tar.gz) · [资源域](registration/installed-resource.json)

实际分发的 13 份客户端文件在两包间一致。逐包核对 SHA-256 后使用隔离副本，通过 86 项 Python 合同，Node 6.34.0 和 7.47.0 各通过 114 项。四版 Python 的同步和异步入口及两版 Node 用签封服务的原件回放 60 次 HTTP 请求，校验截断 WebM 的错误字段、同租户读回和跨租户拒绝。 [客户端用例](registration/packaged-readers.json) · [六版 SDK](registration/webm-error-sdks.json)

阶段 CI 用时 43.0 分钟，通过 4,293 项原生合同。与受管业务重叠 6.7 分钟。停止态登记用时 55.3 分钟，从首次容量验证到登记完成共 106.2 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49175295741) · [变更审核](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/545)

登记后预检剩余 13.04 GiB，长稳入口要求 12 GiB。此前无损归档净释放 1.52 GiB。 [操作员预检](registration/operator-readback.json) · [归档恢复位置](registration/storage-headroom.json)

私有供应商、R07 的 NVML 不可用冷启动、R08 整个服务的物理内存硬上限、R09 宿主重启、缺少后端的 12 个方法、语音试听及用户执行的 24 小时长稳继续跟踪。
