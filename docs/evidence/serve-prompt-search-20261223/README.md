# 原版里的工具搜索如何影响后续调用

[#1374](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1374) · [使用方法](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史) · [八文件包](../serve-registered-search-reader-20261223/README.md) · [十文件包](../serve-prompt-search-package-20261223/README.md)

父轮或续答的注册版输入可以包含已经发生的搜索。[模板注册](../../../src/server/prompt_template.cpp)会核对工具目录，
[配对约定](../../../src/server/responses_tool_catalog_history.cpp)要求同一份模板中已经完成的搜索能找到结果。
客户端调用按独立的 `call_id` 匹配，服务端调用按先后顺序消耗未决项。
进行中结果不结算，未完成结果会结算但不启用工具。只有已配对的完成结果改变后续可调用目录。
回填原结果仍使用父轮合同。投影依照[存储](../../../src/server/responses_state.cpp)与
[原生用例](../../../tests/server_responses_tool_search_test.cpp)，不从输出回包新增工具许可。

## L1 对照

* [首批](before.json.gz)用 `bf806692c7554830923a26106180761dd21664bf`，
  [补充](supplement-before.json.gz)用同树主线 `d9ffe72c29143bca319f65f5dc92368e3114f878`。
  两批合计 60 个输入、普通或 beta 和多代理头四种组合、十个入口，共 2,400 项，均在请求前被拒。
  其中 960 项本应通过。最初将同时传空执行方式与空状态的 `nulls` 列为许可。
  对照[输入合同](../../../src/server/contracts/openai_item_types_v1.json)的节点 182、188、140、184，
  `status` 可为空，`execution` 只允许省略或两种字符串。保留原摘要与原观察，修正预期，另测单独空状态。
* [更新后](expanded.json.gz)共 92 × 4 × 10 = 3,680 项，交付 1,640 项，拒绝 2,040 项。
  10,880 次 GET、760 次携原键只查 POST。前述 960 项均可交付。涵盖客户端反序返回、
  服务端并行项、显式空字段、未完成结果、同名覆盖、错误类型、参数和历史页、默认搜索配置及重复配置。
  [回放样本](search.py)在[前组](../serve-prompt-declarations-20261223/README.md)的历史值上构造注册版、搜索和后续调用，
  沿用前组的六版 SDK 内存传输和请求断言。复核前组 4,800 项结果未变。
* 十文件包独立重放 3,680 项及 TypeScript 严格检查，八文件包单独复核 12 项项目查询记录和反例。
  更改搜索参数的断点在 GET 前被拒绝。未执行工具、访问真实外部账号、启动模型或改变设备。
  搜索条目为模拟输入，不能据此推断外部目录或业务权限。跨模板的未配对来源、其他模板条目、
  托管工具审批仍需独立核实。回退时保留原版与查询记录，在途任务继续保存签发包。

用 `python3 -IB docs/evidence/serve-prompt-search-20261223/verify.py` 复核三批记录。
在项目独占租约内追加前组使用的 SDK 路径表可复跑当前版本。旧对照取以上主线客户端，
分别传给前组 `collect_dispatch` 本组校验器里的两份初始样本。

## 单轮读取时的搜索配置

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1375#pullrequestreview-6465719085)指出，本地登记和回显同时损坏会绕过单轮配置检查。
在 `859dcdc4d795b122ac237fe904f1d80f1f7ef52e` 上给已有单轮正例加入五组错误配置。
Python 误收重复搜索、显式空执行方式、多余字段、非文本描述和数组参数。Node 在首项重复搜索未拒绝即停。
修复后两端在原始登记上核对这五组，全部按预期拒绝。保留十文件包检查及正常的默认执行方式。
