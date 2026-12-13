# 七项预构建需求的阶段发行

主包与独立回退包基于各自的 rev780 来源编译。每包核对 1,152 个协议输入、33 项构建选项、4 份变动声明和 7 份未改声明。两份增量 Git 包保留各自的先决提交和源码树。五份随包客户端随同交付。恢复器和迁移器还要按本阶段审核提交核验。[来源](native.json) · [构建](programs.json) · [初始分发差异](distribution-plan.json)

## 已验证的业务

原生 TLS 上验证两包各自的 primary 和 light。Python 2.8.1 省略子调用 ID，2.33.0 显式传 null。每次都用真实项目工具读取模型定义，核对父子调用、引用、SSE、持久读回和跨租户 404。四个不同模型进程正常退出，释放端口，设备登记未变。四次启动、八次生成和 20 个请求共用一次独占租约。[业务计数](device.json) · [原始捕获](capacity.wire.tar.gz) · [独立复核](verify.py)

旧版缺少 model_aliases。迁移时只把空列表视为等价，仍比较实际名称及顺序。每个角色和容量额外检查缺失观测、调用证据变化、模板变化、未核准别名及入口程序变化。[复现](aliases-before.log) · [定向回归](aliases-after.log) · [主包反例](primary-verification.json) · [回退包反例](fallback-verification.json)

## 复用范围

音频缓存和 Batch、Chat 历史、预检与可空格式、模型名与任务、WebM 时序、审核及语音和工具等 Responses 读取、无 ID 回填合为本次交付。各项依据冻结在 [验收输入](change-validation.json)。局部行为保留原 L1 或 L2 边界，GPU 的容量业务不替代这些验证。

签封服务、阶段 CI、停止态登记及操作员入口仍待核验。
