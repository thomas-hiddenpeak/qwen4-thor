# 项目查询先核对注册原件的字节数

[#1430](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1430) 处理被实时覆盖的登记原件。原生在检查工具前限制每个 `definition` 的大小。
可对照 [Prompt 模板](../../../src/server/prompt_template.cpp)、[上限](../../../src/server/prompt_internal.h)、[序列化](../../../src/server/output_schema.cpp)和[字符串转义](../../../src/server/http_response.cpp)。

## 对照

* [样本](cases.py)取自[项目资料](../serve-verified-project-title-20261223/README.md)，沿用[两端的调用记录](../serve-prompt-catalog-tools-20261223/README.md)。
  对父轮和续答的独立原件分别检查 262,144 和 262,145 字节，覆盖中文、控制字符、引号、反斜线、有限小数和实时覆盖。
  工具字段分别省略、置空列表、保留一个函数。三组正例中两轮各自达到上限。
  中断反例从合法原件签发，仅变更父轮原件，不以失效的续答材料签发新断点。
* [主线对照](before.json.gz)取自 `c614bd220ace68d15281dfd0c7494b6e85f61c08`。六版 SDK 共 36 组、1,440 次本地模拟。
  840 次合法交付，200 次带工具的超限定义被拒绝。其余 400 次无工具或空工具列表的超限定义仍交付了项目标题。
* [修订后](after.json.gz)全部 600 次超限定义在发送前拒绝。840 次合法查回的请求与结果逐项一致。
  [验证器](verify.py)独立核对 5,600 次 GET 和 280 次只查回 POST 的方法、路径、分页、游标、标准与 beta 选择及多代理头。
* Python 176 项、Node 166 项定向检查通过。单轮覆盖本地读取、按 ID 查询及取消。第一次单测夹具缺少温度回显，
  补齐后复现两个读端均漏报，再修订。展开后的指令和实时参数不计入原件上限。
  数字按现有材料能表达的 JSON 表示计量。已解析的对象无法还原原始数字的全部拼写，临界值请保留原始记录。

## 在上限处查回

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1433#pullrequestreview-6473126163)发现了原件合规但查回失败的情况。
初始测试在上限处只检查单轮读取，已有两轮对照也未触发这个问题。对保留的项目请求补做单轮核对后，
Python 的 GET、取消和断点续读均复现失败，Node 在 GET 时就已报错。
原因是保存查回材料时加入了默认字段。改为复制原登记定义，读取时再推导默认值。
两端新增的三个成功对照和越界的续读反例通过。合法续读继续使用原确认序号，越界不发送。
上述 1,440 次 SDK 对照与修复快照之前的回放结果逐字节一致。

用 `python3 -IB docs/evidence/serve-prompt-size-20261223/verify.py` 离线核对。
持项目独占租约时可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)复放。
本项未发起真实工具调用、未启动模型、未变更服务或持久状态。

[八文件包](../serve-prompt-size-reader-20261223/README.md) · [十文件包](../serve-prompt-size-package-20261223/README.md) · [十六文件包](../serve-prompt-size-title-20261223/README.md)
