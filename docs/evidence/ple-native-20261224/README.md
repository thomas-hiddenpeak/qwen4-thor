# PLE 直接使用 Linux io_uring 的 L2 短验

对应 [#1493](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1493)，基线 `66d1216f7`。
交付渠道为源码。已登记的 rev796 与预发行版继续使用自己的依赖和回退路径。

## 内核与主机

```sh
cmake -S tests/ple_health_host -B .q4t-work/ple-host -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build .q4t-work/ple-host --parallel
ctest --test-dir .q4t-work/ple-host -V
python3 -IB docs/evidence/ple-native-20261224/verify.py
```

* 首次编译中嵌套映射类型的模板调用未通过 g++-14。独立定义映射类型后，原有九项故障、
  就绪与进度测试通过。补充四项后以 `-Wall -Wextra -Werror` 构建，合计 13 项通过。
* 使用真实内核队列、临时文件与固定缓冲区。独立测试替身只改变三类注册错误、
  拒绝注册、提交中断和每次提交数。验证普通读取、提交重试上限、描述符释放。
  合成完成项覆盖乱序、32 位回绕、缺失、重复、过期、越界长度、异常标志和溢出。
  真实读取覆盖 4,097 个页面，倒序比对全部行、尾页、重复与补零，含短读注入。
* 用原生 CMake、g++-14、CUDA 13.3、SM110a 和已缓存的构建依赖增量重建。
  [链接结果](checks.json)记录主程序、Guardian 和主机测试的直接依赖。
  对新检查提交旧引擎会拒绝 liburing。严格引擎检查仍报 ICU。静态、动态加载与外部
  进程的其余缺口见[依赖清单](../../ARCHITECTURE.md#生产依赖边界)。21 个辅助构建命令
  用 Python 语法树逐项比对，仅删除对应链接参数。旧实验重放应配套使用原提交的命令。

## 独立评审和补验

[首轮 13 项与业务回执](initial.json)及[当时的原始样本](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ab5319c05072dd0e3ff342203d02ef128d511290/docs/evidence/ple-native-20261224/synthetic.json)
对应早期引擎。评审指出，信号打断等待时，已有部分完成项的内核队列可提前返回成功。
修正后反复读取实际的完成数量，保留原消费位置，按原目标继续等待，最多允许八次
无进展重试。新增第 14 项 CPU 检查，模拟提前成功、中断后等齐、持续缺失和溢出。
模拟覆盖返回值与队列状态，未向真实模型发送信号。两次实机短验分别用一次模型加载和三条 Chat。
另用前置的拒绝编译头文件与无效同名链接库检测 liburing 引用，开启 ASan、UBSan 与泄漏检查，
独立调试构建的 14 项全部通过。
以下记录对应修正后的引擎。

## 设备业务

修正后在一份[严格租约](lease.json)内使用 `--nvml-session --inherit-lease`，按
[原生服务方式](../native-control-20261224/README.md)新建独立回环配置并运行一代模型。
[实际结果](business.json)在就绪、算术和工具回填后采样模型进程的映射与文件描述符。
三次均有内核队列和真实 PLE 表，未见 liburing 映射。采样无法证明两次采样之间的行为。
[合成 HTTP 样本](synthetic.json)保留请求和响应体，复核模型、42、工具参数、回填 ID、
流式 7319 与唯一结束事件。确认正常停止、进程退出、端口关闭及旧登记前后相同。

不作性能、整模型质量、长稳或 R07 结论。回退时先停止开发实例，再恢复基线源码与匹配
的库和工具。禁止用开发目录里的程序覆盖已登记包。
