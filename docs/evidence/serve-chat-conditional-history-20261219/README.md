# Chat 多轮历史的条件默认值与回填

[#872](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/872) · [客户端用法](../../SDK_METHOD_COMPATIBILITY.md#chat-多轮历史的空值与工具结果) · 2026-12-19，Thor L1

以 `46363aed1` 为基线。[首败和复测](regression.json.gz)保留所选用例、预期和原始比较结果，去除了机器路径。
62 条中，`message-content-assistant-null` 的预期与原生、请求 schema 及已有多轮用例矛盾。
存储写入也会为合法省略的正文填入 null。仅修正测试预期，在同一探针复测这一条，沿用其他 61 条。
增加两个入口的逐角色回归，保留缺失正文、非助手空正文和无效内容片段的反例。另复核过现有音频引用、
已存多页与旧式结果的单元用例。

## 六版回填与原生工具选择

[观测](observation.json.gz)记录 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步客户端与 Node 6.34.0、7.47.0
调用 `chat.completions.create` 在内存传输上实际送出的 JSON。每版 24 条独立输入，另有 5 组先读回复再提交历史。
回复为固定夹具。验证正常与异常的参数字符串、调用 ID 与顺序、同名旧式函数的空结果、拒答和去掉音频数据的引用。
错误参数须经错误回填路径。原文不会被当作可执行参数。

每版的 24 个输入及 5 个投影与预期逐字段相同，因而只对同一组正文跑一次原生与 schema 对照。
Chat 和 preflight 各 29 条。探针新增可选的 `report_plan`，仅计划成功才返回实际并行开关和旧式输出标志。
每个入口有 3 个音频引用通过计划，均按预期在渲染前停下。探针没有私有存储，未验证 ID 的权限或有效期。
[已存音频的早期业务验证](../serve-audio-history-client-20261214/README.md)保留原适用版本。本轮未发 HTTP，
未运行模型、执行工具、读写私有存储或检查 SSE。结论适用于上述范围，A01 仍有其他组合待核。

## 复核与回退

在源码根目录执行。第一条仅读取记录。重新采集需要项目的 schema 依赖，以及按版本登记 Python
解释器和 Node 包目录的 `SDK_PATHS` JSON 文件，键同 [TAGS](verify.py)。使用新的输出目录。

```sh
d=docs/evidence/serve-chat-conditional-history-20261219
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/history.XXXXXXXX)
python3 -IB tools/serve_protocol/build_probe.py --output "$w/probe"
python3 -B "$d/verify.py" --collect "$SDK_PATHS" --probe "$w/probe/contract_probe" --output "$w/observation.json.gz"
```

此次只改源码中的验证工具、用例和说明。服务端与客户端运行代码、独立客户端包和设备 rev794 均未修改。
需要回退检查工具时可在独立工作区使用上述基线，原有错误预期仍会复现。无需切换服务包。
