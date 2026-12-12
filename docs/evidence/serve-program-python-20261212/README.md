# Responses 程序化 Python 工具

模型可以在程序中调用 `await tools.code_interpreter({code})`，读取返回对象的 `logs` 和 `error`。授权来自原工具声明的 `allowed_callers`。自动容器和显式容器 ID 均有覆盖。SDK 收到常规的 `code_interpreter_call`，稳定的子项 ID 对应服务端保存的原程序、调用位置、输入和结果。程序指纹和租户权限决定能否续跑。

## 实际业务

第一个进程收到两个 Responses 请求。程序读取随机项目标识，Python 日志、程序结果和助手正文一致。第二个请求只提交原程序前缀，服务器返回同一个 Python 项和程序输出，计数文件仍为一个字节。存储读回、事件回放、跨租户 404 和文件内容都通过原生 TLS。9 个公开请求的租约用时 98 秒。 [实测结果](execution.json) · [原始请求结果](execution-wire.json.gz)

另起独立进程载入同一份已保存的应用状态，从原 ID 读回相同的响应与全部 36 帧。后台请求具有新的运行中回执，观察到其实际 Python 工作进程后通过 API 取消。工作进程退出，回执进入 interrupted，容器里保留先前文件，临时文件未提交。6 个公开请求的租约用时 106 秒。这两项租约均正常结束，各自的 6 项部署身份及停止意图复核一致。 [恢复结果](recovery.json) · [原始回放与取消](recovery-wire.json.gz)

在默认和装有可选 shell 模块的布局上各运行 8 项 CPU 合同，覆盖并行结果、Python 语言错误、工具预算、取消、过期写入者、重复执行、结果重绑和 shell 既有行为。首次用默认投影的 Python 子项续跑得到 409。修复后从租户已有的子项恢复可省略的日志，对改写内容继续执行原有身份比较。官方 Python 3.55.1 和 Node 7.47.0 都读取了原始响应和 36 个事件。程序子调用的 Python 生命周期事件在工作区提交后成组发送，取消可通过后台 Responses 接口在执行过程中生效。 [原失败](initial-regression.txt) · [默认布局](minimal.txt) · [含可选模块](installed.txt) · [SDK](sdk.json) · [离线复核](verify.py)

本项按 L2 交付源码，实测只涉及工具执行、持久性与协议。当前阶段发行继续使用此前冻结的两份原生程序。
