# 程序化 Python 综合发行

主包和回退包分别从 rev768 对应谱系重建，两份生产程序各用标准和轻量配置实际启动。每档上传 rev768 的登记原件，通过 Responses 的程序工具调用容器内 Python，读取发行号及主包摘要，再要求模型按严格 JSON Schema 回答。四次均返回发行号 768 和摘要前缀 `bbe67066350a`。实时子调用、Python 日志、最终 JSON 和按 ID 读回的 SSE 一致，其他租户读取该对象得到 404。 [源码冻结](../serve-python-runtime-freeze-20261212/README.md) · [容量结果](device.json) · [原始请求与回包](capacity.wire.tar.gz)

本轮共启动 4 次、生成 4 次、处理 28 个公开 HTTPS 请求。独占租约记录了 397 次设备采样，覆盖四个模型进程并观察到最后一个进程退出。两包各有 54 个篡改反例，覆盖容量证据、工具父子关系、目标文档、严格答案、回放、跨租户读取和入口身份。 [租约](lease.json) · [主包](primary-verification.json) · [回退包](fallback-verification.json) · [离线复核脚本](verify.py)

首次取锁遇到同一阶段的原生维护状态查询，模型启动和请求均为零。维护查询退出后使用新租约完成四档验证。 [首轮取锁记录](initial-lease.json)

两条谱系、管理器与受管业务在同一阶段交付，长稳留给用户。容量记录中的 rev768 是所查询的历史原件，设备实际登记以停止态事务回执为准。

## 受管服务与设备登记

Thor 已登记 rev770。主包及独立回退包均可通过程序工具调用 Python，读取项目文件并返回严格 JSON。四个容量样本、两次受管服务共完成 6 次生成和 42 个公开请求。两个 Node 版本分别直连受管服务，四个 Python 版本用各包原始 JSON 和 SSE 验证了默认读取及随包严格类型。设备登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态均经核对。 首轮 CI 用时 32 分 56 秒，其中受管业务并行 7 分 45 秒。修正对话合同后的 CI 用时 43 分 19 秒，停止态登记的独占租约用时 51 分 41 秒。 [登记与回退](issued.json) · [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48987785849) · [受管业务](registration/managed.json) · [四版 Python 原包回放](registration/python-sdk.json)

两份受管包各处理七个公开请求。Python 客户端读取复用同批的原始字节，每份 43 帧，新增设备请求 0 个。真实取消及执行权接手的单项回执见交付队列。24 小时实跑留给用户，真实 NVML 不可用冷启保留维护窗口。 [当前操作入口](../../DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口) · [迁移](registration/migrations.json)

程序工具所写文件的客户端读取另做了 L1。复用了取消、显式重试时的实机回包，六版客户端均通过标准容器文件接口读到同一个文件和单字节原件。 [六版文件 API 记录](registration/file-sdk.json) · [原业务](../serve-program-python-progress-20261212/README.md)

首轮阶段 CI 中，显式 Python 输入的历史查询合同失败。修正提交上重新通过完整阶段 CI，两个角色复用了原有二进制、容量及受管业务。复核者可在完整仓库运行下面的命令列出两个提交之间的所有变更。 [原失败和六项定向检查](../serve-conversation-python-projection-20261212/README.md) · [两份程序的身份与源码对照](registration/review-reuse.json)

```sh
git diff --name-status --no-renames 825959d272a44f009b9809723f1a39633e3b8e85 8779727f44047bf5068c00e85caaddda05a997c8
```
