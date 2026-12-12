# Responses 音频与离线工具综合发行

冻结的原生及客户端源码为 `9b322dfa3db9c2f1b3ccee83f1476d0e44971f2c`。从已登记 rev764 的主、回退包分别核对受验程序、两个容量的资格记录、发行声明及源码包。两侧均保留原生父提交，变更 30 个已有原生输入，新增 8 个，相同构建合同下每侧共 1,139 个输入。回退包的三个独立 Evals 文件保留原摘要。源包各自依赖对应的 rev764 原生父提交。 [逐文件清单与包身份](scope.json) · [主包源码差分](primary-source.bundle) · [回退包源码差分](fallback-source.bundle)

两侧的 11 份公开声明中，`schemas/application.json` 与 `schemas/openapi.json` 有变化。上一发行的容量回执可以核验其原程序，新能力传给原回执时验证器会拒绝。两条谱系应各自采集一次主、轻量配置业务，再将新资格绑定到受验程序、能力、租约和容量。设备继续使用 rev764。 [已登记发行](../serve-chat-uploads-release-20261212/issued.json)

首次阶段 CI 在资格管理代码冻结前启动，已取消。原生编译和业务准备独立推进，待最终发行管理源码确定后，针对该提交运行正式阶段 CI，与双包实测并行。这次记录用于还原工作顺序。 [提前触发的运行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48929050685)

## 容量资格和签封

主包与回退包各运行主容量和轻量容量，合计 4 次模型启动、4 次生成、28 次公开请求。每次模型经离线 shell 读取租户文件中的随机句子，主容量通过程序子调用执行，轻量容量直接执行。四次均返回相同正文和 24 kHz 单声道 PCM，大小为 42,240 到 72,960 字节。原租户读回终态并回放原事件，其他租户获得 404。255 份 GPU 采样记录覆盖测试，结束时监控子进程回收、端口释放，20 份受保护设备状态核对一致。 [四次业务](device.json) · [原始回包](capacity.wire.tar.gz) · [GPU 租约](lease.json)

首次尝试在主包主容量的回放字节比较处停止。原流多了 4 帧保活注释，36 个业务事件的顺序和字节完全一致。验证器只跳过完整的已知保活注释，五项反例覆盖缺帧、调序、字段变化、陌生注释和截断。首次与正式资格共启动 5 次模型。 [原失败记录](attempts.json) · [可执行复核](verify.py)

两侧管理器分别核验两份容量记录，各拒绝 46 项更改。两包分别签封了 7 份解释器资产、来源记录和 13 份客户端文件。每侧 11 份独立 schema 均与阶段源码一致。随包管理器接纳从 rev764 到各自候选的显式迁移，拒绝自动扩权及逆向迁移。 [主包资格](primary-verification.json) · [回退包资格](fallback-verification.json) · [两份包身份](packages.json) · [schema 检查](schema-checks.json) · [迁移许可](migrations.json)

## 受管服务和并行交接

从两个已签封包各自的 `q4t service run` 启动实际服务，经原生网关从私有文件读取句子并以语音返回。主包的 Node SDK 6.34.0、回退包的 7.47.0 均按原 ID 读回完整响应。合计 2 次启动、2 次生成、14 个 HTTP 请求，418 份 GPU 采样，各自经正常停止命令回收。受管测试使用隔离的环回网络，四组合容量测试另外覆盖原生 TLS。 [受管业务](managed.json) · [原始回包](managed.wire.tar.gz) · [租约](managed-lease.json) · [复核程序](verify_managed.py)

主线已经包含两个资格管理器。最终候选的阶段 CI 与受管检查并行。长稳预检及冷启动操作入口已完成零模型启动检查，长稳实跑由用户安排。停止态登记需要给三类已满的历史登记各腾出一个槽位，计划同时核对摘要、引用和受保护状态。 [源码合入](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/465) · [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48932157180)

阶段 CI 首轮在 SDK 类型图差分处失败，4,220 项主机用例有 4,219 项通过。固定 SDK 重新生成全部向量，新增两种 shell 环境的 14 个例子。修正只涉及开发工具及夹具，两份受测程序、服务包和操作入口沿用已核验的文件身份。 [原运行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48932157180) · [定向实测](../serve-responses-item-oracle-20261212/result.json)
