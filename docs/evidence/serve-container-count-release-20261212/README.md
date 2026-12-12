# 凭据隔离、受控资源读取与输入计数的综合发行

输入计数回归修复已纳入主包和独立回退包。四个容量样本完成 4 次生成、31 个 HTTP 请求，测试租户上传的四份随机文件均由 Python 读回。复用主容量的同一次启动，携带与移除域凭据都计得 411 个 token，未授权 Shell 执行返回 503。两角色共拒绝 96 项篡改。 [原始 HTTP](capacity.wire.tar.gz) · [设备结果](device.json) · [源码边界](scope.json) · [离线复核](verify.py)

前一候选的 4,239 项原生合同有一次计数误报。原始失败、两套已签封包及受管业务分别留存。纠正后的两条构建谱系来自同一个原生源码冻结点，独立回退保留三处既有评分实现。程序化 Code Interpreter 在另一条主线开发路径完成。 [前一候选](../serve-container-credential-release-20261212/README.md) · [计数修复](../serve-container-count-fix-20261212/README.md) · [源码评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/473)

在仓库根目录运行 `python3 -IB docs/evidence/serve-container-count-release-20261212/verify.py` 可核验两条程序身份、四个容量、凭据投影、同进程计数、错误字段与回退记录。

## rev768 正式交付

两份签封包各自经受管服务启动、项目文件业务、官方 Node SDK 读回和正常停止。共有 2 次生成、14 个请求。随后完成最终源码的完整阶段 CI 和停止态登记，原生控制器保留原策略与客户状态。 [设备与计时](issued.json) · [正式阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48962708466) · [受管服务](registration/managed.json) · [回退](registration/migrations.json)
