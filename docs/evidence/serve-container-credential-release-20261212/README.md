# 两条发行谱系的工具授权与回放

本批冻结 PR #468、#469 和 #470 的已合入能力，包括工具声明与历史的凭据隔离、显式配置的单 HTTPS 端点，以及 Code Interpreter 与 Evals 的授权边界。两条实际留存的 rev766 原生源码各自构建，独立回退谱系保留其评分实现。默认配置仍以离线方式运行工具。 [冻结范围与父版本](scope.json) · [真实受控端点与 Evals 结果](../serve-container-tool-credentials-20261212/README.md)

## 主、轻容量的实际结果

两套程序各在主、轻容量运行一个真实 Responses 请求。每次上传独立的项目文件并提供临时的容器域凭据，Python 日志与最终回答逐字等于文件中的随机内容。按同一 ID 读回响应、逐事件回放、跨租户 404 以及容器的公开网络策略均经原生 TLS 核验。四次模型启动、四次生成、28 个公开请求在同一租约内完成。恢复管理器从父版本重建每份记录，主包与回退包各拒绝 48 个篡改的证据。 [业务结果](device.json) · [租约](lease.json) · [原始回放](capacity.wire.tar.gz) · [离线复核](verify.py)

此前过早发起的阶段 CI 已取消。恢复管理器将实测容量记录的摘要编入源码，本阶段完整 CI 需绑定这四份摘要所在的提交。GPU 资格、主线合并、正式登记分别记录。 [原 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48955097244)

## 最终阶段未通过

此候选两份签封包分别通过受管服务及 Node SDK 读回，合计 2 次生成、14 个请求。完整阶段 CI 的 4,239 项原生合同出现一次输入计数误报 503，本次候选未登记到设备。受管成功和阶段失败的原始结果均予保留。 [受管结果](registration/managed.json) · [原阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48956995666) · [失败与修复](../serve-container-count-fix-20261212/README.md)
