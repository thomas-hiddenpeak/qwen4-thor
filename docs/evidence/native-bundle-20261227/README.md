# 托管程序组装与新旧版本核对

[#1646](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1646) 的 L2 范围是
Thor 主机上的生产控制程序、真实引擎封装、资格读端和部署保护。
[记录](host.json)仅含身份和检查结果。运行
`python3 -IB docs/evidence/native-bundle-20261227/verify.py` 可离线重算三份清单，
不会接触登记目录，也不会重演设备测试。

1. 按[独立托管包](../../SERVE_ACCESS.md#独立托管包)以 GCC 14 Release 构建，
   另用 `tests/managed_generation/control_kit.py BUILD OUTPUT` 核对 125 个编译输入和
   26 个反例。用前一项[通话验证](../native-sip-audio-20261227/host.json)的四个原文件
   及其清单，按[程序组装](../../SERVE_ACCESS.md#托管程序组装)核验同一目录。
   两次回执逐字节相同。执行程序时 PATH 指向不存在的目录。
2. `tests/managed_generation/managed_images.py` 依次接收控制封包器、控制包、
   控制摘要、引擎包、引擎摘要、经核准旧主备的私有输入和输出路径。核验
   11 个程序及两份原清单，拒绝 50 个异常，包括缺失、替换、硬链接、
   附加源码、旧发行决定及实际分发器或 Guardian 不符。失败样本只写临时副本。
3. `qualification_changes.cpp` 核验旧主备两个方向，拒绝 27 处变更。
   首次测试链接命令多指定了独立构建不存在的 `q4t_io`，改为直接链接
   独立管理库后执行通过。原生主机 `selection_contract.py` 两版分别对照
   363 和 153 次。`version_contract.py` 覆盖三个中断点。
   `deployment_contract.py` 用 14 份隔离样本验证部署保护，包括两次 CPU 子进程启动。
   新管理程序另只读检查现有登记的 42 个文件和版本状态。rev796 保持 STOPPED。
4. 未启动模型，未修改任何部署授权。旧资格只证明 v28 可继续核验。
   v29/v12 尚无通过业务、双向恢复和独立批准的新主备对。仍须保留托管工具功能、
   消除剩余依赖和完成综合发行。不能将本目录用作正式包。
