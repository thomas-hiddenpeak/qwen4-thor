# 程序化 Python 按 JSON Schema 回答项目发行查询

将项目中原样保存的 rev766 发行回执上传到只读测试场景。提示只给出读取字段的程序，模型经 Python 打开文件，并在严格 JSON Schema 下生成版本号和主包摘要前缀。实际答案为 `{"revision":766,"primary_prefix":"da411ad899c4"}`，与文件、容器日志、程序输出逐项一致。 [项目原件](../serve-audio-shell-release-20261212/issued.json) · [请求](request.json) · [实机回执](execution.json)

独立的原生 TLS 服务只启动一次、生成一次，处理 5 个公开请求，租约用时 1 分 43 秒。按原 ID 取回同一资源及按序的 43 帧，第二租户得到 404。测试前后设备均为停止态 rev768，6 份实际部署摘要逐项相等。该候选包含主线程序化 Python 源码；rev768 上安装的双包及强类型客户端的交付边界仍按各自回执记录。 [租约](lease.json) · [源码](source.json) · [六版读取器](../serve-program-python-sdk-20261212/README.md)

运行 `python3 -IB docs/evidence/serve-program-record-schema-20261212/verify.py` 可核对原件、请求、完整回包、租约和实际终态。按工具、状态及推理组合的 L2 验证执行本项。
