# 在 Responses 注册模板中保留多代理历史

[#1403](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1403) · [使用手册](../../SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史) · [L2 回执](change-validation.json)

登记和引用模板的请求各自选择 `OpenAI-Beta: responses_multi_agent=v1`。服务按本次请求检查历史，模板不能保存开启代理执行的设置。
普通 Responses 与 Realtime 继续使用各自的输入类型。读取已登记版本由原租户授权，无需重发选择头。

## 如何验证

1. 从[上次复审产物](../serve-compaction-agents-20261221/review-native.json.gz)按清单还原静态库与主程序目标文件。
   原引擎对选择头下的[两项测试](first-test.txt)均拒绝。候选按[输入清单](sources.json.gz)重编受影响部分，
   [原生 13 项](units.txt)和[合同与客户端](checks.json)通过。版本 1 和 2 经对象库重开后保留原定义。
2. 第一次[驱动](device.py)的[原始记录](first.json.gz)与[错误](first-driver.txt)保留。
   生成已返回 `794`，驱动在读取 `error: null` 时中断。计数调用误传了 `prompt`，服务按
   [计数参数合同](../../../src/server/responses_tokens.cpp)拒绝。此时的重复调用反例也只测到了字段拒绝。
3. 第二次[从原对象库副本启动](restart.py)。[11 个请求](restart.json.gz)核对两个版本、重复调用、删除和冻结的响应。
   按两个版本的定义展开输入并传递相同的推理设置。两个计数和两次真实生成的用量均为 187，
   版本 1 和版本 2 均答对受保护的设备登记修订号 `794`。重复调用在 `input[4].call_id` 被拒绝。
4. 第三次[从删除模板后的副本启动](sdk-stage.py)。[六版 SDK](clients.json.gz)分别验证漏传选择头时不发请求，
   携带正确选择头时各发一次 GET 取回原回答，另核对已删除的定义和五条输入。
   [独占租约](clients-lease.json)记录监控退出。三个阶段分别在同一台 Thor 串行独占，均只启动候选一次，退出后检查端口和原服务受保护状态。
   设备仍为 rev794，未替换服务包。监控轮询不能排除短于采样间隔的外部干扰。

## 独立客户端

[52 组样例](cases.py)把此次真实调用、子消息和结果放入既有项目资料查询，使用[原六版客户端](../serve-registered-program-20261223/README.md)模拟传输。
[2,080 次](final.json.gz)中 120 次交付正确标题和引用，1,600 次在请求前拒绝，360 次拒绝冲突的输入页。
完整的历史对可直接登记。调用和结果分散在模板和本次请求的 SDK 误拒由 [#1405](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1405) 跟踪。
回退先改选不含多代理字面量的版本，保留新版本的原始定义、选择头和签发断点。

```sh
python3 -IB docs/evidence/serve-prompt-agent-20261223/verify.py
```

可在独占租约内追加[SDK 路径表](../serve-prompt-references-20261223/README.md)重放客户端。
设备驱动、编译脚本和测试入口按原始工作目录留档，不能在登记目录直接执行。
