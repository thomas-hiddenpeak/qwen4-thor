# Chat 视频时间戳和视觉来源计数

2026-12-16，A01、A08、A12、Q02，L1。适用于显式视觉请求、Chat、Chat 预检和已存消息的应用声明及 OpenAPI。
[原生规划](../../../src/server/chat_contract.cpp)对每个请求最多接受 8 个图片或视频来源。
[时间戳](../../../src/server/media_admission.cpp)按双精度秒值比较，范围含 0 和 86400。
显式时间戳与帧一一对应，后一帧必须更晚。省略时按 24 帧每秒从零计时。不同视频分别计时。

## 如何接入

使用同一提交的声明与[配套校验器](../../../tools/serve_protocol/check_contract.py)。
在仓库的合同检查环境中读入原始 JSON，保留精确小数和重复键检查。

~~~python
from tools.serve_protocol.check_contract import load_validators, strict_json

chat = strict_json(raw_json)
validators = load_validators()
validators['chat'].validate(chat)
validators['preflight'].validate(dict(request=chat))
~~~

在[已存消息读取示例](../../APPLICATION_SERVICE.md#python-读取已保存的-chat-输入)中，
Python 辅助函数也使用配套校验。存在 `original_content_parts` 时从该原件计数，
一个视频展开的 32 张图片仍算一个来源。没有原件时检查 `content_parts`。
分页校验只看到本页，重新提交时要核对完整历史。跨页汇总仍由独立 Chat 客户端和原生层执行。
文件展开后的页数、图像内容、几何和设备资源继续交由原生准备及准入处理。

## 复核结果

[28 组样本](timeline.py)用同一 PNG 和原生传输解码构造帧。
[CPU 驱动](probe.cpp)调用规划与提示准备，复用[程序工具阶段](../serve-program-choice-20261216/README.md)
核对的 1,152 个源码输入和 14 个链接库。[原生记录](native.json.gz)接受 9 组，拒绝 19 组。
包含浮点转换后相同的两个时间值、仍可区分的相邻双精度值、不同消息、
第 32 帧、多个视频及第 9 个来源。没有解码像素、加载模型或接触 GPU。

| 每个入口 | 合法保留 | 误接收 | 拒绝无效输入 |
|---|---:|---:|---:|
| 旧普通与旧配套校验各自 | 9 | 11 | 8 |
| 新普通 Draft 2020-12 | 9 | 7 | 12 |
| 新配套校验 | 9 | 0 | 19 |

[五个入口的离线对照](compare.py)中，原来漏过的 8 种时间错误和 3 种超量均已拦截。
普通声明增加不重复约束。帧数关联、双精度严格递增和跨消息总量仍须执行配套校验或实际预检。
样本的已存页按原生投影构造，未将错误记录写入设备。

[Python SDK 四版](pages.py)通过模拟 HTTP 分别查询上述 28 页和
[两页真实历史](../serve-chat-mixed-history-20261212/http.json.gz)，合计 120 GET，
44 次合法读取内容未变，76 次拒绝。使用环境内已有校验库，无安装及网络访问。
[证据](observations.json.gz)还保留最早接入辅助函数时，拒答对照夹具缺少普通校验器的 KeyError。
补齐同一声明的普通对照后，9 项已存消息、19 项历史与 28 项分级门禁通过，生成一致性通过。
从仓库根目录用 `python3 -IB docs/evidence/serve-chat-video-contract-20261216/verify.py` 可复核。

源码 OpenAPI 包摘要为 `e2c40b9087ed09d2aad4eb2e0b5a1c055cee3b579769fbe4049d4092d9fd3bf0`。
设备 rev792 随包声明保持 `8fb3ee04e0a6e1d8f7dd86892c95d38fc5fe54aabc5fc30043a8de4f4dfa771a`。
独立八文件客户端没有变化。服务端已执行本组约束，随包同步留到综合发行。
