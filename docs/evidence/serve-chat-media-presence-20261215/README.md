# Chat 媒体历史中的省略与显式空值

[逐项表](matrix.csv)记录了图像、输入音频、内联文件和历史助手音频 ID 四种续聊。每种先省略全部可选字段，再分别把冻结合同的 26 个顶层可空字段设为 `null`，最后同时传入 26 个空值。共 112 种正常输入。两包的 OpenAPI 文件逐字节相同，核对两侧摘要后共用一次校验。112 种都通过了冻结参考声明和随包声明。

另有 8 个对照，逐一删掉内层来源或格式，或将它们置空。两包均拒绝 8 个，参考声明拒绝 7 个。仅保留文件名时，参考 schema 没有约束来源数量。q4t 的 [Chat 文件入口](../../../src/server/file_input.cpp)需要恰好一个来源。发送内联数据请提供 `file_data`，使用既有文件请提供 `file_id`。仅凭文件名无法读取上传内容。

## 客户端调用

- Python 2.8.1 和 2.33.0 将 `moderation` 放在 `extra_body` 中，例如 `extra_body={"moderation": None}`。其余 25 项可直接传入。Python 3.42.1 和 3.55.1 均可用具名参数传这 26 项。
- Node 6.34.0 和 7.47.0 直接传对象。表中的 `direct` 表示该次序列化没有另走扩展参数。只验证 JavaScript 运行时。
- 六版客户端在进程内捕获了 720 份 POST 正文，包括 48 份对照。按 JSON 类型和值比较，未出现静默删键。捕获端统一返回占位的 400，以便不接触服务。该状态不参与 schema 判定。没有模型请求或真实上传，未验证素材解码、对象归属、有效期与推理结果。
- 初次采集在 Python 3.x 缺少 `httpx` 时中断，未产出完整归档。按各版本现有依赖分别使用 `httpx` 和 `httpx2` 后完成，未安装其他包。

## 复核

在仓库根目录运行 `python3 -IB docs/evidence/serve-chat-media-presence-20261215/verify.py`。验证器从[捕获正文](capture.json.gz)重建表格，检查[声明判定](schemas.json)和[两包的身份](../serve-guardian-readers-20261215/registration/packages.json)。

需要重算时可增加 `--official PATH` 指向对应摘要的冻结 OpenAPI JSON，沿用项目的 `jsonschema`。增加 `--sdks PATH` 则从本机配置中读取 `sdks` 映射，键为表头版本，值为 Python 解释器路径或 Node 包目录，使用原版 SDK 和内存传输重放。两项均不启动模型。
