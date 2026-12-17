# Responses 函数默认参数与调用前核对

独立包 SHA-256 为 `99f39a44f7f383c39a83afc6395e08afc14299e9abcd384a466a1a6e6f2d295b`。按[选择和核验客户端](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从同一已审提交生成和核对。包中八个文件仅更新了 Python 和 Node 的 Responses 读取器。[上一版](../serve-chat-file-sources-20261217/README.md)保留。设备仍登记 rev792。

## 使用

请在客户端保留原请求。Python 调用 `response_client_calls(resource, request=original)`，Node 调用 `responseClientCalls(resource, {request: original})`。流式入口也需传入该请求。遇到 `ResponseStreamProtocolError` 时保留记录，停止分派工具。不要依据答案里的工具声明放宽检查。

- 省略 `parameters` 时，函数默认只接受空对象。省略 `strict` 或设为 null 时，读取器对可识别的参数声明应用原生默认规则，嵌套对象的属性均为必填，未声明字段不得出现。引用、数组和分支中的对象同样检查。
- 对明确使用 `strict: false` 的直接调用，参数仍需为合法 JSON 对象，字段约束由业务处理。程序子调用有单独的约束。自定义工具保留原始文本。
- 声明中有开放对象、未知关键字等情况时，读取器保留原声明中的检查，不额外推断必填项。参数归一化使用私有副本，不改变请求或之前轮次。原生服务最终判定完整声明是否合法、是否启用严格模式。客户端未重新实现服务器的全部图检查、任意正则、不可见历史或业务授权。

## 定向验证

[原生对照](probe.cpp)加载[最近一次 Thor 验收的服务库](../serve-invocation-type-20261217/native.json)，只调用工具声明和参数图检查。160 个常规案例覆盖直接声明、命名空间、开发者追加与搜索结果，另有 17 个递归和非严格回退边界。递归对象原样例省略末端字段，原生实测拒绝。保留此反例，并以明确可空的末端验证有效递归。

[Python 四版](sdk.py)各覆盖同步和异步，[Node 两版](sdk.mjs)各覆盖异步。每个样例用 SDK 模拟普通和 SSE 两次 GET，无自动重发或实际工具执行。每版包 3,540 次，原始记录见[离线判定](results.json.gz)。

| 版本 | 正确接受 | 正确拒绝 | 误收 | 误拒 |
|---|---:|---:|---:|---:|
| 上一版 | 1,920 | 340 | 1,280 | 0 |
| 初版候选 | 1,740 | 1,620 | 0 | 180 |
| 本次交付 | 1,920 | 1,620 | 0 | 0 |

原始两项递归单测失败均保留。调整可识别范围并补充反例后，203 项 Python、195 项 Node 通过。未加载模型或修改已安装程序。在仓库根目录执行 `python3 -IB docs/evidence/serve-reader-implicit-arguments-20261217/verify.py` 可复核。
