# 原生网关与独立恢复

[#1517](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1517) 的源码交付和 L2 短验。
[接入指南](../../SERVE_ACCESS.md#源码版固定客户网关)给出配置方式。默认本机控制器直接托管
`q4t-ingress`，复用原有转发、TLS 和客户限流。当前 TLS 仍使用系统 OpenSSL 3。
动态密钥发布、完整资源管理与登记版迁移仍在 [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)。

## 复核方法

* [构建与主机检查](checks.json)记录引擎、Guardian 和网关的直接依赖检查。
  正常链接后检查和 `q4t_strict_direct_links` 均通过。三者摘要与实机短验版本相同。
  用 g++-14 将空 main 加 `-Wl,--no-as-needed -l:libz.so.1` 单独链接，
  在 `cmake/NativeLinkAudit.cmake` 三种程序规则下均被拒绝。以引擎程序作为入口反例，
  入口规则拒绝直接加载 CUDA 运行库。
  构建时阻断 PATH 中的 Python 入口。另用测试开启的原生构建链接
  `q4t_ingress_no_tls`。直接链接清单不覆盖延迟加载或静态组件。
* 在 [Thor 源码构建](../../../README.zh-CN.md#构建)中另建 `q4t_ingress` 目标。
  主机测试用假的模型和采集器，网关使用真实程序。原有 30 项通过。
  带入口运行时另有 4 组检查，其中一组复用预算与代号检查。
  旧托管入口的 5 项兼容测试覆盖 Chat、Responses 版本、转发头、健康和独立退出。
  可按以下命令重现原生主机部分，使用全新的构建目录。

```bash
host=.q4t-work/managed-ingress-host
mkdir -p "$host"
install -m 0755 .q4t-work/dev-build/q4t-ingress "$host/q4t-ingress"
cmake -S tests/native_service_host -B "$host" -DCMAKE_CXX_COMPILER=g++-14 \
  -DCMAKE_BUILD_TYPE=Release -DQ4T_TEST_INGRESS="$PWD/$host/q4t-ingress"
cmake --build "$host" --parallel
ctest --test-dir "$host" --output-on-failure
```

* [实机记录](business.json)含三程序摘要、容量、策略参数和响应体摘要。
  独立新建服务和临时证书，校验 localhost 身份，服务 PATH 指向空位置。
  [同一 GPU 租约](lease.json)覆盖一次模型启动、全部请求、一次网关替换和清理。
  仅在核对 PID、父进程、启动时刻、程序和状态目录后，对测试网关的 pidfd 发送 SIGKILL。
  未终止其他进程。原始配置、私钥和令牌不随回执发布。
* 用 `python3 -IB docs/evidence/native-gateway-20261224/verify.py` 核对脱敏记录。
  记录检查不会启动模型。实机短验按[项目租约规则](../../../AGENTS.md#硬性约定)执行。
  监控采样不能排除短于采样周期的干扰。

## 结果与边界

| 观察 | 结果 |
|---|---|
| 运维口就绪与实际配置 | 200，策略、协议和容量匹配 |
| 网关匿名和错误密钥 | 401，替换后错误密钥仍为 401 |
| 第一客户 | HTTPS Chat 得到 42，下一次因 RPM 返回 429 |
| 入口异常与恢复 | 5.555 秒后第二代接回，模型和控制器均为原进程 |
| 恢复后 | 同一客户仍为 429，另一客户得到 42，两客户各结算 87 token |
| 退出 | 持久 STOPPED，三端口关闭，进程退出，显存计费归零，启动分配全部释放 |

业务采样时五种进程均未映射 libpython 或 ICU。网关实际加载了 libssl.so.3。
此处验证的是模型侧 RPM 结算，入口自身的瞬时速率桶仍属于单个入口进程。
测试覆盖回环 TLS，未做公网部署、证书轮换、长稳或完整双包资格验证。

设备 rev796 登记、停止意图和默认程序摘要前后一致。回退时先停流并确认清理，
保持原服务目录与固定入口，使用支持相同状态格式的引擎和 Guardian 成对回退。
旧登记版使用自己的状态和配套程序。不要把新状态交给旧程序，也不要复制或重置用量账本。
