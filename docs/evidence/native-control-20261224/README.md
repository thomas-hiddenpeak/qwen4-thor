# 本机原生服务与独立工具的验证

跟踪 [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)。
本轮交付渠道是主仓源码和[独立工具仓库](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/0fab4486801672c7d089206cca36918565099c1a)。
公开预发行版、已登记的主备包与配置均保持原样。

## 复核

* 从独立工具仓的上述提交干净检出，按其 README 运行 12 个离线用例。主仓随后移除
  `tools/` 下的 `gdn_chunked_ref.py`、`mrope_ref.py`、`roofline_prefill.py`、
  `loadtest.py`、`vision_processor_ref.py` 与 `video_processor_ref.py`。
  [处理器回执](boundary.json)中 32 个文件逐字节一致。两个 C++ 处理器直接读新仓生成的
  目录，2 例图像和 6 例视频均通过。最后的 FAIL 是缺少必需样本的负例。保留原模型参考值。旧使用者可在新仓按同名路径运行，
  命令行参数以新仓帮助为准。
* Thor 生产构建按[构建说明](../../../README.zh-CN.md#构建)选择原生 CMake，
  加 `-DQ4T_BUILD_TESTS=OFF -DQ4T_SERVICE_PYTHON_EXECUTABLE:FILEPATH=/nonexistent/python`，
  用 PATH 首位的失败桩记录对 python、python3 的查找。编译 `q4t` 后检查无桩命中、
  无 service-tools 目录。工具链、构建缓存和预置依赖仍来自现有设备。
  这项检查针对本项目的管理脚本依赖，未移除操作系统安装的 Python。
* 以下 C++ CPU 合同只替换测试目标中的设备观察器与模型，复用真实 CLI、Guardian、
  控制协议和落盘实现。覆盖冷启动观测缺失、运行中监控失能、真实故障分类的模拟、
  停止优先、锁冲突、后台启动、子树回收、损坏状态拒绝、预算及隔离。

```sh
cmake -S tests/native_service_host -B .q4t-work/native-service-host -DCMAKE_CXX_COMPILER=g++-14
cmake --build .q4t-work/native-service-host --parallel
ctest -V --test-dir .q4t-work/native-service-host
python3 -IB docs/evidence/native-control-20261224/verify.py
```

* [本机记录](checks.json)另含 5 项旧分发与 Guardian 兼容检查。
  首次兼容构建因临时目录不在工作区内被拒绝，改在仓库的 `.q4t-work/` 重建。
  追加设备故障组合时发现前台等待方与停止方同时读取最终回执会互抢独占锁。
  只读操作改用共享锁后，显式持有读锁的反例与完整的本机生命周期组合通过。
* [严格租约](lease.json)内用 `--nvml-session --inherit-lease` 启动驱动。
  新目录执行 [init、check](../../../README.zh-CN.md#从源码运行本机监护服务)，用
  `run` 在前台运行，传递同一文件描述符。CLI 环境设置 `PATH=/nonexistent`。
  经私有控制通道确认 `business_ready` 和重复启动拒绝。
  [业务结果](business.json)核对启动、算术和工具回填后各次采样的四个角色身份及
  `/proc/<pid>/maps`，均未发现 libpython。驱动本身与外层租约使用 Python。
  采样不能证明两次观测之间的行为。[合成请求与响应](synthetic.json)保留 HTTP
  响应体字节，离线逐个检查摘要、工具参数、关联 ID、流式终态和答案。
  停止后核对进程、端口、锁与原登记。未测性能、长稳、真实设备失能或 R07。

## 独立审查后的补验

[首轮结果](initial.json)对应 `765dbab2c`。修正执行许可、恢复标记、租约丢失、
每代加载超时及 CLI 信号收尾后完成 12 组 CPU 合同。前台及恢复加载窗口为 300 秒，
CPU 模拟目标把时间缩为 2 秒。新旧两次实机运行各用一次模型加载和三条 Chat，
上文业务与租约回执绑定修正后的文件。首轮审查修正使引擎和 Guardian 的摘要均发生变化。
这次实机补验后，仅增加链接检查再重链时，两个程序的摘要均保持不变。
直接链接检查拒绝把引擎当作 Guardian。严格检查仍报告 ICU 和 liburing，
当前未达到全产品零依赖。参见[依赖边界](../../ARCHITECTURE.md#生产依赖边界)。

## 仍需交付

本机服务仅面向可信回环，固定单序列。模型配置摘要不覆盖全部权重，控制根意外退出后
未清算的授权须保留现场处理。登记包的鉴权、TLS、配额、冷准入、版本切换与回退
仍使用原控制面。后续逐项迁移后再按综合发行资格核对。Python 应用执行与 METEOR
仍会按需使用 CPython。依赖引擎源码、测试数据或发行证明的开发脚本及独立客户端
还需逐项解耦。历史证据保留原路径。回退本轮代码时，恢复同一基线的构建入口、
服务源文件与工具，不把两种状态混用。
