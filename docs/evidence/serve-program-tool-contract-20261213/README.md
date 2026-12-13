# 项目资料查询的严格 SDK 读取

一次真实资料查询会产生两层身份。父程序用 `call_id` 标识自己，子工具用
`caller.caller_id` 指回父程序。声明中的 `allowed_callers` 决定工具可由谁调用。
rev776 配套的 Python 2.8.1 读取器在解码 `project` 命名空间时直接失败。
2.33.0 能读取成功回包，也接受了写错的调用方枚举。两版均将补丁调用方读成普通字典。
Node 6.34.0 配套声明也没有表达应用所需的调用方和函数输出 schema。原件和修复前后的逐版结果见[矩阵](matrix.json)。

| 入口 | 固定版本 | 本次结果 |
|---|---|---|
| 官方 Python，同步和异步 `responses.with_raw_response` | 2.8.1、2.33.0、3.42.1、3.55.1 | 每个入口各回放 4 次 create、2 次 retrieve。严格解析保留全部已传字段，两版 3.x 仍直接使用 SDK 自带的程序类型 |
| 官方 Node，`responses.create` 和 `retrieve` | 6.34.0、7.47.0 | 每版 6 次回放。TypeScript 5.9.3 严格编译通过，每版各 4 项类型反例，7.47.0 的程序响应和事件可与官方声明双向赋值 |
| Python 单元与合同 | 同上四版 | 每版 15 项，涵盖六种工具、命名空间子类型、补丁调用与结果、空值与省略、混合流及既有压缩记录 |

六份回包来自项目资料的函数调用、定制调用、两次补交结果、按 ID 读回，以及已有 shell 业务的读回。
两段 SSE 分别有 8 和 49 个事件。两条资料查询都返回标题和 `[docs/MODEL.md:L1-L3]`。
历史 GET 的文本省略空 `logprobs`，原实时流显式传了空数组，两种原貌分别比较。
另核对真实补丁调用及其失败回填的父子身份和 `ENOENT`。 [资料请求与原始回包](../serve-programmatic-business-20261113/original.tar.gz) · [shell 原件](../serve-program-shell-runtime-20261212/initial-wire.json.gz) · [补丁原件指纹](../serve-client-patch-20261126/program.json)

本次为 L1。官方 SDK 构造请求并读取原始字节，测试传输层在本机返回已捕获的正文。60 次为 6 份原件在 10 个客户端入口上的回放。模型启动 0 次。Node 的反例由 TypeScript 编译器判定。Python 另检验单独分发的压缩读取器，以及同目录安装时共享程序工具类型的读取器。三份源码文件可用于现有服务。rev776 的两个预构建包仍携带旧读取器，随下一次综合发行更新。 [双包清单](../serve-integrated-recovery-release-20261213/registration/packages.json)

仓库根目录可运行 `python3 -IB docs/evidence/serve-program-tool-contract-20261213/verify.py`，核对原件、对照和代码身份。复跑四版 Python、两版 Node 和 TypeScript 时加 `--sdk-plan build/stored-tool-wire/sdk-plan.json`。可用 `--compiler` 指定已安装的固定版本编译器，用 `--registered-clients` 指向 rev776 的 `engine/clients` 目录。
