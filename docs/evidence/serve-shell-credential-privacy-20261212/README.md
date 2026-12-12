# 托管 shell 的凭据、提示与历史回放

在 Thor CPU 的独立对象库中，通过 7 项定向合同。新建和追加 Responses、Realtime 提示时，含域凭据的直接声明和两种工具发现前缀均被拒绝。旧版本按原 ID 重开，租户可以读取允许域和工具定义，域凭据不会返回给客户端或提示解析器。读取保留原修订号，下一次成功的版本写入同时清理该提示的旧定义。 [用例](cases.txt) · [原生结果](contracts.txt)

使用合成的旧提示及工具项校验了实际磁盘事务。可重算三份记录摘要，核对提示两个版本、会话成员和单项内容。Responses JSON、终态 SSE、单项 SSE、三种历史视图和跨租户读取均做了针对性验证。普通函数 schema、metadata、消息正文以及空的凭据数组保留。 [磁盘记录](records.json) · [独立校验](verify.py) · [设备身份](thor.json)

本项属于持久状态的 L2 主机验证。使用已配置的原生构建目录运行 `python3 -IB docs/evidence/serve-shell-credential-privacy-20261212/run.py --native <构建目录> --out build/<新目录>` 可重复。测试工作区与设备登记相互独立。受控端点的实际出站、取消和程序子调用续读另行实测。
