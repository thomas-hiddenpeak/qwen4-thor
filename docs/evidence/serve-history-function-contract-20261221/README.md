# 读回 Responses 存入会话的函数结果

[#1152](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1152) · A01、A07、A08、A12 · L1 · 2026-12-21

[按读取目标选择合同](../../SDK_METHOD_COMPATIBILITY.md#历史分页中的媒体) · [生成的应用合同](../../serve-application-v1.schema.json) · [单文件 OpenAPI](../../serve-openapi-bundle-v1.json) · [变更回执](change-validation.json)

## 接入时的区别

Responses 可以把函数结果原样保存在绑定会话。输入页和会话 GET 都保留提交的结果，同时要求服务签发的 ID 和状态。
直接创建会话或向已有会话追加时，服务还会执行 [ValidateItems](../../../src/server/conversation_state.cpp)。
仅凭一个有效的历史 ID 不能判断它能否被追加。自定义工具的状态另按视图处理，输入页可以带状态，会话页省略状态。
消息隐藏图片地址的行为不适用于工具结果。

[客户端组装](../serve-function-media-continuation-20261221/README.md)仍使用 `2a390cd367f5`。
本文交付应用 Schema、单文件 OpenAPI 和对应源代码。两种交付的版本分别核对。
回退到 `182aa57a5` 时使用该提交的配套文档和校验器。对旧合同拒绝的合法记录，
保留原页、游标和工具结果，用原件与[分页助手](../serve-history-media-pages-20261221/README.md)核对。不要修改原记录或补发写入。

## 观察和反例

- [已有 80 条原生记录](../serve-function-media-continuation-20261221/native.json)覆盖两种调用、20 种字段和两种去向。
  [另做 40 次原生创建](creation.json)使用相同的调用和结果组合。两种直接写入的成功与拒绝逐条一致。
- [32 次原生操作](references.json)借助[同一 CPU 探针](../serve-history-media-pages-20261221/probe.cpp)，
  把带空文件地址和空缓存标记的结果、另一份省略这两项的结果分别写入空会话。
  同租户解析和取回成功，另一租户收到 404。含空值的一组显式引用和仅 ID 引用追加时均返回 400，定位到 `items[1]`。
  直接传原文则定位到 `items[1].output[0].file_url`。三次失败分别再读目标会话，均为空。另一组全部可追加。
- [逐项结果](comparison.json)按 `cases` 的顺序记录布尔值。每种校验含 235 个组合，包含上述读取、直接写入和按原生结果构造的字段反例。
  同一条内容会出现在不同合同，数量不等同于请求数。标准 Schema 及单文件中的定义各接受 115 组，
  项目校验器接受 106 组。9 组差异来自 Base64 未使用的尾位，只有项目扩展检查该约束。各自按其适用规则比较。

| 入口 | 原版误拒 | 原版误收 | 本版误拒 | 本版误收 |
|---|---:|---:|---:|---:|
| 应用 JSON Schema | 38 | 19 | 0 | 0 |
| 项目 Validator | 38 | 19 | 0 | 0 |
| 单文件 OpenAPI 内嵌定义 | 38 | 19 | 0 | 0 |

初版单测的自定义工具正例从输入页带入了 `status`，按原生会话实录拆分正反例。
[多代理测试](../../../tools/serve_responses/test_agent_history_contract.py)在原主线上也把其他接口使用的同名头列入了 Responses。
现核对两份 API 文档的 7 个方法、独立的查询开关与各自选择值。间接导入校验器的测试使用固定合同环境。

## 复核

在仓库根运行以下命令。第一条只需标准库。重算合同需要[固定的校验环境](../../../tools/serve_protocol/requirements-schema.txt)。

```sh
python3 -IB docs/evidence/serve-history-function-contract-20261221/verify.py
python3 -IB docs/evidence/serve-history-function-contract-20261221/verify.py --contract
python3 -IB tools/serve_responses/build_contract.py --types docs/evidence/serve-input-tokens-cpu-20261110/application-types.json --check
python3 -IB tools/serve_protocol/build_contract.py --check
python3 -IB tools/serve_responses/receipt_shapes.py --check
```

重算旧版时在第二条后加 `--baseline 目录`，其中放入基线提交的两份 JSON 文件。对比使用同一版校验逻辑，分别加载两版合同。
[创建](creation.py)和[引用](references.py)采集器均依次接收探针文件、临时目录和新输出路径。
在独立开发目录运行，先核对[已链接探针](../serve-history-media-pages-20261221/native-link.json)的文件摘要。
上述证据未触发模型、实际 HTTP、外部地址访问或线上写入，未覆盖任意历史记录和全部模型行为。设备 rev794 未变。
