# 用独立原件核对注册提示中的条目引用

[任务 #1378](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1378) · [应用用法](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的条目引用) · [八文件读取包](../serve-registered-reference-reader-20261223/README.md) · [十文件续答包](../serve-prompt-references-package-20261223/README.md)

## 依据与边界

[提示渲染](../../../src/server/prompt_template.cpp)先展开模板，[状态读取](../../../src/server/responses_state.cpp)再按访问范围加载条目。
保留存储副本的原 ID、输入页投影和文本，不对已存的双花括号再作变量替换。
[合同绑定](../../../src/server/tool_result_contracts.cpp)使用调用当时的记录。引用调用与引用结果要求应用保留已经核实的原始配对。
如果调用本身是模板字面量，结果来自引用，仍按该调用发生时的可见声明检查结果。
[服务端已有用例](../../../tests/server_prompt_registry_test.cpp)覆盖按访问范围取引用和清除私密配置。
本轮 L1 不重新认证账号、隐藏授权或服务器保存的私有合同。缺少可信前序时暂停。

## 观察与修正

* 在主线 `c14258be2d96fae2e96dbedea9016acf1660274f` 上，单轮实测将项目资料查询记录配上空工具目录及一个没有原件的引用。
  显式 `item_reference`、省略类型和空类型都放行了调用。现在两端单测均检查三种写法、显式目录、回显冲突与缺失原件。
* [两轮初测](before.json.gz)的 25 组按 ID 读取在请求前全部被拒。[首轮修复](trial.json.gz)核对 104 组。
  两组模拟选项与标注冲突。续答显式 `auto` 覆盖了模板 `none`，另一组用函数替换了新调用需要的自定义工具。
  各 40 项保留在早期记录内。修订时分开测试省略和显式覆盖，另给历史函数独立名称，保留新工具。
* [修订基线](before-final.json.gz)在同一旧版运行，29 组共 1,160 项仍全被拒绝。
  旧入口使用[上一驱动](../serve-prompt-declarations-20261223/client.py)，不认识新的续答模板原件参数。
  [首轮组合](combined.json.gz)通过后，发现引用结果违反本轮函数合同时，原有读取先发出了请求。
  [最终记录](final.json.gz)将这 80 个检查提前到 SDK 调用前。其余行为一致。
* [样本](references.py)沿用[两轮历史](../serve-prompt-results-20261223/README.md)中的真实视频回填值及模拟后续调用。
  260 组乘以四种 beta 和多代理头组合，再乘以四版 Python 同步及异步和两版 Node 共十个入口。
  10,400 项中交付 3,480 项，预期拒绝 6,920 项。28,680 次模拟 GET 和 1,840 次原键只查 POST。
  [Python](client.py) 与 [Node](client.mjs) 核对原请求、静态凭据、只查标记和断点，校验器另查每页路径、顺序与请求数。
  使用内存传输，未生成、调用外部工具或改动设备。仅证明所列本地合同和客户端组合。
* 运行 `python3 -IB docs/evidence/serve-prompt-references-20261223/verify.py` 核对五批结果。
  复跑最终组时，在项目独占租约内追加前组 SDK 路径表。独立包另检查 [TypeScript](contract.mts)。
  回退时含模板引用的任务保留本版和原件。已有检查点仍需签发包，冲突时按已知 ID 重新核实。
