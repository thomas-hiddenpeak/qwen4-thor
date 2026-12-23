# 同名自定义工具的执行与续读

[#1446](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1446) · [调用条件](../../SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名) · [L2 回执](change-validation.json)

显式选择应用的 `multi_agent_list_agents` 自定义工具时，客户端应收到 `custom_tool_call`。
本次在 Thor 上让应用只读 `docs/MODEL.md` 前三行。重启同一候选，取回原调用并回填一次，回答为 `qwen4_exp`。

## 核对结果

在本次提交的仓库根目录运行 `python3 -IB docs/evidence/serve-agent-custom-route-20261223/verify.py`。
[核对程序](verify.py)不启动模型，不发送 HTTP。它依赖此提交的源码和项目文档。

* 原生路由以前只按名称识别托管函数。[旧引擎](../serve-prompt-agent-20261223/native.json.gz)上[两项失败](first-test.txt)分别为合法自定义调用被拦截、反向类型冲突进入托管队列。新路由同时核对生效声明、直接调用资格和调用类型。[八项通过](units.txt)，覆盖普通和多代理、两种选择、真实托管分派、历史、命名空间与语法。
* 第一次[驱动预检](preflight-driver.txt)没有传入租约描述符，在模型启动前退出。此后两次都从 `tools/evalscope/gpu_exclusive.py` 传入 `--compute-backend nvml --nvml-session --inherit-lease`。每个阶段全程持锁。监控轮询不能排除采样间隔内的干扰。
* 第一次[实机](first.json.gz)发送 7 条请求。重名函数和缺选择头分别返回 400。普通、允许列表及具名流式调用均只产生应用工具。按 ID 读取与按事件 3 查回后缀均正确。随后[驱动的断言失败](http-driver.txt)，保留[失败租约](http-lease.json)。驱动误把客户端已看到的第 3 号事件当成可持久化断点。未提交结果。
* [补验](restart.py)从原对象库的逐文件校验副本启动，按原 ID 查回。把保留的 SSE 截到首个参数增量，公开游标停在事件 1。按这个位置重新请求，事件 2 至 15 与原流一致。客户端核对终态后，按原 `call_id` 提交一次只读查询结果。输入页中调用和结果各一个。[5 条请求](restart.json.gz)及[租约](restart-lease.json)通过。这里用已记录的前缀模拟读取中断，实际执行了服务重启和网络续读。
* 两次启动合计约 87 秒，12 条业务请求。[首次退出](live-shutdown.txt)和[补验退出](restart-shutdown.txt)均没有在途请求或未结算的 CUDA 计费字节。端口释放，登记 rev794 保持停止，受保护文件一致。这些观测不能证明物理内存硬上限。

## 构建与使用边界

[编译脚本](prepare.py)和[基线](link.py)、[候选](link-overlay.py)链接脚本是当次独立构建记录。
构建目录在 `.q4t-work/` 下，含候选的 `src`、`tests` 副本和指向同一源码树的头文件与构建依赖。
`base` 指向上次构建的清单、目标文件和静态库。旧版测试用 `route_test.cpp` 是本次原生测试文件的相同副本。
[本次清单](native.json.gz)列出继承的库和重编的 9 个目标。[协议来源](sources.json.gz)仅路由实现改变。
[目录检查](review-inventory.json)独立于业务判断。

rev794 尚未包含这项修复。在旧包上新建调用时请给全局应用工具另取名称。已发出的请求保留原件、响应 ID 和调用 ID。
下次综合发行在主备包上分别复核同名选择、冲突拒绝、恢复及回填。回退保留当前登记双包及原调用记录。
