# 助理历史中的推理别名和引用范围

2026-12-16。A01、A08、A12、Q02。离线校验与生成声明按 L1 验收。

## 用法

从同一提交读取声明和[配套校验器](../../../tools/serve_protocol/check_contract.py)，在项目已有的[测试环境](../../../tools/serve_protocol/requirements-schema.txt)中调用。旧声明缺少触发检查的扩展字段。八文件独立工具客户端不包含这套开发依赖。

~~~python
from tools.serve_protocol.check_contract import load_validators, strict_json

request = strict_json(raw_json)
load_validators()["chat"].validate(request)
~~~

`reasoning` 和 `reasoning_content` 是同一正文的两种字段名。任一缺省或为 null 时保留另一项，两个字符串须完全一致。不自动去空格或归一化 Unicode。

`url_citation` 允许空区间。起点和终点均为从零开始的整数，起点不得晚于终点，终点不得超过原始正文的码点数。按顺序计入分段中的文字和拒答，保留空白。顶层拒答说明不增加正文长度。已存消息的可见 `content` 会省略拒答分段，复核时优先使用 `original_content_parts`。检查只读取消息，不访问引用地址。

## 对照

[样本](relations.py)覆盖别名缺省和置空、字符组合、表情、非首条消息、多段拒答、空内容、第二条引用以及起止顺序。使用[生产 CPU 规划驱动](../serve-chat-tool-presence-20261214/plan.cpp)和当前库生成一次[原生回执](native.json.gz)。29 组接受，27 组拒绝。各入口共享同一批消息，已存页按公开转换构造，另以[原始两页](../serve-chat-mixed-history-20261212/http.json.gz)验证分页兼容。

| 入口 | 旧配套校验误接收 | 新配套校验与原生不一致 | 普通 Draft 2020-12 仍误接收 |
|---|---:|---:|---:|
| 文本、视觉、消息、Chat、Chat 预检，每个入口 | 26 | 0 | 26 |
| 应用声明与 OpenAPI 的已存消息页，每个入口 | 27 | 0 | 27 |

[前后结果与原始日志](observations.json.gz)记录了 8 项引用、14 项历史、6 项已存消息测试及生成一致性检查。已存消息测试首次因稀疏工作区缺原始回执清单，在准备夹具时退出。补取原提交的清单并核对内容后，只重验该组。计数不含首次失败。用标准库运行 [verify.py](verify.py) 可核对记录，使用上述测试环境运行 [result.py](result.py) 可从当前声明核对每一处错误位置与输入未变。

## 部署与回退

未修改原生执行逻辑，未向服务发请求，未启动模型。rev792 两包的 OpenAPI 仍为 8fb3ee04e0a6e1d8f7dd86892c95d38fc5fe54aabc5fc30043a8de4f4dfa771a。本次源码声明为 5891d86503c534469bc9af0b2c1a3d85e497293102dbd199516a4926a3c3142f。需要离线校验时将声明与校验器配套使用。回退到 07889818defba77631815058bb42b059a1b8011b 可恢复更新前的声明和校验。线上继续使用原生预检。此项随下一次有部署需求的阶段发行统一核对。
