# 客户端核对容器下载引用

2026-12-16，A07、A08、A11、A12、Q01、Q02。L1 已通过，Python 和 Node 的 Responses 读取器已进入独立包。设备仍登记 rev790，两个角色尚未内置本次改动。

## 用法和边界

按[使用与核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从可信提交生成八文件包。独立包 SHA-256 为 2c3837519afc8688d2863cd8149f6e9aa67892d0aeab29c19797dfc5702d723f。六个未改文件按[上一版](../serve-stored-chat-replay-20261216/README.md)复核，包括 Chat 的已存消息恢复。保留原包用于回退，旧任务沿用已绑定版本。

[Python](../../../tools/serve_responses/stream_client.py) 的 read_response_resource、read_response_terminal 和异步读取，以及 [Node](../../../tools/serve_responses/stream_client.mjs) 的 readResponseResource、readResponseTerminal 现在核对 q4t 的 container_file_citation。

- 依据 Unicode 码点定位完整 sandbox 地址。相对路径只做一次严格 UTF-8 百分号解码，按服务端文件名规则检查层级、长度和文件名。重复链接必须保持文件归属，同一标识也不能指向另一条路径。客户端不会打开本地路径或自动下载文件。
- 原生 shell 必须已有对应的托管命令结果。Python 工具运行即使以代码错误收尾也可能提交文件。两者只解释后续回答。收到本地 shell、另一个容器、未来的调用或者未完成的工具都不能补足依据。
- 程序恢复时请把原请求及其中的程序和 shell_call 前缀传给读取器。读取前会保留原容器标识与父程序标识。只有 GET 且缺少历史前缀时，最多按已完成父程序的每条省略调用结果容纳一个未知容器。此时无法证明精确归属。多个容器同轮出现时也只能确认可见归属集合。服务端继续负责权限和文件版本核验。仅凭响应不能证明一个格式正确的文件 ID 对应预期字节。
- 校验针对 q4t 生成的下载地址。其他服务如把这种引用标在普通显示标签而非 sandbox 地址上，严格读取器会拒绝。没有引入额外依赖。

## 受影响的验证

[两次真实生成](../serve-shell-file-citations-20261216/README.md)来自直接 shell 和程序内 shell，保留实时流、存储 JSON 与命令结果。[构造器](responses_cases.py)让同一错误在每条相关事件和存储结果中保持一致，分别改动文件名、容器、起点、终点、文件 ID、目录和换行字符。每种调用覆盖四种入口，包括中断后按 ID 取回。

[六版 SDK 对照](sdk.json.gz)使用内存传输。每个包共 640 次读取，包括 Python 四版的同步和异步及 Node 两版。两包各保留 80 次合法读取。旧包接受 560 次错误输入，新包全部拒绝。错误流不提交终态游标。[针对性回归](tests.json.gz)通过 Python 141 项和 Node 133 项。没有新增实机请求和模型启动。

[独立包与主备核对](readback.json)保留原包和新包的文件摘要。可在对应提交离线执行以下命令检查 [L1 回执](change-validation.json)。

```sh
python3 -IB docs/evidence/serve-container-citation-checks-20261216/verify.py
```
