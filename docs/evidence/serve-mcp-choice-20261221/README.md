# MCP 选择的本地请求检查

[#1178](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1178) 的 L1 源码交付，基线 `6b7e80ce7f83624ce25d77391dad671f3166cbdb`。[创建和计数的接入说明](../../SDK_METHOD_COMPATIBILITY.md#mcp-工具目录与审批)。回退到基线时自行检查声明、过滤条件和目录，仍需服务端确认权限。

## 本地能判断的内容

[117 个请求](cases.py)覆盖服务器标签、单个名字或整台服务器、直接与混合工具、同名公开函数、跨服务器同名、重复和重叠、更新与延迟激活、只读提示、调用方及容量边界。47 个应通过，70 个应拒绝。最后 12 个检查目录 256 项、过滤后所有工具合计 128 项的边界。间接调用也计入展开预算。

[原始输入](inputs.jsonl.gz)只含内联目录、测试域名和最小声明。[原生记录](ready.txt.gz)来自[同版准备探针](../serve-public-search-callers-20261221/probe.cpp)及其[链接记录](../serve-public-search-callers-20261221/final-after-link.json)。每项顺序为普通创建、普通计数、beta 创建、beta 计数，均到共享准备和最终输出约束。没有 HTTP、工具执行、远端发现、模型启动或设备变动。

[基线](before.json.gz)在十个入口各误放行 67 个，没有误拒绝。[修订](after.json.gz)后全部与原生准备一致。入口包含两个常用校验器、应用和打包合同各自的普通与 beta 创建和计数。语义条件需使用项目的扩展校验器。

实际服务还要检查目录来源、账户权限和审批决定。没有提供目录时，预检只拒绝当前声明足以判定的错误。请求依赖未提供的父响应或会话时，服务负责还原原先的声明和目录。这些场景另有[局部测试](../../../tools/serve_protocol/test_generation_schema.py)。

## 复查

仓库根目录下可用标准库核对记录。最后一行需要项目合同校验环境。

```sh
d=docs/evidence/serve-mcp-choice-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/replay.py" | cmp - <(gzip -dc "$d/after.json.gz")
```
