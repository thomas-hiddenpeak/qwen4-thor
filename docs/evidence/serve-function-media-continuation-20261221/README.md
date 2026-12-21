# Responses 函数结果的续答与会话追加

[重开 #1077](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1077) · 2026-12-21 · A01、A07、A08、A12 · L1

[调用示例与选项](../../SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果) · [两包摘要](readback.json) · [回执](change-validation.json)

旧版用会话追加条件检查所有工具结果。绑定了会话的 Responses 仍使用 Responses 输入合同。
[生成器](../../../tools/serve_responses/receipt_shapes.py)从同一版合同选取函数结果的输出类型，
在组装和核对原提交时使用。自定义工具与直接追加保持原限制。两端单测另查原会话归属、
空值与缺省互换以及直接追加的 20 项上限。组装器只返回条目，不能证明业务已执行或写入成功。

## 可复核结果

[20 组内容](cases.py)区分函数专用 8 组、通用 3 组和拒绝 9 组。
包含[存储对照](../serve-history-media-pages-20261221/README.md#函数结果在两种历史中的空值)的 6 组合法空值或省略字段，
另有文本空缓存标记、文件空地址。反例包含错误细节、来源冲突、文件名控制字符和错误 Base64。

- 在 Thor 上复用[原生探针](../serve-history-media-pages-20261221/probe.cpp)及[链接记录](../serve-history-media-pages-20261221/native-link.json)。
  [80 次记录](native.json)覆盖函数和自定义工具各 20 次输入解析及 20 次直接追加。前者使用原生输入条目解析和分页，
  后者在新会话内连同匹配的调用追加。成功时核对原字段。不是完整模型请求，不读取媒体或外部 URL。
- [Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步及异步，[Node](client.mjs) 6.34.0、7.47.0。
  原响应、绑定会话两种续答各核对普通与 beta，另核对直接追加。每包 10 个入口各 200 次。
  仅在组装和原提交核对都通过时，使用 SDK 和离线传输捕获一次请求，核对路径和正文。
  [前后记录](observed.json.gz)中旧包通过 300 次，新包通过 620 次，修复 320 次误拒，其余 1,380 次没有发出请求。
  合法的 34 份不同正文通过项目合同。另有[原组装回归](../serve-tool-result-builder-20261221/README.md) 700 次一致。
- TypeScript 5.9.3 对两版 Node SDK 的[新用法](types.mts)及[原示例](../serve-tool-result-builder-20261221/types.mts)
  使用 `--strict --noEmit --target ES2022 --module NodeNext --moduleResolution NodeNext --skipLibCheck`。
  正例包括 SDK 的 ResponseInput，反例包括将 Responses 专用内容用于直接追加或其回执核对。
  运行时仍按实际调用种类、归属和来源作检查。

## 交付和复核

[独立八文件包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `2a390cd367f577daebf4e38b949025baac6e468aa5924d2963100adcfdef47d2`
变更 Python、Node 读取器与类型声明。回退至 [`2b6fccb77ff9`](../serve-response-stream-errors-20261221/README.md)
时，旧助手可能拒绝合法字段。应用保留原请求、工具结果与操作键，按目标入口核实。不要改写原文、重复提交或重跑工具。
未改动服务、检查点格式或设备 rev794。未测试模型、实时 HTTP、媒体读取权限或持久状态变更。

从项目根运行 `python3 -IB docs/evidence/serve-function-media-continuation-20261221/verify.py` 离线核对。
使用项目合同环境可加 `--contract`。六版 SDK 重放另加 `--sdk 文件 --work 目录`。
SDK 映射键见[验证器](verify.py)，值为解释器或 Node 包目录。工作目录下使用 `old.tar.gz`、`new.tar.gz`
和各自解压的 `old`、`new`。脚本校验两包和解出文件的摘要。重取 CPU 记录用
`cases.py 原生探针 临时目录 新输出文件`，临时目录和新文件放在本机独立开发目录内。
