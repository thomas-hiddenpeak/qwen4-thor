# Responses 的 MCP 服务地址与工具参数

2026-12-21 · [#1182](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1182) · A01、A07、A12 · L1 · 完整源码

[接入说明](../../SDK_METHOD_COMPATIBILITY.md#mcp-工具目录与审批) · [前一组目录检查](../serve-mcp-choice-20261221/README.md)

## 边界

* 按 [ParseUrl](../../../src/server/file_fetch_policy.cpp) 检查 HTTP(S) 语法。覆盖主机名、IPv6 字面地址、端口前导零、查询串、片段、控制字符、长度和 UTF-8 字节边界。只做语法分析，不解析主机名、不发起连接。使用标准库的 `inet_pton` 与本机保持一致。
* 按 [MCP 声明](../../../src/server/responses_mcp.cpp)检查隧道标识、服务器说明、审批条件中的名称和数量。原合同继续检查连接器取值。
* 对本地可确定的当前目录，按[原生绑定顺序](../../../src/server/responses_mcp_binding.cpp)先做名称和只读过滤，再检查保留项的参数图。间接调用、未被选中的工具及禁用调用时的声明仍需通过参数检查。实际服务签发的历史目录和可刷新的目录仍交给服务确定，避免把旧声明当成当前策略。
* 本轮只对照准备阶段。预先假定字符串 `pattern` 的内容也会在准备时编译，原生四入口对 `"["` 都允许准备。因此保留这一观察作为准备阶段的正例，不能据此证明表达式可执行。服务仍需核对实际部署策略、目录来源和授权。

## 复核

基线 `eb4a11047c6e4cfea31fd1bd01e6aab1693025b3`。[样本](cases.py)包含 103 个目标与参数案例和 16 个服务器说明、审批边界案例。[输入](inputs.jsonl.gz)仅用于离线解析。[原生记录](ready.txt.gz)来自[同版准备探针](../serve-public-search-callers-20261221/probe.cpp)与[链接身份](../serve-public-search-callers-20261221/final-after-link.json)。四入口依次为普通创建、计数、beta 创建、计数。各 47 条通过、72 条拒绝。

两个常用校验器及应用、打包合同的普通与 beta 创建和计数共十个入口。[基线结果](before.json.gz)每入口错误放行 70 条，已能拒绝两个无效连接器。[修订结果](after.json.gz)各入口与原生准备一致。11 个 MCP 相关单元通过。没有 HTTP、工具执行、模型或发行操作。

从仓库根目录运行。重放本地合同需项目的合同校验环境。

```bash
d=docs/evidence/serve-mcp-targets-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/replay.py" | cmp - <(gzip -dc "$d/after.json.gz")
```

回退到基线时，由服务端继续检查目标和目录参数，本地校验通过不保证服务接受。这组检查不随独立读取器交付，设备未换包。
