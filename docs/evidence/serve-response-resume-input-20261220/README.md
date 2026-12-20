# Responses 从已确认位置恢复时核对同一轮输入

2026-12-20 · [#1001](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1001) · A01、A07、A08、A12、Q01 · L1

在程序查到发行号 792 的[原始回答](../serve-program-choice-20261216/http.json.gz)中，读取器先确认序号 1。
应用重载原请求时，如果误把同一调用的结果换成版本 1，旧包仍会交出 792 并提交序号 17。
同样的问题会发生在丢失生成指令、推理设置或输出上限时。响应 ID、调用 ID 和工具策略均可保持不变。

## 如何接续

新任务使用[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `49cd3d552bcc`。
签发位置与恢复位置都要传入原始请求及同一份本地引用资料。输入包括用户消息、媒体引用和工具回填。
核对实际提交的 JSON。回填字符串中的空格也属于输入。保留省略和显式空值的区别。
Python 的 `extra_body` 先合入请求，恢复助手直接接收该 JSON。不要把传输层配置传入请求正文。
检查点仍为 `q4t_rc1`，只保存位置、进度、版本及摘要。应用自行保管原请求、签发版本、检查点和操作台账。

- 普通及 beta 的 `resume_stored_response`、异步版与 `resumeStoredResponse` 在发 GET 前先核对。
  如果自行打开 SDK 流再交给读取器，读取器只能在消费事件之前核对。
- [旧包](../serve-chat-stored-presence-20261220/README.md) `5bad7f73ba83` 的任务沿用原包，回退时也逐任务保留签发版本。
  摘要内容已经变化。旧检查点不能证明新增字段相同。跨版本或跨语言不匹配时保留原位置，使用签发端核对。
  不可重发创建、降为数字位置或凭旧回答执行工具。
- 核对限于传给读取器的 JSON 和本地资料，无法核实文件 ID 后的文件字节、未提供的服务端历史、首次读取前已被改错的输入或工具副作用。
  Node 在计算摘要时临时序列化输入，内存随消息和媒体大小增加。数字拼写及罕见键排序仍可能影响跨语言交接。

## 如何核对证据

[新旧实测记录](observations.json.gz)使用四版 Python SDK 的同步与异步入口、两版 Node SDK，普通和 beta 均通过内存传输。未运行模型、执行工具或变更设备。
程序工具回答来自原记录，函数、自定义调用和图片引用为[受控样例](../serve-responses-progress-20261219/verify.py)。不代表图片文件或后端的实际验收。

| 检查 | 观察结果 |
|---|---|
| 原游标和签名检查点的 1,640 组新旧对照 | 旧包均返回终态。改变输入或选项的 1,280 组在新包上只读取中断前的事件，无续读 GET、无回答或调用，位置保持 1。360 组合法续读结果和目标一致 |
| 新旧包互换程序回答的检查点 | 40 组均拒绝并保留原位置。首次校验误把旧版本也预期为在 GET 前拒绝。保留实测，旧包 20 组先发 GET，新包 20 组均未发续读 GET |
| [历史续读回归](../serve-responses-progress-20261219/README.md) | 每包 500 组，含数字位置、直接读取、事件缺失和结构化错误，逐项与历史结果和 URL 相同 |
| [跨语言签发和恢复](../serve-response-checkpoint-20261216/README.md) | 每包六个 SDK 进程分别签发，另一种语言读取，每包 90 组。合法终态和错误位置保持一致 |

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1002#pullrequestreview-6428847744)发现候选 `4a4ea82d3` 漏查随机种子、上下文压缩、图片策略、访问方案及风格。该候选未交付。
上述对照已包含这五项的 600 个错配和 120 个原样续读。它们使用受控选项和相同回包，验证本地核对，未要求服务回显这些字段。
两端单测还从应用合同取出全部 40 个创建字段，逐项确认省略改为显式 null 会被拒绝。回执核对该清单与原生入口一致。

在仓库根目录离线复核。需要重新采集时准备项目 SDK 路径表 `SDK_PLAN`，其中 `node` 为运行程序，`sdks` 映射到六个已安装版本。
先按[摘要表](readback.json)核验两包，`OLD` 指向基线 `68071ad94` 的独立包，`NEW` 指向本次独立包。

```sh
d=docs/evidence/serve-response-resume-input-20261220
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/resume-input.XXXXXXXX)
mkdir "$w/old" "$w/new"
cp "$OLD" "$w/old.tar.gz"
cp "$NEW" "$w/new.tar.gz"
tar -xzf "$w/old.tar.gz" -C "$w/old"
tar -xzf "$w/new.tar.gz" -C "$w/new"
python3 -IB "$d/verify.py" "$w" "$SDK_PLAN"
```

重采输出保存在本次独立目录。每次重采使用新目录，避免复用旧版的签发记录。
