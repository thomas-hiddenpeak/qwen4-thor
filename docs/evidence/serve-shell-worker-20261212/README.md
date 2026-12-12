# 托管 shell 解释器的构建和原生工作进程短验

两次在不同临时目录构建，得到逐字节相同的解释器、清单和许可文件。固定的 just-bash 源码中保留 23 个离线命令，最终模块为 1,900,164 字节，运行时 SHA-256 为 `af5f29dc5b8dac8e835e901a010d345b1731502f0018125616a373984c9d7485`。篡改任一已校验库会阻止发布，实测修改了 sprintf-js 的单个字节。已存在的输出目录也被保留。 [构建入口](../../../tools/serve_responses/shell_runtime/README.md) · [两个实际产物和拒绝记录](preparation.json)

Thor 用 q4t 的程序工作进程槽、父进程监管、原生 seccomp 和已有 QuickJS 执行同一份固定模块。正常命令从虚拟文件中读两行，管道得到 2，保留 stderr 和退出码 3，随后重定向写入的内容可在工作区读回。另两次分别在第一条命令结果送达父进程后触发期限和取消，父进程收到对应分类并回收子进程。之后同一槽再次成功完成两条命令，4/4 个进程均已回收。 [原生记录](thor.json) · [父子进程夹具](worker.cpp)

本项证明了候选模块在正式隔离设施中的行为。公开 Responses 的两种 shell 输出事件继续等待租户容器的事务提交、命令内部分输出和真实 HTTP 取消／续读验收。设备仍使用 rev764，本阶段只运行 CPU 工作进程。固定脚本使用小型文本样本。 [输入计数及外租户读回边界](../serve-hosted-shell-count-20261212/README.md)

准备解释器并完成原生 Ninja 构建后，可用以下命令在新的构建目录复核。

```sh
python3 -IB docs/evidence/serve-shell-worker-20261212/observe.py \
  <native-build> build/hosted-shell-runtime build/shell-worker-observation
python3 -IB docs/evidence/serve-shell-worker-20261212/verify.py
```
