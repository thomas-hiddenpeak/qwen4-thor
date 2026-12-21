# Responses 计算机动作与截图续答

[#1166](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1166) · L2 · A01、A07、A08、A12、Q01 · [接入方式](../../SDK_METHOD_COMPATIBILITY.md#核对计算机动作)

## 服务源码和使用条件

以 `44aee9b86` 为基线，配合[八文件独立客户端](../serve-computer-actions-20261221/README.md)。从本提交构建服务，启用 `--allow-media --max-seq 1` 后才能识别截图。rev794 未换包。回退到基线时，停止发起新计算机动作，保留原请求、确认记录、截图和已存响应，使用匹配的服务版本查回。不要重发先前已执行的操作。

[官方计算机使用指南](https://developers.openai.com/api/docs/guides/tools-computer-use)中的有序动作与固定 SDK 的单动作分开处理。模型只提出动作，服务自行产生待确认项。客户端在受控环境审阅动作、检查目标和权限，决定是否执行和提供画面。测试只读取自制的单色 PNG，未操作桌面、连接浏览器、代用户确认或修改设备服务。

## 可复核的结果

- [同一组请求](inputs.jsonl)在[旧库](before.txt)和[新库](after.txt)运行[计划探针](probe.cpp)。原先两种声明的生成、注册与输入计数均在 `tools[0]` 停止，历史停在 `input[0]`。修订后六个入口选择正确，动作与截图投影为同一次调用和工具结果，原本地 Shell 对照不变。
- [构建身份](native.json.gz)核对[前一版](../serve-mcp-mixed-resume-20261221/native.json.gz)和[协议来源](sources.json.gz)，重编受影响的依赖和程序入口。独立单测首次链接缺 `SetDocumentWorkerEntryForTesting`，加回同版文档工作进程。核对[单测链接](units-link.json)、[新探针](after-link.json)和[原探针](before-link.json)。[22 项](units.txt)全过，含同一调用的多项确认、预览尺寸更新、未完成动作、重复与错误 ID、跨租户文件拒绝和换图拒绝。
- [Thor 驱动](device.py)在[独占租约](lease.json)内运行，限定两次启动、12 次创建和 20 分钟。实际一次启动，约 46 秒，24 个 HTTP 请求含 9 个创建请求，另有上传、计数、查询、断点恢复与只查原键。进程正常退出，端口释放，13 份登记保护记录未变。只匿名化租约中的本机部署根路径，未保留幂等键。
- [原始响应](thor.json.gz)中，普通 SSE 的 `computer` 请求截图，内联红色卡答出 `RED`。beta JSON 的 `computer_use_preview` 请求截图，文件蓝色卡答出 `BLUE`。两种已存流均在动作开始后关闭读取，从序号 2 续读，动作及终态一致。按原键查回同一回答，核对默认与显式选取的截图来源。两次计数分别为 367、364，续答另传了指令，故不将计数与含指令的用量直接等同。
- 第三次只请求一项模拟移动，服务提出待确认项。缺少确认或给出无关 ID 都在读图前返回 400，错误落在确认字段。截图冒用条目 ID 也返回 400。之后同一核心仍答出 `42`。
- [六版 SDK 离线重放](sdk.py)读取同一结果，通过 [Python](read.py) 同步和异步与 [Node](read.mjs) 共 210 组。120 次有效读取完成，80 次空序列或越界篡改被拒绝，10 次错误续读在网络前被拒绝。[首次记录](sse-guard.json.gz)保留专用续读助手对原 JSON 请求的拒绝。[修订记录](sdk.json.gz)另验按 ID 读取与续读已存 SSE。采集适配时纠正了把普通文本当作结构化文本、把旧 SDK 的字典当作类型化动作的两处假设。未改变 SDK、客户端或原始请求。

在完整源码根目录运行 `python3 -IB docs/evidence/serve-native-computer-20261221/verify.py`，离线核对构建、原始回执、设备保护、事件和拒绝路径。[回执](change-validation.json)绑定所用输入与产物。重跑实机需要新隔离目录和完整 GPU 租约，不能直接执行仓库中的驱动。

此次没有证明真实桌面操作、所有模型都能正确提议动作或整机长稳。用户是否同意由应用负责取证，服务只能核对已收到的确认。离线预检对可见确认缺失的漏判单列 [#1168](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1168)。

## 首审修订与补验

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1169#pullrequestreview-6437358889)发现三项阻塞。[首版源码差异](first-revision.json)供离线核验上文的首版和[首轮单测](units-link.json)。在相同首版库上链接[新增回归](review-link.json)，[三项均复现](review-failed.txt)。复现后只重排了两份测试文件的代码格式。

- [选择探针](aliases.jsonl)对两种声明分别走直接选择和允许列表。[首版](aliases-before.txt)把未声明的函数名映射成客户端动作。[修订版](aliases-after.txt)在生成、注册、计数均拒绝，保留同名公开函数。内部的命名空间别名也不可直接指定。
- 独立压缩及旧轮自动压缩保留动作、确认项、同批函数及截图。真实封存后重开，已返回与待回填都能续答。缺少确认或跨类型结果均拒绝。
- 显式输入已存动作 ID 时先核对租户原件，防止提交前替换动作或删除检查。原样历史和引用仍需确认。只验证同一已存条目的身份，新提交的独立历史没有服务侧授权证明。

[修订构建](revised-native.json.gz)只改动三个运行时实现文件。保留两次源码清单、失败和成功的独立链接记录。[32 项原生检查](revised-units.txt)含原 22 项及压缩重开、选择和命名空间回归。独占[第二次租约](revised-lease.json)运行[补验驱动](review-device.py)，[12 个请求](revised-thor.json.gz)含 3 次创建，约 36 秒。

直接选择与 beta 允许列表误用内部名称均返回 400，公开同名函数计数成功。清空动作确认项、修改动作和关闭保存后提交修改都返回 409。原样提交缺确认返回 400。随后同一进程从新历史中的红卡答出 RED 并按 ID 查回。计数 358 和生成用量 360 使用不同推理设置，前者默认 medium，后者 none，未据此验收等值。两次合计启动 2 次、36 个请求含 12 次创建。每次进程退出、端口释放，保护记录一致。未重复未改变的 SDK 客户端重放。运行上文核验命令也会调用[补验核对](revised.py)。
