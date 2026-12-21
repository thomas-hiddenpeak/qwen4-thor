# Responses 客户端动作结果的来源

[#1164](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1164) · L1 · 基线 `c4c107c982323e0719a3fb3e92c925879d034725`。
[客户端说明](../../SDK_METHOD_COMPATIBILITY.md#客户端动作的结果) · [独立包](readback.json) · [输入与证据](change-validation.json)

## 对照场景

沿用[同批函数分派](../serve-response-result-owners-20261221/README.md)的项目查询对照。
原始输入仅含文本。分别加入找不到原调用的补丁、本地命令、计算机结果，旧包仍交出同批待办。
改用合成原件逐一核对合法失败、重复来源、不同类型、缺失前缀、改写后的条目及正文。
本组检查读端，未执行这些动作，没有用合成结果证明服务端生成、接受截图或实际续答。

- 传入请求后，先冻结原件的归属和可见内容。已知记录按条目 ID 和调用 ID 核对。完整历史拒绝无来源结果。
  未解析引用可隐藏原调用，已知的类型、ID、调用方和原结果仍可用于拒绝冲突。历史不能证明动作已执行。
- 参照 `include/q4t/server/local_shell_history.h` 的两种别名，区分实际目标和旧式结果的展示值。
  既有条目可从存储恢复原目标。只有已知省略目标的旧式原件可用别名还原，读取器不会改写 SDK 对象。
- `src/server/responses_input.cpp` 保留补丁结果的缺省、空值和空串区别。
  中间包 `7457e3f0da48` 曾将缺省与显式空值视作相同，补充解析引用和六版 SDK 的双向反例。未交付中间包。
- 参照 `src/server/responses_state.cpp` 的计算机结果缺省状态和安全确认空值处理。
  `src/server/conversation_state.cpp` 可隐藏截图地址。核对保留的文件和确认记录，单元另测显式选择、地址改变和隐藏。
  失败诊断、托管配对、执行权限和设备状态保持原有边界。

## 评审修正

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1165#pullrequestreview-6436449256)在 `82627fd26` 上发现三项 P1。保留首版提交的轨迹。
补充消息、调用和审批提案已占用 ID 的反例，保留未解析引用和已知旧式本地别名。
按 `src/server/responses_program.cpp` 和输入合同拒绝省略或清空程序子补丁的调用方。
单元另测截图地址从无到有。直接提交的文件记录不能新增地址，从引用恢复的历史可能已隐藏地址。

## 定向验收

Python 2.8.1、2.33.0、3.42.1、3.55.1 使用同步和异步入口。Node 6.34.0、7.47.0 使用同组记录。
[原始轨迹](observed.json.gz)来自内存传输。逐条检查普通和 beta 的 GET、SSE、数字断点、截断后 GET、按原键查回 JSON 或流。
冲突不确认终态。回填另比对本地构造、按 ID 读取后的构造、完整路径与请求体。拒绝后没有发送续答。
有未解析引用且缺少声明时只验证读取。样本计数不代表生产故障率。

| 每包观察 | [旧包](../serve-mcp-decision-echo-20261221/readback.json) | 新包 |
|---|---:|---:|
| 交付工具 | 8,280 | 2,400 |
| 冲突读取 | 0 | 5,880 |
| 在 GET 阶段阻止回填 | 0 | 780 |
| 在本地组装时阻止回填 | 0 | 780 |
| 成功组装并发送到内存传输 | 2,200 | 640 |

[原组装用例](../serve-tool-result-builder-20261221/README.md)700 次观察与旧证据相同。两端单元覆盖结构化回答、游标、引用解析和截图 GET 投影。
在本次交付提交的仓库根目录执行 `python3 -IB docs/evidence/serve-client-action-receipts-20261221/verify.py`，核验文件身份及全部轨迹。
重采时按 [collect.py](collect.py) 提供 SDK 路径表、包含 `old` 和 `new` 目录及同名压缩包的工作目录和全新输出路径。
八文件包仅改变 Python 和 Node 的流式读取器。回退至 `aa9cc9240fbd` 时，按原调用和业务账本手工复核三类结果，保留已确认位置和原件。设备 rev794 不变。
