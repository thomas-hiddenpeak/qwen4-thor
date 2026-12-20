# 已存 Responses 的工具设置与续读

2026-12-21 · [#1103](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1103) · A01、A07、A08、A12、Q01 · L1 · [调用方操作](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)

## 交付和回退

[八文件独立包](readback.json) SHA-256 为 `204d0e1eac77d56c45bff242c2f091af4768f73372688b0357f9667838cf5635`。
仅更新 Python 和 Node 的 Responses 读取器。使用[核验步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)确认版本。
不改设备程序、已存记录或检查点格式。在途任务保留原版本。
退回 [`7c60c6bdb3f8`](../serve-structured-refusal-20261221/README.md) 或 rev794 随包客户端时，
应用须先按完整创建体逐个核对快照与存储结果，冲突时暂停轮询、工具执行和答案交付。保留原键，不重发创建。

## 对照方法和结果

从[真实异步函数、自定义工具](../serve-async-business-20261113/business.tar.gz)和
[程序工具回填后的结构化回答](../serve-program-choice-20261216/http.json.gz)读取请求及 SSE。
原流、同 ID 的终态、按键查询和分段读取均使用内存传输。仅原流保持录制字节，
JSON、续读与冲突样本由[生成器](cases.py)派生。重放不证明变体可在原生服务创建。

按原生执行、投影和模板规则检查缺省选择、并行和次数限制。
注册提示可能补齐省略值。省略与显式空值分开覆盖。
[Python](../serve-structured-dispatch-20261220/read.py) 2.8.1、2.33.0、3.42.1、3.55.1 各有同步及异步两种读法。
[Node](../serve-structured-dispatch-20261220/read.mjs) 6.34.0、7.47.0 各一种。普通和 beta 各占一半。

| 新旧包配对读取 | 次数 | 新版行为 |
|---|---:|---|
| 匹配的工具和最终回答 | 2,460 | 保留 1,640 次工具和 820 次结构化答案 |
| 开头或进度冲突 | 1,200 | 不提交出错事件。按键查回不向业务交出新 ID |
| 终态冲突或缺字段 | 3,000 | 按键、按 ID、从头读和从序号 1 恢复均停止 |
| 后台流自然中断后 GET 返回冲突 | 300 | 保留进度 1，不采用冲突结果 |
| 有查回回调的后台原流出现冲突 | 900 | 首帧、进度和终帧都在提交前拦截，不另发 GET |
| 提示模板设置变化或原生字段缺失 | 720 | 540 次流内或查回结果冲突，180 次按 ID 查回缺项 |

旧包在上述 6,120 个反例中均交出了工具或答案。378 个相关测试另核对了队列 ID、注册提示、简略通知、
原游标修复后续读、本地工具预算、项目记录查询和拒答。没有启动模型、访问网络服务或实际派发工具。

本次检查请求与各次回显的一致性。原游标对象保留读取时看到的模板设置。
数字位置或 `q4t_rc1` 恢复后无法推断前缀中由提示补齐的选项。
设置始终一致、实际调用却与继承的选择冲突时，由应用先核对再执行，见 [#1105](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1105)。

## 复核

仓库根目录运行 `python3 -IB docs/evidence/serve-response-tool-defaults-20261221/verify.py` 可逐项核对[已保存的观测](observations.json.gz)。
重新采集可加两个位置参数。第一个为独立工作目录，含核对过的 `old.tar.gz`、`new.tar.gz` 和
`old/`、`new/` 下对应八份源码，第二个为 SDK 版本到 Python 解释器或 Node 包目录的 JSON 映射。
[验收输入](change-validation.json)固定了回滚凭据、工具实现、录制样本和驱动。
