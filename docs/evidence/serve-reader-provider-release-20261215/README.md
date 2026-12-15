# 四组改动的主备资格

2026-12-15，在 Thor 上对主包与保留独立评分实现的回退包进行一次联合资格验证。覆盖 Chat 和 Responses 读取器、Google、Dropbox、Graph 原生翻页，以及宿主入口在途授权。客户设备在资格验证期间保留 rev784 停止态。[原冻结范围](../serve-rev784-preflight-20261215/README.md) · [实包](packages.json) · [合同与来源](freeze.json)

## 构建和复用

从原生主备各自的提交生成两个可复核的 Git 增量包，保留回退侧三处独立 Evals 输入。两个角色的 1,152 份协议输入分别有 13 项连接器变化。与预演比较，生产提交 b87f90045 仅增加文档及证据。33 项生产设置和八个构建目标的命令在替换构建目录前缀后保持一致。旧包归档的对象和库按摘要恢复到隔离目录。用同一链接命令先精确重现 rev784 两包的二进制，再按编译器的头文件依赖重编。每边 527 个服务对象中有 23 个需更新，含生成协议标识的 7 个使用者。

| 角色 | 原引擎与原样重链接 | 候选引擎 | 协议摘要 | 服务库回环 |
|---|---|---|---|---|
| [主包](primary-incremental.json) | c51021de | c15f6e44 | 56b2549e | [117 项通过](primary-provider.log) |
| [回退](fallback-incremental.json) | 36a7fa72 | 1212d14a | 3346b22b | [117 项通过](fallback-provider.log) |

回环程序使用实际封包对应的服务静态库。加密不可用的用例需要测试专用开关，首次编译缺少该开关，随后只在测试程序里加入故障注入版加密单元。没有在发行程序开启注入。业务回环使用测试对端，仍保留真实私有租户验收。

[管理程序](support.json)每边复核 86 份输入。三个媒体进程逐字节沿用，校验时仅允许将它们绑定至本次引擎。沿用原 CUDA 探测程序，本轮不执行冷启动。原生入口二进制保持不变。原随包客户端 4 个位置和宿主管理 3 个位置有变化，另加本次资格读取器。管理器提交后需再按该提交核对全部 203 个位置。

## 双包短验

[同一 GPU 租约](lease.json)下，两个角色的默认及轻量配置各执行 5 个公开 HTTPS 请求，含 2 次生成。共 20 个请求、8 次生成，四次均读到本项目真实文档，核验工具回填、SSE 终态、同租户读回和跨租户 404。四个进程均正常退出，端口释放，20 份保护文件未变。314 次查询观察到的 PID 与四次启动一致。轮询无法排除采样间隔内短暂干扰。[业务结果](device.json) · [原始回放](capacity.wire.tar.gz)

[主包](primary-verification.json)和[回退包](fallback-verification.json)各拒绝 80 份异常记录，包括修改媒体进程或引擎绑定。首次生成资格时发生布尔字面量格式错误，修正生成器后复用原实测文件。没有追加模型启动。此前提前发起的[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49463441130)已取消，必须使用包含实测资格的管理器提交进行阶段 CI。

[主包迁移](migration-primary.json)与[回退迁移](migration-fallback.json)已在各自随包管理器下验证。同能力服务可双向迁移，拒绝损坏的登记绑定。[实物核验](transitions.json)与预演一致，下文另列六向实机续答。登记和用户 24 小时运行不计入此资格。仓库根目录可执行下列只读复核。

~~~bash
python3 -IB docs/evidence/serve-reader-provider-release-20261215/verify.py
~~~

## rev786 登记与交接

rev786 主包与独立回退包已登记，服务按原意图保持停止。四组变更共用一次阶段发行。两包的默认与轻量配置共处理 20 个 TLS 请求，两个受管服务在隔离回环上另处理 8 个 HTTP 请求，合计 12 次生成。另用 12 条 TLS Chat 验证了 6 个中断任务，项目资料各读取一次。 [登记](issued.json) · [四组证据](registration/conditions.json) · [交接](registration/operator-readback.json)

两包都更新了 Chat 和 Responses 读取器、Google、Dropbox 和 Graph 翻页以及宿主入口撤权。工具参数、结构化值和用量校验要传入原请求。已安装在包外的受保护宿主入口需按新包重新准备和核验，登记不会改写该副本。

四版 Python 和两版 Node SDK 回放两包的真实项目查询。20 次工具调用、20 次完整流与 20 次断流读回符合预期，100 个参数或计数错误、断流缺终态及无效结构化读回均被拒绝。 [SDK 对照](registration/project-stream-sdks.json) · [随包读取器](registration/packaged-readers.json)

同能力新主备之间允许服务接管。只读项目任务按主模型名和登记协议显式迁移。rev784 两个角色均可迁往 rev786 任一角色，新主备之间可以双向迁移。服务接管不会改写外部 SQLite。不能假定任务可原路写回 rev784。 [迁移矩阵](../serve-reader-task-continuity-20261215/README.md)

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49465478499) 用时 39.5 分钟，4,363 项合同通过。签封业务与 CI 重叠 7.4 分钟。停止态登记用时 56.3 分钟。从首次容量验证到登记完成共 106.9 分钟。受监护业务和任务迁移合计有 11.0 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 11.2 分钟，发布事务约 26.6 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](registration/registration-intervals.json)

发行声明覆盖 219/231 个范围内方法。真实媒体生成及来源检测的 12 个方法、私有供应商、R07 维护窗口、整服务物理内存硬上限、R09 重启接管、语音试听与 24 小时长稳继续保留。

四组需求按[冻结队列](registration/queue-before.json)逐项关联主备清单和 [8 份来源回执](registration/condition-match.json)。签封时重新核对每包 203 个分发位置，其中 8 个相较前版有变动。验证了两份宿主入口副本的完整性及篡改拒绝，未安装或启动宿主服务。

[两次无损归档](registration/storage-headroom.json)分别处理 1,524 和 656 份已关闭的转储，逐文件核对，抽取 6 份还原，合计净释放约 1.30 GiB。旧包保留。登记过程中未启停模型，13 份受保护文件保持不变。

在仓库根目录复核登记、两包业务和交接记录。

~~~sh
python3 -IB docs/evidence/serve-reader-provider-release-20261215/registration/verify_handoff.py
~~~
