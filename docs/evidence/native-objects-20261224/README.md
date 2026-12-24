# 原生管理器的应用存储配置

[#1527](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1527)
接入[部署配置](../../SERVE_ACCESS.md#源码版应用对象存储)。本轮只验收源码，
设备登记版依旧为 rev796，核对时为 STOPPED。

[初始化](../../../src/service/native_state.cpp)将 `q4t-objects-v1` 解析为固定路径、
六个限额及录音选项。旧本机状态继续沿用环境目录。
[执行许可](../../../src/service/native_controller.cpp)绑定包含路径的配置摘要。
启动核对只看配置，不访问存储介质。操作端点按[原有合同](../../../src/server/chat_plan.cpp)
只报告目录来源、隔离方式和限额。部署切换要求配置相同。

## 复核方法

* 先构建原生程序并执行 `q4t_strict_direct_links`。用
  `tests/native_service_host` 配置独立的 CMake 构建，指定
  `Q4T_TEST_INGRESS` 为配套的网关绝对路径。构建后由 CTest 执行
  `native_object_contracts`、`native_service_contracts` 和
  `native_gateway_contracts`。主机夹具只模拟引擎和设备观察。
  [主机记录](checks.json)分别有 7、30、21 组输出。预算检查有重叠。
  两种初始化组合均用同一份有效内容核对 16 KiB 可导入、超出一字节和符号链接被拒。
* 对象工作进程使用原有 [38 个主机用例](../../../tests/server_object_store_test.cpp)，
  包含目录权限、锁冲突、写入失败与恢复。专项可执行文件仅注册所需的对象和语法进程入口。
  最初链接全部测试入口时缺少其他套件的夹具，随后补齐实际使用的语法进程测试配置。
  未改动原用例。三个生产程序的直接链接门通过。TLS 仍加载 OpenSSL。
* [同一严格租约](lease.json)内在两处独立安装相同构建，均核对实际进程路径。
  使用业务回执中 `application` 所列限额，`directory` 为空，导入后移除输入文件。
  在停止时切换至第二处，活动时回退被拒。经 TLS 保存客户甲的 Chat 并按 ID 查回。
  停止并回退到原安装，核对配置、四份管理状态和三份存储文件。
  再启动并查回同一消息，两代均比较 ID 和答案，客户乙两次查询都返回 404。
  乙独立请求也得到 42。两代均核对进程参数和配置，未创建旧的环境存储目录。
  [业务记录](business.json)保留输入问题、状态码、摘要和清理结果。
* 运行 `python3 -IB docs/evidence/native-objects-20261224/verify.py` 检查脱敏回执。
  两代共 76.63 秒。回退只确认同构建跨安装目录的数据连续性。
  未验证跨格式导入，未切换设备主备包，未运行全量性能或长稳测试。
