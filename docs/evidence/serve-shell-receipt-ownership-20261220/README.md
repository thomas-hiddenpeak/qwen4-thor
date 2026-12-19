# Responses 托管命令结果与结构化回答

[#949](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/949) · A07、A08、A11、A12、Q01 · L1 · [如何恢复](../../SDK_METHOD_COMPATIBILITY.md#托管命令结果的归属)

## 交付与回退

[独立客户端](readback.json) `3d1bd144a4117bb7466483d07a1cfa3cbe09a3a421a778ab40ab728bf44de186` 仅替换 Python 和 Node 的 Responses 读取器。
按[取包步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对摘要和八份文件。
[旧包](../serve-structured-phase-20261219/readback.json) `259d2e7fea062aff9dae1b778ada04097c23102f4b05c7a11a96130648524abc` 可回退。
回退时保留原请求和游标，对孤立的托管结果另行核对，避免依据错误答案继续操作。未替换 rev794。

## 结果和边界

[原生直接执行](../../../src/server/responses_shell_execution.cpp)先发布调用。
[程序执行](../../../src/server/responses_program_execution.cpp)只在恢复已派发的命令时省略调用，
[结果](../../../src/server/program_shell.cpp)保留父程序和原调用 ID。
[原始 Thor 回包](../serve-shell-file-citations-20261216/http.json.gz)的两轮请求分别有 24 和 29 帧。
原始流与重放流的事件相同，末帧与查询资源一致。未重发请求或执行任何命令。

[脚本](verify.py)保留以上两个原始场景，另构造 28 组变体。结构化内容、移除整项及对应事件、
失败或截断、将先前调用放入历史及篡改约束均为离线构造。
使用内存传输重新序列化事件。[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 各有同步和异步两条路径，
[Node](read.mjs) 6.34.0、7.47.0 各一条。

| [新旧包对照](observed.json.gz) | 组数 | 预期 |
|---|---:|---|
| 原始流、正常结构化回答、合法历史补发及非成功终态 | 630 | 两包一致，失败与截断不取答案 |
| 直接或本轮程序缺调用，结果仍在 | 420 | 旧包放行，新包拒绝，含整轮失败或截断 |
| 历史调用 ID、命令条数或长度限制不符 | 210 | 旧包给出答案，新包拒绝 |
| 显式环境不符、父程序缺失或晚于子调用、命令未结、调用 ID 重用 | 490 | 新包全部拒绝，旧包仅在 30 组已见容器冲突的事件上拒绝 |
| 封存工作区与精确整数形式 | 140 | 两包接受 |
| 恢复声明冲突、历史核销错父程序、同一程序换工作区 | 210 | 旧包放行，新包拒绝 |

每组核对读取次数、结果、终态标志和安全游标。资源 GET、完整流、数字游标后两帧各 600 组，
丢失终态 300 组。两包均有 10 组在流内已发现冲突，新包又在读取首帧前拒绝了 10 组历史冲突。
按同 ID 补查分别为旧包 290 组、新包 280 组。前 3 类含 beta 共 900 组。
共 2,100 组，修正 1,300 组，两版一致 800 组。隐藏前序请求时无法验证不可见的约束。
单元回归另覆盖已消费条目、引用还原和超时条件。初版在已有调用但先结束父程序时仍接收结果，
两端复现后修正，完成、失败、截断三种终态均拒绝。

[首轮候选](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/950#pullrequestreview-6426989978)
在可见历史顺序、游标绑定、失败时的来源、身份与环境、Python 整数形式上仍有缺口。
增补的三组测试在两端均先失败。修正后 Python 260 项、Node 248 项通过。
[再次评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/950#pullrequestreview-6427016167)
复现同一程序更换工作区和错误的历史核销。改为逐个程序保留工作区，并将当前声明冲突列为反例。
合法恢复正例使用未重新声明 shell 的工作流。最终 Python 261 项、Node 249 项通过。
旧夹具省略环境却返回本地调用，按[直接执行](../../../src/server/responses_tool_search_execution.cpp)与
[程序声明](../../../src/server/program_shell.cpp)保留反例并显式声明本地环境测试合法路径。
可见调用的顺序与消费参照[输入合同](../../../src/server/responses_input.cpp)和
[程序终态](../../../src/server/responses_program.cpp)。游标升级注意事项见[手册](../../SDK_METHOD_COMPATIBILITY.md#托管命令结果的归属)。

## 复核

在本提交根目录运行 `python3 -IB docs/evidence/serve-shell-receipt-ownership-20261220/verify.py` 复核归档。
如需在原版本重跑，将校验过的两包按相对路径分别放在工作目录的 `old` 和 `new` 下。
附加 `--directory 工作目录 --sdk 版本文件`，版本文件为以脚本中六个 TAGS 为键的 JSON 对象，
值分别指向对应的 Python 解释器或 Node SDK 包目录。重跑会核对八份文件、SDK 版本和归档观测。
仅本次读取合同可据此验收。原生执行、状态持久化、真实命令断线恢复与部署未重新测试。
