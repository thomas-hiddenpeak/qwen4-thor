# 托管 shell 的租户工作区事务

两种原生工具已通过同一条工作区事务交换文件。测试从真实的 Thor 对象库创建租户容器，将含有技能说明和文本文件的 ZIP 作为只读挂载，再通过 Python 写入包含空字节和非法 UTF-8 的二进制文件。shell 管道读到两行，独立返回标准错误和退出码 3。重定向复制的四个原始字节由 Python 重新读取为 `00ff8041`。中文与 emoji 用默认文本编码读回。修改已有文件保留原 ID，删除的文件从工作区和生成文件清单移除。 [原生运行记录](thor.json) · [测试驱动](measure.cpp)

取消和请求期限两例均在父进程收到命令结果后发生。整次调用的暂存文件没有发布。另一项在命令执行期间通过同租户文件上传产生真实的版本冲突。shell 返回 409，重新打开对象库后能够读回胜出方的文件及原有内容。外租户引用返回 404，收到的命令帧数为零。标准输出、标准错误和后续命令共用 Unicode 字符预算。 [逐项复核](verify.py)

第一轮工作区测试发现，上游重定向没有将只读错误映射到单条语句。固定工作区版本只增加只读和空间不足两条错误映射。复合命令在只读写入失败前、后的两个输出均保留，挂载原件仍可读取。设备还发现 Python 文件系统异常缺少 POSIX errno，以及隔离进程的 C locale 导致默认文本读取使用 ASCII。修正后，同一份数据由两种工具交叉验证。最初的回收夹具在未释放同一进程的对象库控制器时尝试重开，本次按真实生命周期在原控制器释放后重新打开。 [原始失败](initial.json) · [两次独立构建](runtime.json)

准备后的 `hosted-shell` 目录放在受测 q4t 程序旁，连同再分发声明保留。子进程逐次验证固定模块摘要。缺失和修改模块的两个独立试验中，shell 返回 503，各自的 Python 工作仍得出 42。含出网要求的容器在运行命令之前返回能力不可用。此项在 CPU 完成，使用临时对象库，设备登记仍为 rev764。公开 Responses 的执行调度、命令内输出和按 ID 续读仍待接入。 [准备方式](../../../tools/serve_responses/shell_runtime/README.md) · [原生回归](cpu.txt)

在仓库的原生 Ninja 构建目录和准备好的工作区模块就绪后，可运行以下命令。输出目录必须是新目录。

```sh
python3 -IB docs/evidence/serve-shell-workspace-20261212/observe.py \
  <native-build> <prepared-workspace-runtime> build/shell-workspace-observation
python3 -IB docs/evidence/serve-shell-workspace-20261212/verify.py
```
