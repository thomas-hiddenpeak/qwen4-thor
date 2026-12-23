# 核对注册工具名称、调用权限和项目查询续答

[#1424](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1424) 沿用项目标题与引文查回流程。
以原生 `ToolSelection`、`NormalizeResponsesTools` 和历史替换顺序为依据，
分别核对登记时可见的声明、请求覆盖和历史激活。这里使用合成 SDK 传输，不执行工具或部署服务。

* [修复前](before.json.gz)取自 [#1425 的最终提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/363c835978481f6a8d3a673461aaaf9aefc63c57)，与主线 `34e6248e` 内容一致。
  182 组共 7,280 次。3,120 次合法查回成功，160 次在本地正确拒绝空调用权限，
  另有 4,000 次接受了原件冲突，涉及同名歧义、程序专用、无效选择及后来被覆盖的声明。
* 第一轮新读端在签发断点时就拒绝了无效原件，未形成完整回放。
  [Python](client.py) 和 [Node](client.mjs) 驱动改为先用有效版本签发，再换入待查版本。
  只有四组中断样本改变了签发条件。[旧读端对照](before-resume.json.gz)仍然误收全部 160 次，查询记录逐项相同。
* 初版字段检查误拒省略 `parameters` 和 `strict` 的函数。改用临时投影，保留原件和断点指纹。
  旧的命名空间夹具缺少原生必需的说明，现保留拒绝对照并补一个合法样本。
  实时选择覆盖前的 `null`、未知类型和混入无效项的允许列表也在旧版复现误收。
  定向验证通过 Python 387 项、Node 319 项，含 256 字节边界、别名重复、原件不变及继承历史完整度。
* [最终结果](final.json.gz)覆盖四个 Python 版本的同步和异步、两个 Node 版本以及标准、beta 和独立多代理头组合。
  3,120 次合法交付，4,160 次发送前拒绝。逐条核对 20,400 次 GET 和 1,440 次仅查回 POST 的地址、分页、游标和请求头。
  对缺失前缀不推测成员关系。注册阶段允许普通未解析名称等待真实请求补齐，
  完整活动目录上的选择仍须有可直接调用的唯一目标。
* [独立审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1427#pullrequestreview-6472616885)指出两个原回放未覆盖的分支。
  两端都复现了实时选择漏过未知类型，以及缺少本地引用原件时提前拒绝合法查回。
  现对登记和实时选择复用同一套字段检查。普通模板也按解析后的历史核对，
  缺失引用、压缩原件和加密推理前缀保留未知，补齐普通消息后按完整目录拒绝未声明项，补齐开发者声明后允许查回。
  这些对照在本地读取和接触 SDK 之前检查，不分派任何工具。修订后六版 SDK 回放与上述最终结果逐字节相同。

用 `python3 -IB docs/evidence/serve-prompt-catalog-tools-20261223/verify.py` 离线复核。
持项目独占租约时可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)复放。

[八文件单轮包](../serve-prompt-catalog-tools-reader-20261223/README.md) · [十文件续答包](../serve-prompt-catalog-tools-package-20261223/README.md) · [十六文件项目查询包](../serve-prompt-catalog-tools-title-20261223/README.md)
