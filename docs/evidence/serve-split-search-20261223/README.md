# 用历史搜索调用恢复项目资料查询

[#1409](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1409) · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史) · [L1 回执](change-validation.json)

[模板登记](../../../src/server/prompt_template.cpp)只核对当时可见的搜索。[执行输入](../../../src/server/responses_input.cpp)展开条目引用后，按[目录历史](../../../src/server/responses_tool_catalog_history.cpp)核对客户端调用 ID 和服务端调用顺序。Python 与 Node 之前在引用刚展开、尚未合入本次输入时就要求全部结算。现在分两步核对，保留本地原件和原始请求。字面搜索对在登记时仍需结清。

[回放](cases.py)复用[项目资料查询](../serve-verified-project-title-20261223/README.md)的标题、审批、工具回填和断线记录。在父请求中移除初始的版本查询函数，只有已完成的搜索结果能提供它。模板引用保留的调用，本次输入分别使用客户端结果、服务端结果或第二份独立原件。工具专用续答仍只送原来的工具结果。旧记录中保留调用 ID 的继承项可以省略客户端执行方式，实际引用仍须提交完整原件。

- [旧版对照](before.json.gz)用主线 `c0ec8d135aedd5523d6b2689a0782fc060c41c99` 的读取器。GET 和仅查回 POST 各三种，240 次均在发送前误拒。它无法签发此类断点。
- [修复后](final.json.gz)增加按原断点续读。六版 SDK 采用模拟传输。Python 四版各有同步和异步，Node 两版各一路，均核对默认和具名选择头、普通和 beta 入口。99 组共 3,960 次。360 次返回核实过的标题，720 次在被改动的输入页停止，2,880 次在发送前拒绝。逐条核对 3,960 次 GET、360 次仅查回 POST 的路径、选择头和查询参数。
- 针对性回归通过 Python 190 项、Node 211 项。覆盖继承调用与登记结果的引用、同名替换、完成顺序、声明缺失、操作者不匹配、缺失原件、启用前与取消前的检查。[首轮独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1413#pullrequestreview-6470792861)的三项问题均在两端复现。单份目录的重名、继承段未结搜索之间的开发者消息和同批同步结果缺失均拒绝，保留跨目录有序替换、用户补充消息及异步调用。服务端未修改，本次未重新运行模型或更换设备包。

[第二轮复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1413#pullrequestreview-6470839860)的反例也已补进两端的目录和批次测试。追加声明要求开发者角色，每份结果只能有一个搜索配置。可见的同批结果须与原调用的种类、名称和命名空间匹配，且只能结算一次。取消前执行同样的检查。

## 旧回放对照

[原搜索回放](../serve-prompt-search-20261223/README.md)的续答在父轮仍有同步结果待回填时先写入开发者消息。直接重跑时，当前主线与候选的 Python 预检都拒绝了这 92 组，无法为它们建立续读断点。[原预检和补充检查](preflight.json)保留这些拒绝。原有证据按原版本保留。

在独立副本中把首条续答模板消息及对应输入页改为可穿插的普通用户消息。仍有 15 组在提交结果前另起搜索，两版预检均拒绝。其余 77 组的六版 SDK 模拟传输[对照记录](expanded.json.gz)在主线与候选逐字节相同，含 1,400 次交付与 1,680 次拒绝。此项独立于分段搜索的 3,960 次验收。

在项目根目录离线核对回执。

```sh
python3 -IB docs/evidence/serve-split-search-20261223/verify.py
```

在[项目独占租约](../../../AGENTS.md)内追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)可复跑。回退保留旧断点签发包。涉及跨段搜索的任务保留新版、模板原件和提交内容，不能重做工具。托管目录和权限见 [#1412](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1412)。
