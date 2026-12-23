# Guardian 两种构建的入口隔离

[问题 #1495](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1495)关联
[生产依赖要求](../../ARCHITECTURE.md#生产依赖边界)。本次交付渠道是主线源码。
原设备主备版本、解释器与状态不变。本机实例仍限可信回环。

## 主机合同

```sh
cmake -S tests/native_service_host -B .q4t-work/native-only -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build .q4t-work/native-only --parallel
ctest -V --test-dir .q4t-work/native-only
cmake -S tests/service_cli_host -B .q4t-work/packaged -DCMAKE_CXX_COMPILER=g++-14 -DQ4T_ENABLE_LEGACY_SERVICE=ON
cmake --build .q4t-work/packaged --target q4t_service_cli_fixture q4t_guardian_journal_tests --parallel
Q4T_TEST_OUTPUT_DIR="$PWD/.q4t-work/packaged/check" .q4t-work/packaged/q4t_guardian_journal_tests /usr/bin/python3 "$PWD/tools/serve_recovery/journal.py"
python3 -IB docs/evidence/guardian-split-20261224/verify.py
```

[主机记录](checks.json)包括 13 组原生用例、13 项兼容账本和 5 项兼容分发及生命周期合同。
原生测试通过 inotify 确认两种旧参数均未打开配置文件，原生账本在创建工作进程前拒绝错配。
独立评审后分别覆盖空命令配旧模式、空命令配版本域、仅传解释器、仅传脚本、完整旧式命令五种错误。
兼容测试使用单独构建的 Guardian、临时目录与测试控制器，包含真实账本通信与版本事务。
公共主机项目和默认构建携带的独立测试目标也分别执行了 13 项账本合同。
这些开发检查需要 Python。原生构建用原生 CMake 和拦截解释器的 PATH，未生成管理脚本包。

[正式编译程序的参数对照](boundary.json)使用同一不存在的测试文件。
旧 Guardian 和显式兼容程序报告打开失败。新默认程序直接报入口错误。
兼容程序拒绝原生入口。原登记版及其原配置没有参与反例。

## Thor 短验

[首轮](initial.json)在模型加载过程中检测到同机并行执行的 CPU 账本测试，
外层租约按项目规则中止。保留 ENV_ABORT。没有 HTTP 请求，已收到停止及清理回执。
该 CPU 用例结束后，在[新的严格租约](lease.json)下单独复验。没有更改互斥检测。
按[源码本机服务](../../../README.zh-CN.md#从源码运行本机监护服务)使用一代模型、
一个新目录和同一继承租约，依次核对就绪、重复启动拒绝、模型列表、一条 Chat 与停止。
[业务结果](business.json)和[合成样本](synthetic.json)绑定实际引擎与 Guardian 身份。
就绪及回答后在四个角色采样未见 libpython，采样无法排除间隔内的行为。
引擎与[上次 PLE 验收](../ple-native-20261224/README.md)逐字节相同，仅 Guardian 更新。
未重复工具协议与全模型质量测试。

停止开发实例后可回退到 `315690b9d` 的配套构建和原独立状态。新旧程序分别固定身份，
不可替换状态目录中已绑定的程序，也不可将本机入口指向已登记状态。
本次未做新的设备登记、整包资格、性能、维护窗口或长稳验收。
