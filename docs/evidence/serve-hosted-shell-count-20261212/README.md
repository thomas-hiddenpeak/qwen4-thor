# 托管 shell 声明和输入 token 计数

输入计数现在使用 SDK 的自动容器、引用容器声明和实际模型模板。迟加载的工具按其在历史中的位置渲染。模型看到执行方式与工作目录，文件 ID、容器 ID、内联包和域凭据均不进入工具说明。本地 shell 保留原有调用与客户端回填合同。公开生成对尚无执行器的托管请求继续返回 503。错误声明在生成和计数入口均返回 400 和字段路径。 [官方 Responses 接口](https://developers.openai.com/api/reference/resources/responses/methods/create) · [Shell 模式](https://developers.openai.com/api/docs/guides/tools-shell)

| 同一个文本请求 | 原生输入 token | 独立 BPE |
|---|---:|---:|
| 普通文本 | 83 | 83 |
| 客户端本地 shell | 404 | 404 |
| 省略环境、null、自动容器、本租户引用、其他租户引用、不存在的引用 | 各 412 | 各 412 |

Thor 原生程序实际创建了一个容器，以两个租户调用生产计数规划、提示渲染和分词函数。共 8 个成功样本。缺少容器 ID 的另一个样本返回 400。计数前后，两份容器列表和原容器元数据完全一致。外租户直接读取原容器仍返回 404。本轮通过 CPU 入口实测，没有启动模型、发布设备包或取得新的 HTTP 流事件。 [原生记录](thor.json) · [观测程序](measure.cpp) · [独立分词复核](observe.py)

17 项定向原生回归零跳过。首轮局部链接器没有附带测试所需的对象工作器入口，使程序化 shell 续读测试失败。用相同的生产对象和程序工作器入口重新链接后，该用例通过。固定 SDK 生成的既有环境模板图逐字节相同。 [首轮](cpu-first.txt) · [定向结果](cpu.txt) · [六版 SDK 的事件定义](sdk.json)

Thor 的无特权用户命名空间在运行命令前被拒绝。另一条路线使用项目已有的 QuickJS 和上游 just-bash 3.6.4 浏览器实现，在独立进程的内存文件系统中实跑。两个文件系统各自保留内容，管道输出两行的计数，标准错误为 `error`，退出码为 3。宿主专用标记文件在虚拟文件系统中不可读，循环预算生效，500 毫秒外部期限回收了仍在运行的进程。原版浏览器模块还有静态依赖，单独载入会失败，本次原型使用了构建期打包。产品接入还需固定可分发源码和许可、接入原生工作器、实现事务写回，并验证输出发布、部分结果、取消和续读。 [原型回执](portable.json) · [上游项目](https://github.com/vercel-labs/just-bash)

可在现有启用测试的原生 Ninja 构建目录复现 CPU 观测。第三个参数指定尚未创建的构建输出目录，所用 Python 环境需已安装 Hugging Face tokenizers。

```sh
python3 -B docs/evidence/serve-hosted-shell-count-20261212/observe.py \
    <native-build> <tokenizer.json> build/shell-count-observation
python3 -IB docs/evidence/serve-hosted-shell-count-20261212/verify.py
```
