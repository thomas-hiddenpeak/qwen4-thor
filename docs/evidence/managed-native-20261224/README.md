# 本机 C++ 服务成对升级和回退

[#1497](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1497) 交付源码本机入口。
适用可信单用户回环环境。原登记包仍有独立的控制程序和状态。本次未改登记。

## 核验方法

```sh
cmake -S tests/native_service_host -B .q4t-work/switch-cpu -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build .q4t-work/switch-cpu --parallel
ctest -V --test-dir .q4t-work/switch-cpu
python3 -IB docs/evidence/managed-native-20261224/verify.py
```

[14 组 CPU 合同](checks.json)包括错配的两个独立文件、相同文件的硬链接、符号链接、
摘要错误、两种独占锁、未停机、旧凭据重放和当前 Guardian 丢失后的回退。
生产构建用无效的管理解释器路径和 PATH 拦截，未命中解释器，未生成管理脚本包。
新程序空状态初始化后为 STOPPED，两种启动计数为零。直接链接仍含 ICU。

在 Thor 上使用[上版原件](../guardian-split-20261224/checks.json)和本次默认构建，
保留两组路径。按[本机操作指南](../../../README.zh-CN.md#成对切换本机引擎与-guardian)
在整个试验外层执行带 `--nvml-session --inherit-lease` 的项目互斥命令。
用旧程序初始化独立目录，在新程序上读取选择标识后执行升级。旧程序应拒绝 v2。
两次前台 `service run` 都继承同一个租约，环境中 PATH 指向不存在的目录。
每次检查进程文件与服务状态、就绪、重复启动拒绝、模型列表、固定请求、
持久停止、端口关闭与进程回收。在第一代运行时还验证拒绝回退，停机后再回退，
由旧程序读回 v1，执行第二代启动。两次选择变更均比较账本内容。
内存映射仅在就绪和 Chat 后采样，四个角色均未见 libpython 或 liburing。

## 结果及边界

[第一次失败](initial.json)保留 COMMAND_FAILED。第一次回答和停机后，测试驱动将输出目录
变量覆盖为请求对象，导致回退后保存记录失败。分开两种变量后，
[第一次完整往返](before-hardening.json)通过。进一步将初始化使用的 Guardian 摘要直接取自
编译产物并核对文件别名，两个程序的身份均改变。提交 `3c40dea4b` 的[独占记录](lease.json)中，
74 次采集均完成。[选择记录](switches.json)保存选择标识、两代文件摘要和配置、账本比较。
[真实请求与回答](business.json)按代保存合成样本及响应摘要。两次均得到 42。
状态目录、端口及设备路径未导出。

独立评审指出非 UTF-8 文件名可能导致旧选择无法读回。在隔离目录使用带单字节
`0xff` 的引擎路径复现，保留[评审前后实物对照](review.json)。修复后在创建状态和
替换选择前检查完整记录。初始化拒绝且未创建目录，升级拒绝且原标识、配置和账本未变。
使用 Ninja Multi-Config 交替构建 Release、Debug、Release，核对各自 Guardian、
生成的摘要和 CLI 内置值。复验 14 组 CPU 合同，并用新实物执行旧版初始化、新版升级、
检查、回退、旧版再次检查。重新构建的身份单列。复用此前未变的推理、启动、停机与
HTTP 路径的实机结果，新摘要本身未再次加载模型。

需撤销更新时先使用支持切换的 CLI 停止并回退，检查原配置与程序后再回退源码。
保留一代旧配置，后续升级会改变可选的上版。原版不会读取升级后的 v2。
更换主备登记、多客户入口、故障自动切换仍待交付。未执行性能、长稳及维护窗口测试。
