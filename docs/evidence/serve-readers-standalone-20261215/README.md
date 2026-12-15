# 独立客户端交接

2026-12-15，A12、Q02，L1。使用主线提交 `f0bdfb599a75a91cb0aff4b3e5788aa364033a5a`。需要 MCP 审批与回执、推理和引用或 Assistants 消息核对的应用可直接更新客户端。无需替换 rev786、修改服务配置或等待主备包重建。随包读取器仍待更新。

## 生成和校验

下列命令在仓库根目录运行，使用已核对的 Git 归档格式和 gzip 参数。已有归档的使用方只需核验摘要，再解压到新的应用目录。保留旧客户端目录以便回退。不要覆盖服务包、受保护的宿主入口或现有项目的同名模块。

~~~sh
set -eu
mkdir -p build
bundle=build/q4t-readers-f0bdfb599.tar.gz
git archive --format=tar f0bdfb599a75a91cb0aff4b3e5788aa364033a5a -- LICENSE \
  tools/serve_responses/stream_client.py tools/serve_responses/stream_client.mjs \
  tools/serve_responses/stream_client.d.mts | gzip -n > "$bundle"
printf '%s  %s\n' d5e384ddcc69012659c89c6afc5bae6608365292407432881e87434721d2a715 "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-readers.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target"
~~~

归档为 58,421 字节，含 MIT 许可证、Python、Node 和 TypeScript 声明。[逐文件摘要](qualified.json)可核对解压后的四个文件。摘要与实际发布值不符时停止使用。随应用固定这一版本，再从应用入口核对实际加载路径，避免仍然导入旧版。

## 使用

Python 可将解压目录加入应用模块搜索路径。从该目录运行时可直接导入。

~~~python
from tools.serve_responses.stream_client import (
    read_assistant_messages, read_assistant_messages_async,
    read_response_terminal, read_response_terminal_async, read_response_resource,
)
~~~

Node 在解压根目录的 ESM 文件中使用相对路径。

~~~js
import {
  readAssistantMessages, readResponseTerminal, readResponseResource
} from './tools/serve_responses/stream_client.mjs'
~~~

应用继续使用本身已安装的 SDK。Responses 传入原请求及实际的查询字段选择，按已提交游标继续。Assistants 交给读取器一轮完整事件，提供已知线程、Run 和助手 ID 及原回填内容。发生错误时不要交付半条答案或自动再次执行工具。参见 [Responses 与 Assistants 使用说明](../../../tools/serve_responses/README.md)。

## 验收边界

[隔离回放](qualify.py)先核对压缩包、来源提交与文件集合，再从新目录加载读取器。另加一个字节的损坏副本在创建解压目录前被拒绝。两版 Node 还使用解出的声明在 TypeScript 5.9.3 下严格编译。

| 入口 | 正常 | 拒绝 | 核对内容 |
|---|---:|---:|---|
| Responses，六版 SDK | 30 | 30 | 推理正文、引用与同 ID 查询、MCP 目录续读、回执和工具选择，逐项比对游标 |
| Assistants，四版 Python 各同步与异步、两版 Node | 30 | 30 | 工具回填、取消、检索引用与三类改写，逐项比对消息、步骤和 Run |

[独立验证](verify.py)逐项对照[推理与引用](../serve-response-terminal-20261215/README.md)、[目录与回执](../serve-rev786-handoff-20261215/README.md)、[选择与审批](../serve-response-mcp-policy-20261215/README.md)及 [Assistants 原始流](../serve-assistant-content-20261215/README.md)。120 次均为已录制流的本地回放，未访问外部服务，未启动模型。此包不含服务端、Chat 客户端或宿主恢复程序。
