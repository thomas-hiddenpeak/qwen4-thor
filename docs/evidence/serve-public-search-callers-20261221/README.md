# 按公开声明选择搜索函数和解释器

[#1175](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1175) 的 L2 源码交付，基线 `a42ca570f1d9f795cf0c4e845b2bcd804dbe21db`。回退到该版后按类型选择搜索，独立核对解释器的调用方，自动容器使用默认内存时省略字段。设备 rev794 和独立客户端未切换。[使用说明](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)

## 原生准备

[原生探针](probe.cpp)按普通创建、普通计数、beta 创建、beta 计数四种配置核对共享准备与最终输出约束。复用[上一版链接记录](../serve-public-tool-choice-20261221/preparation-link.json)和[上一版原生来源](../serve-native-computer-20261221/revised-sources.json.gz)。每个输入对应连续四行。离线比较不验证远程目录或实际 token 数。

* [128 个请求](cases.py)包含网页、预览和文件搜索，直接与列表选择，重名后缀、命名空间、历史更新和两种解释器容器。此前有 [37 个误放行](before-native.txt.gz)，其中 18 个选择了内部搜索别名，19 个用了无效调用方。修订后[最终结果](final-after-native.txt.gz)和[十个本地入口](preflight.json.gz)均符合预期。
* [另 24 个请求](../serve-program-tool-choice-20261221/review_cases.py)复用 [#1177 的原生失败](../serve-program-tool-choice-20261221/review-ready.txt.gz)。解释器直接和历史声明中的显式内存空值均能通过，[最终结果](final-review-after-native.txt.gz)与固定 SDK 预期一致。只在解释器校验及执行绑定的配置副本上应用默认值。用户原声明、普通建容器和显式内存配置均保留。
* [12 个单元](required.txt)验证生成、登记、计数、公开名与私有绑定、调用方和配置副本。[实机候选](units.txt)和最终版均通过。另有一项评审反例，合计 [13 个最终单元](final-units.txt)。未启动解释器或执行搜索。

## 两次独占租约

最初预算为一次启动、16 条业务请求和 15 分钟。[候选引擎](native.json.gz)的摘要以 `c37f3ee67cec` 开头。两次使用同一二进制和协议。合计两次启动、16 条请求，驱动内模型阶段合计约 64 秒。

1. [首轮](initial-http.json.gz)前 13 条已完成断言，8 个错误返回 400 及对应字段，5 个有效计数返回正数。第 14 条返回 HTTP 200，公开函数名为 `q4t_web_search_0`，参数为 `{}`。成功响应的 `error` 是空值，[驱动](device.py)打印它时取字段抛错。[日志](initial.txt)和[租约](lease.json)保留原失败。第 14 条通过原始响应离线核对，未重发。
2. [补验驱动](finish.py)核对原候选、清理和已收回的响应，单开[第二次租约](finish-lease.json)，仅发[未完成的两条请求](finish-http.json.gz)。关闭工具选择后返回 42，解释器的公开声明保留内存空值。随后 Chat 回答 15。两次均正常退出、释放端口，13 份受保护文件一致。租约的部署目录和日志中的工作区绝对路径已改为相对标记。

## 错误定位复核

实机后做了 L1 错误定位修订。[实机源码清单](sources.json.gz)和[最终源码清单](final-sources.json.gz)有四项差异。保留[实机版输入转换](http-responses-input.cpp.gz)及[先前结果](after-native.txt.gz)。提前检查调用方改变了 6 个原有错误的字段或提示。现在仅在同一字段的历史声明出错时取原有输入合同的具体错误。另有[两个原已拒绝的名称](review-after-native.txt.gz)因前缀判断被改了错误码。最终只检查本次实际绑定的搜索别名。全部原先已正确判断的样例均保留原错误信息。

[最终引擎](final-native.json.gz)使用相同构建来源重编，[原生探针](final-after-link.json)另用实机保存的 15 条 Responses 请求做四路复核。探针只登记 `base`，原模型名第一次均报 [model_not_found](captured-plans.txt.gz)。仅将模型字段改成探针登记名，保留[重放输入](replay.jsonl.gz)。[重放结果](replay-plans.txt.gz)的接受或拒绝、错误码、字段、提示均与 HTTP 一致。该修订未再次启动模型，不能把早期 HTTP 记录视作最终二进制实跑。Chat 不经过该路径。

## 独立评审修订

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1179#pullrequestreview-6438877855)指出先行的容器配置读取也会报调用方错误。对[受审版本](repro-native.json.gz)追加同一测试，带禁网配置的历史声明丢失下标，[失败原样留档](repro.txt)。共享错误定位后，[最终单元](final-required.txt)覆盖带或不带网络策略、保留或不保留授权信息、有效或无效调用方共八种组合。没有建立网络连接。

这次只改变已拒绝输入的错误定位，最终与实机版本相差输入转换、工具历史、容器配置读取和共享声明头四项。复核[配置读取原件](http-shell-authority.cpp.gz)、[原测试](http-program-test.cpp.gz)和[修订后的来源检查](inventory-reviewed.json)。重跑最终 13 个单元、四路准备和 15 条实机输入的离线核对，没有新增模型启动。

## 离线复核

在仓库根目录运行。无需模型、网络或 SDK。

```sh
python3 -IB docs/evidence/serve-public-search-callers-20261221/verify.py
```

## 服务源码清单

本地变更检查在 77 项合同通过后报告[五个旧摘要](inventory-before.json)。逐项核对声明、解析、历史错误、解释器绑定及原生准备记录后只更新这五个摘要。[清单复查](inventory-after.json)覆盖 1,462 个来源和 41 项变异检查。清单只证明来源一致，行为结论见上方业务回执。
