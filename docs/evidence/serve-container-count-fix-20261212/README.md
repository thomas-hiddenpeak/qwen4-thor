# Responses 工具凭据与输入计数

阶段 CI 在 4,239 项原生合同中发现一项回归。只做输入计数时，凭据处理过早校验部署的 Shell 网络策略，造成合法声明返回 503。原始阶段停止在 CI，设备继续使用 rev766。 [首轮失败](phase-first.txt) · [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48956995666)

计数会校验工具、网络声明及秘密对应的域名，随后移除秘密，仅渲染公开工具。真正发起执行时仍校验部署策略、租户权限和凭据绑定，缺少策略时错误路径指向声明的 environment。新增用例覆盖历史中发现的工具、私有字段、无授权执行及不匹配的域名。Thor 原生 CPU 在安装和未安装可选 Shell 两种布局各运行 7 项合同，均通过。 [有组件](with-shell.txt) · [无组件](without-shell.txt) · [复核](verify.py)

在仓库根目录运行 `python3 -IB docs/evidence/serve-container-count-fix-20261212/verify.py` 可核验回执。复测命令为同目录 `cpu.py --native <Thor Ninja 构建目录> --out <新工作目录>`。

程序化 Python 同时合入主线后，在合并结果上以相同的两个布局重验，14 次检查全部通过。冻结发行和独立主线的测试程序摘要分别保留。 [冻结版](thor-frozen.json) · [主线组合](thor.json)
