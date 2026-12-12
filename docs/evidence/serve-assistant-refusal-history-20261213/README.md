# Assistants 续轮的拒答历史

综合发行的四次取消均产生了真实拒答。GET 与客户端已保留消息类型，旧版在同一线程的下一次 Run 将 `refusal` 写成 `input_text`。首次修正只保留类型时，Responses 的旧适配器又把一条含正文与拒答的消息拆成三条，给模型增加两次助手发言。两项问题均在 Thor CPU 上复现。 [旧版失败](before.txt) · [中间版本失败](typed-only.txt)

Run 现在保留拒答字段。Responses 将同一条消息的不同内容块一次送给原生 Chat，并保持原顺序、公共错误位置及缓存边界。对象库重开、历史截断、拒答、普通文本、工具续跑和客户端错误位置等 14 项定向合同通过。 [用例结果](checks.txt) · [设备与二进制身份](host.json)

用四份原始 HTTP 捕获各做了三次 CPU 重放。第一种重建原始首轮。第二种将实际取消的消息用于续轮。第三种在该消息的拒答前后添加两段正文，检查内容顺序。修正后十二份渲染提示均与相同输入的直接 Chat 逐字节一致。原始首轮始终为 559 字节，错误拆分在四个混合对照中各增加 103 字节。原始写作请求为什么引发拒答，仍是模型质量待查项。 [输入捕获](../serve-assistants-terminal-release-20261213/capacity.wire.tar.gz) · [实测原生提示](native.json.gz)

在仓库根目录执行 `python3 -IB docs/evidence/serve-assistant-refusal-history-20261213/verify.py` 可复核两项失败与最终结果。本项源码单独合入，归入下一个确有部署需求的发行窗口。
