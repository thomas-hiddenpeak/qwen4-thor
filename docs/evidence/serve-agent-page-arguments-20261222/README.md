# 在输入项分页中恢复代理历史

[主单 #1214](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1214) · [客户端使用](../../SDK_METHOD_COMPATIBILITY.md#查回动作工具声明和代理身份) · [助手摘要](helpers.json)

L1，同一提交的 `write_client.py` 或 `write_client.mjs` 和声明文件。在保存 `last_id` 前读取整页，坏页保留原始回包和已有进度。若应用退回 `8c7711ac0`，先手工按原生限制检查参数与调用 ID。独立流读取包和 rev794 无改动。

## 复现与结果

按 [原生输入](../../../src/server/responses_input.cpp)和 [JSON 预算](../../../include/q4t/server/request_json.h)核对动作参数及标识，保留原字符串。普通函数的已返回结果可能包含模型曾生成但被调用方拒绝的参数，照原文交付。代理的调用和结果可以分在两页。读端不会自动执行，也不在单页内推断缺少另一半。

[原文与变体](replay.py)取自[用户插话](../serve-compaction-agents-20261221/retained.json)和[等待子代理](../serve-compaction-agents-20261221/wait.json)。用原生条目构造分页，子消息按服务端公开投影添加空概率数组。最初直接用压缩原件构造子消息页被拒绝，把该样本保留为反例。这里没有把内存夹具记成实机分页请求。

| 每个版本组合都覆盖普通和 beta 路径 | [修复前](before.json.gz) | [修复后](after.json.gz) |
|---|---:|---:|
| 合法页按原值交付 | 468 | 468 |
| 拒绝字段不合法的页 | 72 | 828 |
| 错误交付坏页 | 756 | 0 |

六版 SDK 各次合计 1296 条观察，含 Python 同步和异步、Node、API Key 和 SDK 支持的工作负载身份。检查每次只读一个指定页、查询与多代理头、游标、解码结果。覆盖数组、重复及转义键、非法 Unicode、深度与成员预算、超长数字与精确数值、空和过长标识、跨页及错误后按原游标重读。调用方进度不变另有单元检查。应用错误恢复和身份交换均为本机夹具，未请求云服务。

## 复核

从仓库根运行 `python3 -IB docs/evidence/serve-agent-page-arguments-20261222/verify.py` 核对结果。重新执行回放时，给 `replay.py` 依次传仓库根、六版 SDK 路径映射 JSON、原助手所在的目录、工作区下新的 gzip 输出文件，以及 `before` 或 `after`。使用与 [原输入页回放](../serve-input-item-recovery-20261220/README.md)相同的 SDK 环境和传输。
