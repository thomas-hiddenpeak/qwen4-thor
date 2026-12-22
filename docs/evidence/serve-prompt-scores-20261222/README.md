# 按注册提示版本读取回答概率及工具调用

[#1285](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1285) · A01、A07、A12、Q01 · L1。
基线 `42394343551ab007e8d7d4509532a0da82c3ddd7`，本次[八文件客户端](readback.json) `9671cb445c4f`，回退[原包](../serve-effective-settings-20261222/README.md) `eff6b356b6c1`。

## 适用范围

读取原生 Responses（含 beta）时，将[当时使用的注册版本](../../SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率)作为本地参数传入。
[模板允许的选项](../../../src/server/prompt_template.cpp)中，`top_logprobs` 和 `include` 可被[原请求逐项替换](../../../src/server/prompt_registry.cpp)。
[创建计划](../../../src/server/responses_plan.cpp)按两项的有效值决定是否生成概率。
[存储投影](../../../src/server/responses_api.cpp)还会按 GET 的选择项决定是否展示。检查候选数量、行、字节和原始数值的要求不变。

应用独立保管 `prompt.version`，同一版本必须对应同一份定义。只用该对象核对提示身份和概率设置。
不授予工具权限，不从回包推断原来选择了哪些概率。提示中可能有未展开的历史。工具结果仍须有可核对的有效声明。
发生冲突保留已确认位置，暂停交付。保留原签发包、提示版本与原始请求。旧版缺少提示概率参数时，须另行核对设置和投影。
已有游标继续按签发时的读取方式工作，不能在中途增加、拿掉或替换已绑定的有效设置。
本次未修改服务端、SDK 发行文件、设备或持久格式。

## 可复核的对照

[用例](cases.py)采用三份已记录的本机业务结果。

- [项目查询](../serve-program-choice-20261216/http.json.gz) 的 18 帧和同 ID 的 `{"revision": 792}`，验证显式清空与隐藏投影。原件未记录概率行。
- [概率回包](../serve-responses-business-20261109/business-01/probabilities.wire)与[完整 10 帧](../serve-responses-business-20261109/business-01/probabilities-replay.wire)的 `42`。
  保持实际令牌、数值和字节，按对照移除候选、投影或整行。旧资源补上当前默认工具选择 `auto`。
- [后台项目工具](../serve-prompts-business-20261110/background-replay.wire) 的 31 帧，核对 `read_project_record` 和原始调用 ID。

提示概率、引用、原始请求调整、显式覆盖、冲突及中断均在上述记录上构造。无需运行中的模型、真实注册表或网络。
[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步和异步，[Node](read.mjs) 6.34.0 与 7.47.0 各跑一次。
每种方式 256 组，含 104 组 beta。所有 GET 参数和同键 POST 的完整创建体均由进程内适配器核对，禁止自动重试。

| 判断 | [旧包](old.json.gz) | [新包](new.json.gz) |
|---|---:|---:|
| 合规交付 | 600 | 1,210 |
| 误拒 | 610 | 0 |
| 冲突仍交付 | 270 | 0 |
| 正确拒绝 | 1,080 | 1,350 |

新包补回 80 组项目回答、380 组概率和 150 组工具调用，另拦截版本错配 60 组、缺失概率 150 组、工具计数冲突 60 组。
每包均有 640 次仅查回标记的 POST。旧包的部分前缀校验失败未发出 GET，故两包分别为 1,080 次与 1,440 次 GET。
新包的 360 次签发续读均从位置 1 请求后缀。180 次确认到终态（9、17、30 各 100、40、40 次），
140 次冲突保留位置 1，40 次仅确认到后台开始的第 2 号事件。

首次实现尝试修改 Node 的只读提示摘要，改为构造新的不可变摘要。回填初验缺少有效声明，保留拒绝反例，改用明确的后置声明作正例。
初版对照把没有概率行的发行号答案当作有可见概率，两端均拒绝。修正样本后使用原有概率业务验证可见行，未放宽内容要求。
最终 Python 459 项、Node 440 项通过，声明通过 TypeScript 严格检查。

## 复核

在对应提交运行下列命令。[采集器](collect.py) 使用[前一包的采集方式](../serve-effective-settings-20261222/README.md#复核)，以当前目录和本次新旧包为准。

```bash
python3 -IB docs/evidence/serve-prompt-scores-20261222/verify.py
python3 -B -m unittest tools.serve_responses.test_stream_client
node --test tools/serve_responses/test_stream_client.mjs
```
