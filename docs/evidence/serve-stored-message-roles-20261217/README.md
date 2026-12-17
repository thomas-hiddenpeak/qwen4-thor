# 已存 Chat 消息的角色与正文

本次 L1 修复适用于仓库里的 [Python 分页助手](../../../tools/serve_chat_storage/python_client.py)及使用 [q4t 扩展校验器](../../../tools/serve_protocol/check_contract.py)读取应用 schema 或 OpenAPI 的客户端。使用时将助手和校验器固定到同一提交。设备 rev794、独立八文件包和服务端的存储格式都保持原样。

## 读取规则

- `user`、`system`、`developer` 的标量正文可以是空字符串。正文为 null 时必须有合法的内容分段。只有媒体的用户消息可以没有可见文本，空分段数组无效。
- `refusal` 只属于助手消息，显式 null 也受角色限制。非空的 `audio` 引用只属于助手，`audio: null` 可表示没有音频。
- `name` 以 UTF-8 字节数计，最多 4,096 字节。助手空正文和旧式函数的空结果仍有效。工具结果与调用之间的关系继续由[分页和跨页检查](../serve-stored-page-turns-20261216/README.md)核对。

上述规则与[原生消息检查](../../../src/server/chat_template.cpp)、[音频历史](../../../src/server/chat_audio_output.cpp)和[公开页投影](../../../src/server/chat_storage.cpp)对应。单独使用标准 JSON Schema 校验器时，不会执行 q4t 的自定义关键字。

## 回归结果

以[已验收的原生页面](../serve-chat-mixed-history-20261212/http.json.gz)为输入，[分项改变内容](cases.py)，保留 ID、顺序和游标。每个版本发起 31 次本地模拟 GET。Python SDK 2.8.1、2.33.0、3.42.1 和 3.55.1 的旧助手全部误收 20 个异常页面。修复后合计保留 44 次有效读取，拒绝 80 次异常读取，错误路径均定位到预期条目和字段。7 组定向合同共 112 项通过。

[SDK 读取脚本](pages.py)使用本地模拟传输。[前后判定与单元输出](observations.json.gz)保留两版结果。在本次提交运行以下命令只复核已有记录，不发出网络请求。

~~~sh
python3 -IB docs/evidence/serve-stored-message-roles-20261217/verify.py
~~~
