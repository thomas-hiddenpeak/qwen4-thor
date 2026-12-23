# 代理操作与工具名称

[用法](../../SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名) · [#1442](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1442) · [续答包](../serve-agent-tool-names-package-20261223/README.md) · [项目标题包](../serve-agent-tool-names-title-20261223/README.md)

`responses_plan.cpp` 在多代理启用时使用 `ResponsesAgentTree::ActionName` 检查每个归一化的 function。
`responses_input.cpp` 为命名空间重新命名，并移除程序专用函数。
`responses_tool_catalog_history.cpp` 按顺序应用声明替换与已完成的工具搜索。
普通 Responses 保留六个精确名称。服务还会在托管会话和 ChatKit 中检查两个生命周期操作。
读取器只使用本地可见的配置和历史，不从新响应补齐原请求。

[场景](cases.py)沿用[项目标题](../serve-verified-project-title-20261223/README.md)和[六版 SDK 驱动](../serve-prompt-catalog-tools-20261223/README.md)。
[旧版](before.json.gz)、[首轮修复](review.json.gz)和[复审修订](after.json.gz)各有 3,120 项，覆盖父轮、续答、直接声明、注册模板、追加与覆盖、搜索完成与未完成、按 ID、原键和合法断点。
首轮只发现 720 项函数冲突，误将 240 项自定义工具重名当作合法交付。保留最初场景和原始结果。
原生共用名称表后，启用代理且追加托管函数时，同名自定义工具也会冲突。
修订后的[两个](client.py)[驱动](client.mjs)允许在冲突场景使用合法请求签发旧断点，再用待核对的原件尝试续读。
1,640 项合法交付的路径、参数、命名选择和结果不变，逐条比对 10,860 次 GET 和 620 次原键 POST。
960 项冲突均在访问前拒绝，另外 520 项仍因缺少选择而拒绝。
双端单元另查历史不全时返回的工具、搜索结果、取消、容量及断点不前移。

[原生辅助程序](native.cpp)直接调用 `ModelTools`、`ActionName` 和 `ValidateToolDefinitions`。
[记录](native.txt)含普通和托管两种模式的十四项名称核对与四项容量边界。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1445#pullrequestreview-6474688058)补充了搜索用尽本轮预算的边界。原两端均以超出容量误拒。双端用例 `hosted agent names after search budget` 覆盖剩余一项、刚好耗尽和新请求重置。`responses_tool_search_execution.cpp` 对成功搜索计费，`responses_file_search_execution.cpp` 在续答前判断预算，`responses_plan.cpp` 仍检查函数保留名，但耗尽后不追加托管定义。
[后续对照](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1445#pullrequestreview-6474751030)保留顺序搜索漏拒的复现。`responses_tool_search_output.cpp` 先打开同批调用，再发布各个结果。`chat_generation.cpp` 中的原生执行顺序可区分下一批搜索和仍可能同批的程序子调用或 MCP。用例同时验证顺序搜索在中间目录冲突时拒绝、同批并行耗尽时通过。
读取器只核对能确认的占用。私有 MCP 工具的实际展开数量由服务核对。
下面可在仓库根目录用 Bash 重建对照。

```bash
root=$PWD
folder=docs/evidence/serve-agent-tool-names-20261223
mkdir -p .q4t-work
work=$(mktemp -d .q4t-work/agent-tools.XXXXXX)
(cd "$work" && cmake -P "$root/cmake/ChatProtocolIdentity.cmake")
g++-14 -std=c++23 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
  -Wl,--gc-sections -Iinclude -Isrc/server -I"$work/generated" "$folder/native.cpp" \
  src/server/{input_contract,custom_tools,responses_agent_tree,output_schema,schema_decimal,http_response}.cpp \
  src/io/json.cpp src/trace/sha256.cpp -o "$work/native"
"$work/native" > "$work/observed"
cmp "$work/observed" "$folder/native.txt"
python3 -IB "$folder/verify.py"
```

复跑时在项目独占租约内为最后一条命令追加 SDK 路径表。
SDK 使用内存模拟传输。原生辅助程序只核对定义，强制选择同名自定义工具后的事件路由由 [#1446](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1446) 跟踪。
没有执行应用工具、启动代理、修改设备登记或测试新的托管会话。
回退保存原断点签发包，遇到重名时保留新版和原件。
