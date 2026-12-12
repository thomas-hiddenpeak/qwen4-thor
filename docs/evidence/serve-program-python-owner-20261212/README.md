# Python 工作区执行进程异常退出后的接手

在 Thor 的私有对象目录复用上一次 HTTPS 验收的真实 Python 调用。探针链接同一份原生服务库；原进程取得执行权并派生真实解释器后，由驱动终止原进程。Linux 向所属解释器发送了父进程死亡信号，两个 PID 的原始退出状态都是 `-9`。 [原 HTTP 调用](../serve-program-python-progress-20261212/README.md) · [执行身份](source.json)

| 恢复时点 | 可复核结果 |
|---|---|
| 原进程退出，原执行权还剩 58.990 秒 | 同一调用的重试返回 409 和 `program_python_in_progress`；工作区文件为零。独立的解释器调用得到 `42`，其他租户查询原调用返回 404 |
| 原先约定的 60 秒期限到达，显式重试 | 同一子调用、同一容器取得新的写入版本。文件内容为单字节 `X`，重放沿用已提交的日志，文件只写一次 |

本项从原进程启动到重试完成用时 60.033 秒，模型启动和 GPU 租约均为零。首轮观察器因本机内核未提供每线程 `children` 文件而错过工作进程，原调用正常完成。修正用父 PID、可执行文件和命令行确认所属进程，并核对终止及回收。 [实测](result.json) · [原始观察范围](source.json)

这是 R09 的工作区写入接手验收。LLM 守护进程重启、设备级 NVML 冷启动、物理显存压力和 24 小时长稳各自保留原验收状态。下一次成组发行的只读预检已比对两份 rev768 包，各 11 个公开 schema 均相同；目标主线的原生身份与两份包都不同，容量资格需绑定下一次冻结的实际程序。 [预检](next-package-preflight.json)

日常代码检查只校验已经取得的记录。手工复现时，使用同一源码已经完成构建的目录和新的私有输出目录。

```sh
python3 -IB docs/evidence/serve-program-python-owner-20261212/verify.py
python3 -IB docs/evidence/serve-program-python-owner-20261212/run.py \
  --native-build build --output .q4t-work/program-owner-check
```
