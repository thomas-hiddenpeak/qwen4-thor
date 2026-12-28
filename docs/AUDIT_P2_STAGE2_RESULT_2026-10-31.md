# 审计P2第二阶段交付

A5/A6完成实现、真实HTTP与默认安装健康。源码98c42bf，阶段默认
b11ed66c/6ed16aec；5e6249fc/cb90c388完整回退对保留。A1～A4/A7
实现不变，复用第一阶段接受；A8独立进入工具阶段。

## 修复与检查

A5共享ModelConfig真实默认max_prefill=2048，在模型加载前拒绝
max_seq超过有效forward行数。no-budget、startup-plan off/auto/
required和max_prefill=0均覆盖；预算API同样拒绝显式非法组合，
自动序列搜索以forward行数为上限，原MTP B×(k+1)约束保持。

A6新增q4t_execution_steps_total，只在prefill、draft和decode已有
成功完成边界增加，不新增GPU同步。监督器使用该指标，输出token
累计仍在请求完成时增加。持续执行的长请求不会因此被误杀；排队
取消/拒绝不算执行进度，真正停滞仍在1260秒阈值后处理，缺少指标
的旧backend与新监督器配对明确失败。

109项host（含73项发布要求）、28项预算、5项生产supervise时钟/
进程替身及4种启动前无效CLI全部通过，Thor全量构建零警告。
旧实现的长请求误杀反例保留；监督锁改为with作用域时首次漏删
旧解锁语句造成CPU失败，修复后仅重验监督组，原失败不覆盖。

## 真实HTTP与边界

父/候选plain、full、subset各1K/8K共12请求，完整文本、usage和
终态相同；资源、请求释放和退出均通过。两边同样每50ms采样指标。
8K在途时累计输出仍为此前的7个token，执行计数已plain 7→8、
full 4→5、subset 4→5，证明生产者在请求结束前实际推进。
消费者长时间逻辑另由模拟40分钟的生产循环验证；不声称进行了
21分钟或3小时真实生成长跑，也不把该心跳作为GPU利用率指标。

| 模式 | 1K父→候选秒 | 8K父→候选秒 |
|---|---:|---:|
| plain | 1.234→1.200 | 5.696→5.699 |
| full | 1.176→1.163 | 6.069→6.093 |
| subset | 1.135→1.125 | 5.936→5.952 |

正确性与质量均通过，按非性能业务推进接受本次有界影响；单配对
不支持统计非劣或性能优化结论。GPU算子/数值不变，无新增GPU单测。

实际4槽full/subset共6安装健康全部通过，公共命中8192、私有命中
9230，答案831907/44正确，reservation资源最终清零、guard完成。
阶段合计18HTTP/8启动，无ENV_ABORT，原90分钟截止未重置；已清除
恢复标记，无常驻服务。不会为工具阶段重复这些同身份模型检查。

## 证据与回退

[133份原始证据清单](evidence/audit-p2-stage2-20261031/files.json)
保存来源/SHA256/字节数，包含全部在途采样、测量与健康日志。
完整回退/候选/169项源码/工具/head在
`.q4t-work/audit-p2-20261031/stage2/delivery-package/`，同级
`evidence-archive/`与`health-archive/`有独立封条。

通用[回退工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/verify/audit_p2/rollback.py)使用当前guard
检查历史封条与已知默认配对，具体最终入口见8项总收尾结果。
分文件原子替换仍不等于跨文件断电事务。第三阶段仅补工具接受
元数据，运行时b11ed66c及其测量身份保持。
