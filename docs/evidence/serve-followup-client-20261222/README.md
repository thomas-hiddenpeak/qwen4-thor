# 将工具续答客户端单独交给应用

[A07、A08、A12、Q01 · #1340](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1340)
· [选择与验包](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包)
· [文件清单](readback.json) · [变更回执](change-validation.json)

## 同一份源码

[固定提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/9326168f92dcf14888fcc186abec61df68521ee5)
提供 `LICENSE` 和三个模块各自的 Python、Node 与类型声明。
`q4t-responses-tool-followup.tar.gz` 的 SHA-256 为
`eaf76a533654b584c941166b131a3736752a2ceedab496a433e2bf8e48e40179`。
普通 Chat 和 Responses 八文件包仍为 `4397d63ba34b`，
回退 `2bba9d471dc3`。这些包的读写入口不能混装。

构建工具核对登记、说明、回执和文件清单。完整历史用固定提交，
浅克隆可在十个文件的内容和执行位全部相符时从选定提交复建。两者仍须通过相同的归档摘要。
只读验包无需展开文件或取得旧提交。
[单元检查](../../../tools/ci/test_client_handoff.py)覆盖文件缺失、换包、截断、改动后重建、旧版和原文件保护。
[交接检查](../../../tools/ci/test_serve_handoff.py)区分源码匹配和包实物校验。
分级检查的初次运行还发现，隔离目录中的会话字段表生成器缺少 `web_contract.py`。
[选择器回归](../../../tools/ci/test_check_change.py)补齐该源码依赖，并验证更改该文件会触发表一致性检查。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1341#pullrequestreview-6460807882)后
复现只改写入模块执行位仍显示匹配、空 SDK 路径表误用旧记录两项问题。
补验执行位变化和深度为 1 的检出。空对象、空数组、null、空路径、缺版本和路径不存在均拒绝，
原记录字节与修改时间不变。有效配置重新采集的结果与原始记录一致。

## 隔离回放

[已知 ID 的 620 项](../serve-partial-sync-inputs-20261222/README.md)和
[按键的 1,140 项](../serve-tool-key-inputs-20261222/README.md)均来自已核验的六版 SDK。
[驱动](verify.py)验证包后解压到新目录，Python 在隔离模式运行并核实实际导入位置，Node 用解包目录的绝对文件 URL 导入。
两路一共 1,760 项，920 次仅查回 POST 和 2,880 次 GET。每一项的结果、请求路径与原记录一致，
包括普通与 beta、排队、审批、分批回填、冲突和断线。[独立包回放摘要](observed.json)按两路保存。
内存传输，无模型启动、服务写入或设备登记。回退使用上述提交的同版源码。

从仓库根目录运行 `python3 -IB docs/evidence/serve-followup-client-20261222/verify.py`
离线核对记录。重新采集时在项目独占租约内追加已核验的新包路径和
[SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。路径表须含六个版本各自的绝对路径。将包放在可创建临时目录的开发位置。

[类型示例](types.mts)使用 TypeScript 5.9.3。分别以两版 Node SDK 检查成功示例与六个预期类型错误。
将示例放在与 `new/` 同级的 SDK 测试目录，`new/` 为新包解包根目录。
声明本身独立检查，再核对使用 SDK 的示例。

```sh
tsc --strict --exactOptionalPropertyTypes --module NodeNext --target ES2022 --noEmit new/tools/serve_responses/*.d.mts
tsc --strict --exactOptionalPropertyTypes --module NodeNext --target ES2022 --skipLibCheck --noEmit sdk/types.mts
```
