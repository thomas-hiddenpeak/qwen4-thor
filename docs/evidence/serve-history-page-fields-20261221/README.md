# 保存分页游标前核对每条历史记录

[#1156](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1156) · A07、A08、A12、Q01 · L1。
[使用说明](../../SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查) · [源码摘要](helpers.json) · [验证清单](change-validation.json)

## 业务结果

旧助手会把第二条只有 ID 和未知类型的记录，或缺状态的函数结果连同正确游标一起交给应用。
两端现在先按原入口和多代理选择校验整页。保留原租户、请求选项和最后确认的游标，读取失败时由调用方判断是否再次读取。
工具参数和嵌套业务内容仍需应用核对。回退至 `068037d88` 时按相同合同另查每一项。未改变服务、持久化、独立客户端归档或设备。

### 原生历史和公开合同

复用[探针和链接摘要](../serve-history-media-pages-20261221/native-link.json)获得 [13 次原生 CPU 结果](native.json)。
输入准备、持久化和读取采用项目代码，回答由探针提供固定文本。六种消息和一组自定义工具历史读回成功。
另六次向非助手消息写入非空阶段均被拒绝。旧版已存的阶段继续按[原会话记录](../serve-message-append-history-20261220/README.md)处理。

[三个校验入口](contracts.json)各核对 213 组。旧版普通输入页和多代理页分别误拒六种真实消息，原因是非助手的空阶段与助手的输入分段不在原 SDK 列表声明中。
两份发布声明现引用已存消息的结构。混用生成文本和助手提交的输入分段仍会失败。
项目校验器还修正五组 MCP 审批标识冲突。标准 JSON Schema 与单文件 OpenAPI 的标准校验不比较两个任意字符串值，配套校验器执行 `x-q4t-approval-alias`，两端源码助手也执行该核对。
[此前 235 组合同](../serve-history-function-contract-20261221/README.md)在三个入口的结果逐项不变。

### 六版 SDK

[新旧对照](observed.json.gz)使用真实 SDK 和内存传输。复用[原有版本、身份模拟和一次读取限制](../serve-conversation-item-read-20261221/README.md)，共 18 种入口。
会话每组合 79 次，普通和 beta 输入各 92 次。每次最多一个 GET，核对路径、选择、游标和重试计数。每次失败后仍可按原进度重读。
原版交出 4,734 页，现保留 2,412 页，拒绝 2,322 页。数量包括反例和选择组合，不推算线上错误率。

* 首轮单元检查两端各失败 7 项。简化样本缺少实际响应会有的属性或使用了请求文本，改用对应入口的资源形态，原来的投影和游标断言保留。Python 86 项、Node 78 项，合同 45 项、生成表 9 项、生成协议 62 项通过。
* 对照[字段选择](../serve-history-selectors-20261221/README.md)和[媒体](../serve-history-media-pages-20261221/README.md)。8,082 次原样复现。另 180 次精简模拟回包单独保留为拒绝反例，补齐正例后再核对原来的游标、选择与不透明数据。这些变化没有改写历史记录。原分页恢复、首次错误和断线 810 次保持一致，单项查回 5,742 次不变。
* 不修改既有 SDK 恢复表。当前增加的是同一请求的字段对照，无新增写入或断线恢复路径。

## 复核

在本次提交的仓库根运行。第二条命令使用[项目固定环境](../../../tools/serve_protocol/requirements-schema.txt)。

```sh
python3 -IB docs/evidence/serve-history-page-fields-20261221/verify.py
python3 -IB docs/evidence/serve-history-page-fields-20261221/contracts.py --contract
python3 -IB tools/serve_responses/receipt_shapes.py --check
```

第一条加 `--sdk SDK_JSON --before 原源码目录 --source 新源码目录` 可复跑内存传输。按[前版说明](../serve-conversation-item-read-20261221/README.md#复核和回退)准备 SDK 映射和同版 write_client 文件。
合同加 `--baseline 目录` 可复核旧版，两份 JSON 文件取自基线提交的 docs。
[native.py](native.py) 依次接收已核验 CPU 探针、临时工作目录、新输出文件。不访问模型、线上端口、外部媒体或真实供应商。
