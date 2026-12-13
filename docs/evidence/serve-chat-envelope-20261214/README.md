# Chat 创建时间、实际档位与旧任务读回

在主线 `0c02c2fd8`，主包与回退包的六份原始回包都有 `created` 和 `service_tier`。Python 和 Node 的规范化结果均丢失两项。同一版源码也无法从三份历史 SQLite 项目账本恢复已完成的任务，错误均为 `wire/response identity`。[修复前的实际结果](before.json)

## 客户端合同 · L1

4 份 JSON、2 份 SSE 共含 18 个原始对象。项目 Python、分别接两版官方 SDK 的项目 Node 客户端，以及四版官方 Python SDK 逐一读取。回放请求使用 `priority`，六份响应都保留服务端实际给出的 `default` 和各自的时间戳。流式多选择、未请求用量、晚到的档位、档位冲突、零时间戳、十进制边界与跨语言适配另用合同用例验证。Python 官方版本为 2.8.1、2.33.0、3.42.1、3.55.1，Node 为 6.34.0、7.47.0。上游冻结规范 SHA-256 为 `718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057`。[原始 HTTP](../serve-chat-usage-contract-20261211/managed.http.json.gz) · [采集身份](../serve-chat-usage-contract-20261211/managed.json) · [逐份回放](replay.json)

## 已保存的项目任务 · L2

在 Thor 上以 SQLite 只读、不可变方式打开原归档中三份数据库，并核对事件链、请求 ID 及原始报文摘要。三份任务均恢复为 `COMPLETED`，每份有一条已保存工具结果，答案引用 `docs/MODEL.md:L1-L24` 并给出 `Qwen4ExpForConditionalGeneration`。另有一份两轮文件日志完整恢复。对同一历史任务的私有副本运行正式迁移与查询入口，升级前得到 `runtime_changed`，升级后读回原答案。重复应用同一摘要没有再次迁移或执行工具。[归档](../serve-project-tasks-20261104/records.tar.gz) · [实机与回执](host.json) · [答案摘要及计数](replay.json)

新文件日志及 SQLite 响应事件声明回执版本 2。对每份历史任务在独立数据库中重建校验链，保留原报文，并将最后一份回执转换为 v2。完整回执通过；改时间、改档位、删档位、同时删两项的 12 个反例均被拒绝。v1 可以缺少旧写入器原本未保存的字段。已知老版本的显式迁移仍检验绑定、历史与剩余预算。[复核程序](verify.py)

本次新增验证使用 Thor 主机 CPU 和已采集报文，新增模型启动 0 次。六版 SDK 可用 `--sdk-plan` 复核；无该参数时运行项目 Python、原始账本及迁移检查。设备安装版本仍为 rev780。[分级证据](change-validation.json) · [设备登记](../serve-observer-mov-release-20261213/issued.json)
