# 使用保存的 Chat 语音消息继续对话

把保存的完整助手回包传给 Python `make_request` 或 Node `makeRequest`，旧客户端会把音频正文、转写和过期时间写入下一轮历史。原生接口只接受 `audio.id`。新客户端在私有副本上校验完整音频并转换为引用，也接受已有的合法引用。部分响应、非法 ID、非规范 Base64 或未知音频字段会触发协议错误。输入录音和已有工具结果保持原样。应用仍须选择已完成的回答，权限、有效期及转写查询由服务端检查。

## L1 客户端

自[既有 Thor 业务原件](../serve-chat-audio-output-http-20261118/records.tar.gz)读取五份正文。包括纯音频 JSON、中文 SSE、工具回填后的语音、两个结构化候选和已存回答。其中已存回答与首条正文相同，共六个回答、五个不同的音频 ID。直接发送带完整音频的六个历史均不符合请求 schema。转换后的历史全部通过，和逐条调用 `append_final` 一致。已存回答引用与真实的续聊请求一致。[输入摘要和结果](report.json)

四版 Python 和两版 Node 在内存传输层各执行 12 次请求。每版回放 5 份原始响应，检查 6 个回答各自的下一轮序列化，并对取回的同一条历史核对成功与 404。用于检查序列化的其他引用均注入原有 404 回包，未发出实际查询。真实跨客户拒绝沿用此前业务证据。两个 Python 3.x 读取器会为仅带 ID 或过期时间的增量补上空值，初版回放脚本拼接失败。改用 `model_dump(exclude_unset=True)` 保留实际出现的字段后，音频数据与原文一致。[六版结果](sdks.json) · [Python](sdk.py) · [Node](sdk.mjs)

Python 客户端与结构化请求 73 和 10 项，两版 Node 各 91 项通过。两份 rev780 包的客户端都能直接发送 ID 引用。用完整消息构造请求时，两包里的 Python 和 Node 都会保留不应回传的音频字段。仅需这项能力的应用可以先用源码客户端，或在应用中自己传 ID。[安装包读回](installed.json) · [验证程序](installed.py)

## L2 任务源码身份

任务读写器固定了 Python 客户端摘要。本次登记 [#533](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/533) 主线源码并比对两条实际 TLS 任务的读写器摘要。在 Thor 的临时私有目录中，用该版本写入四种任务并核对快照。显式升级、重复应用、已知结果续答、两类未知状态和错误来源反例均符合预期，工具重复读取 0 次。模型调用由测试替身提供。57 项任务用例中，历史归档校验首次缺少稀疏检出的清单，补齐结果文件和临时目录后单独复验通过。模型启动 0 次。[主机摘要](host.json) · [Python 与归档日志](host-logs.json.gz) · [旧源码](source-history.tar.gz)

在当前提交的仓库根目录运行 `python3 -IB docs/evidence/serve-audio-history-client-20261214/verify.py` 可核对归档、schema、设备包摘要和旧任务升级。`--export` 只输出本组离线回放输入，供对应版本环境的 `sdk.py` 或 `sdk.mjs SDK_DIRECTORY VERSION` 从标准输入读取。
