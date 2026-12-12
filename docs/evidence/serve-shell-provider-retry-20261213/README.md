# 托管 shell 供应商拒绝凭据后的 SDK 重试

rev770 的公开记录查询中，GitHub 对无效凭据返回了 401，q4t 通过 HTTPS 返回 `502 shell_resource_failed`。六版官方 SDK 按默认设置处理这一响应，每个客户端会自动再提交两次完整的 Responses 请求。修复把读取器收到的 401 传到 HTTP 写出器，在响应头发出前附带 `X-Should-Retry: false`。SDK 仍能读到与 rev770 逐字节相同的错误正文。 [原始供应商记录](../serve-public-project-provider-20261213/README.md) · [修改前](before.json.gz) · [修改后](after.json.gz)

| 受控供应商返回 | 每版 SDK 的 POST 次数，修复前 → 修复后 | 最终结果 |
|---|---|---|
| 持续 401 | 3 → 1 | 每次实际 HTTP 502 的正文摘要均与原业务回包一致。 |
| 503 后恢复 | 2 → 2 | 重试后的 HTTP 200 正文和源码树与原业务一致。 |
| 429 后恢复 | 2 → 2 | 同上。 |
| 带限流提示的 403 后恢复 | 2 → 2 | 同上。 |

四版 Python（2.8.1、2.33.0、3.42.1、3.55.1）和两版 Node（6.34.0、7.47.0）分别连接设备已安装的原生 TLS 入口。临时后端把每个 POST 交给真实的原生 HTTPS 读取器和 HTTP 写出器。成功请求从受控 TLS 供应商取回上次模型生成的 Responses 原件。修复前后分别观察到 54、42 对 POST 与 GET。客户端、后端、供应商独立计数一致。 [TLS 驱动](fixture.py) · [原生适配](native.cpp) · [Python](sdk.py) · [Node](sdk.mjs)

另一次 Thor 短验把确定的工具增量送入生产 Responses 执行器，覆盖直接 shell、程序调用 shell，以及从保存的程序与 shell 调用继续执行。每条路径先写临时文件，再访问实际 TLS 端点。三次 401 都传到了调用方；容器文件数为零，随后成功删除容器。六项原生合同另覆盖公开错误参数、未知写入结果和已开始的流只发送一个终态。 [执行器](dispatch.cpp) · [驱动](dispatch.py) · [三条路径结果](dispatch.json) · [定向合同](native-tests.txt)

本次两个严格租约分别为 17.436 秒和 2.188 秒，启动模型 0 次。原包身份、13 份客户与恢复状态和停止意图均已核对，GPU 锁已释放。设备登记为 rev770。旧包要求此请求只发送一次时，可显式设置 Python `max_retries=0` 或 Node `maxRetries: 0`。修正的默认行为进入下一次适用综合发行。私有供应商账号的授权成功与权限范围仍待实测。 [设备及构建身份](host.json) · [SDK 租约](lease.json) · [执行器租约](dispatch-lease.json)

下次阶段交付的源码范围已核对。将两项修复合计 9 个原生文件的补丁分别应用到 rev770 两条实际源码谱系的临时副本，各自核对了 1,148 个输入。回退包独有的 3 份评分实现已保留，两包各 11 份公开 schema 均可复用；原生程序的输入摘要已经改变，装机前需核验新的二进制和相应容量记录。此次只做源码预检。 [两个角色的输入和摘要](next-package-inputs.json)

在仓库根目录运行以下离线复核。

```sh
python3 -IB docs/evidence/serve-shell-provider-retry-20261213/verify.py
```

如需重做实机对照，`host.json` 记录了基线提交。分别在基线和修复的原生构建目录编译 `native.cpp`，基线定义 `Q4T_BASELINE`，链接各自 `q4t_session_target_contract` 使用的生产库。在修复目录按同一链接参数编译 `dispatch.cpp`，并让其同级的 `hosted-shell` 指向已登记解释器。两个租约回执的 `command` 记录了输入参数。SDK 路径清单含 `node` 可执行程序路径以及 `sdks` 映射，Python 值为各版本解释器路径，Node 值为各版本 `openai` 包目录。使用新的工作输出目录即可保留原始观察。
