# Responses 音频与离线工具综合发行

冻结的原生及客户端源码为 `9b322dfa3db9c2f1b3ccee83f1476d0e44971f2c`。从已登记 rev764 的主、回退包分别核对受验程序、两个容量的资格记录、发行声明及源码包。两侧均保留原生父提交，变更 30 个已有原生输入，新增 8 个，相同构建合同下每侧共 1,139 个输入。回退包的三个独立 Evals 文件保留原摘要。源包各自依赖对应的 rev764 原生父提交。 [逐文件清单与包身份](scope.json) · [主包源码差分](primary-source.bundle) · [回退包源码差分](fallback-source.bundle)

两侧的 11 份公开声明中，`schemas/application.json` 与 `schemas/openapi.json` 有变化。上一发行的容量回执可以核验其原程序，新能力传给原回执时验证器会拒绝。两条谱系应各自采集一次主、轻量配置业务，再将新资格绑定到受验程序、能力、租约和容量。设备继续使用 rev764。 [已登记发行](../serve-chat-uploads-release-20261212/issued.json)

首次阶段 CI 在资格管理代码冻结前启动，已取消。原生编译和业务准备独立推进，待最终发行管理源码确定后，针对该提交运行正式阶段 CI，与双包实测并行。这次记录用于还原工作顺序。 [提前触发的运行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48929050685)
