# 按注册提示版本读取回答概率及工具调用

[#1285](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1285) · A01、A07、A12、Q01 · L1。
基线 `42394343551ab007e8d7d4509532a0da82c3ddd7`，本次[八文件客户端](readback.json) `6ff85750d140`，回退[原包](../serve-effective-settings-20261222/README.md) `eff6b356b6c1`。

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
每种方式 311 组，含 126 组 beta。所有 GET 参数和同键 POST 的完整创建体均由进程内适配器核对，禁止自动重试。

| 判断 | [旧包](old.json.gz) | [新包](new.json.gz) |
|---|---:|---:|
| 合规结果或已确认轮询 ID | 780 | 1,460 |
| 误拒 | 680 | 0 |
| 冲突仍交付或返回轮询 ID | 420 | 0 |
| 正确拒绝 | 1,230 | 1,650 |

新包补回 80 组项目回答、450 组概率和 150 组工具调用，另拦截 260 组错误回答、工具或概率结果及 160 组未确认的轮询 ID。
其中排队和执行中合计 240 组，已知 ID 的 GET 及未知 ID 的同键查回各半。合法 80 组保留轮询 ID，其他 160 组拒绝版本或候选数冲突。
每包均有 800 次仅查回标记的 POST 和 40 次模拟取消。旧包的部分前缀校验失败未发出 GET，故两包分别为 1,320 次与 1,680 次 GET。
新包的 360 次签发续读均从位置 1 请求后缀。180 次确认到终态（9、17、30 各 100、40、40 次），
140 次冲突保留位置 1，40 次仅确认到后台开始的第 2 号事件。

首次实现尝试修改 Node 的只读提示摘要，改为构造新的不可变摘要。回填初验缺少有效声明，保留拒绝反例，改用明确的后置声明作正例。
初版对照把没有概率行的发行号答案当作有可见概率，两端均拒绝。修正样本后使用原有概率业务验证可见行，未放宽内容要求。
[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1286#pullrequestreview-6451579063)发现首轮 2,560 组中有 120 组同键预期与实际投影不符。保留[首轮资料](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/efa24ee1efee71b4d35b0bb277e40115e8649e3e/docs/evidence/serve-prompt-scores-20261222)。
[命中原键](../../../src/server/chat_http.cpp)后按未展开的创建体选择，故 80 组含行结果本应拒绝，40 组空行本应接受。
[后台首流](../../../src/server/responses_api.cpp)按展开后的选择项订阅，[取消](../../../src/server/responses_jobs.cpp)返回完整资源。
混合选择项须同时检查[加密推理与概率投影](../../../src/server/conversation_state.cpp)。非成功终态允许省略诊断行，已有行仍检查候选数。
修订预期后新增 550 组，结果以上表为准。Python 459 项、Node 440 项及 TypeScript 严格声明检查通过。

复审候选 `4239a4655` 改动恢复函数的参数，Node 项目回执经 Python 调用时 24 项失败。
恢复[项目查询调用](../../../tools/examples/response_project_receipt.py)使用的参数，专用助手另用包装传入本地证据。
重新打包后六版 SDK 的 3,110 项记录与上轮逐字节一致。取消交付中已完成文件搜索结果的投影另见 [#1287](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1287)。

## 复核

在对应提交运行下列命令。[采集器](collect.py) 使用[前一包的采集方式](../serve-effective-settings-20261222/README.md#复核)，以当前目录和本次新旧包为准。

```bash
python3 -IB docs/evidence/serve-prompt-scores-20261222/verify.py
python3 -B -m unittest tools.serve_responses.test_stream_client
node --test tools/serve_responses/test_stream_client.mjs
```
