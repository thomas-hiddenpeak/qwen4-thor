# 历史页中的动作、工具声明与代理身份

[主单 #1201](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1201) · [使用和恢复](../../SDK_METHOD_COMPATIBILITY.md#查回动作工具声明和代理身份) · [助手摘要](helpers.json) · [验证输入与产物](change-validation.json)

L1，基线 `93b4c9053e16`。历史分页用同一提交的完整源码。服务端、存储和设备主备包不变。

## 为什么修复

即使动作坐标是布尔量、待确认项缺 ID、工具调用方缺标识，原来仍能提交下一游标。
[生成器](../../../tools/serve_responses/receipt_shapes.py)在每种读取入口的字段表中关联成员规则，共 35 组，含此前 5 组检索和解释器字段。
消息和工具返回的分段内容仍按原角色与投影核对。声明中的用户模式、工具自定义 JSON 和应用字符串保持原样。
读取不会验证授权、执行动作、访问 URL 或判定写入结果。

## 验证和例外

* [回放](verify.py)从[原生记录](../serve-history-selectors-20261221/native.json.gz)取续页对照，另构造多条记录和反例。
  427 个页面或单项覆盖普通和 beta 输入、带多代理头的 beta 输入、会话列表及单项。包含无效尾项、来自不同路由的合法差异和自定义属性。
  四版 Python 的同步及异步和两版 Node 在内存传输上核对身份模式、路径、参数、已保存的游标和每次唯一的 GET。
  [旧版](before.json.gz)与[新版](after.json.gz)各 7,686 次，3,042 次结果一致，4,644 次误收均已拒绝。计数含同一案例在多种客户端与身份下的重复观测。
* [初始合同对照](original-contract.json)中，国家代码、位置文本和域名的末尾换行各在五个入口被放行。共享模式改为绝对结尾。
  项目校验器接受 169 项，拒绝 258 项。JSON Schema 和独立 OpenAPI 校验各另接受 5 项 258 字节城市名。
  通用校验器忽略自定义字节约束。项目校验器和 Python、Node 读取器仍要求最多 256 字节。
* [检索与解释器](../serve-history-tool-members-20261221/README.md)的 6,246 次读取和[历史分段](../serve-history-content-parts-20261221/README.md)的 4,320 次读取与先前结果一致。
  个别数字的拼写、精度和已处理集合另做原始响应单测。最初单测混用两个入口的游标参数，修正后分别验证。
* 无模型启动，无真实工具或网络请求。用 `python3 -IB docs/evidence/serve-history-structured-20261221/verify.py` 复核记录及源码身份。
  安装已有合同测试依赖的环境可加 `--contracts`。用 `--sdk` 传入本地 SDK 路径表，键为驱动中的版本标签，值为 Python 解释器或 Node SDK 目录。
  加 `--before` 指向基线的 `tools/serve_responses` 以重放旧版。

## 独立包和回退

[八文件独立包](readback.json) `1a9e223dc462` 与[回退包](../serve-batch-generation-20261221/readback.json) `97ffd04adf30` 仅两端读取器的三条搜索表达式变化。
[打包核对](package.py)逐文件核对两份归档并从解包目录分别运行 [Python](lookup.py) 与 [Node](lookup.mjs)。
两包各 12 次按原键查回。正常与末尾换行各半，均只请求原路径一次，查询行为保持一致。
按[指南](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)生成和核验。旧任务保留原签发包。
历史分页助手不在包内。源码退回 `93b4c9053e16` 后，先核对嵌套成员、末尾换行、原呼叫和已确认 ID，再推进游标。
