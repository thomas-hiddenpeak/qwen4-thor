# 增量链接的入口对象核对

2026-12-14，Q02，L1。Thor 上复用已通过业务短验的程序和历史失败记录。未启动服务、申请 GPU 或变更 rev782。

## 何时使用

仅适用于从已有 `libq4t_server.a` 和一组保留文件增量链接主程序、接入程序的开发路径。常规 CMake 构建仍由构建系统跟踪依赖。增量路径先根据受影响的源码、头文件、生成文件和编译选项确定必编集合。再核对上一次直接链接的独立对象。这些对象不会随服务静态库继承。

```sh
parent=docs/evidence/serve-memory-observation-20261214/native.json
candidate=build/serve-sip-recovery-20261214/native.json
python3 -IB tools/ci/native_relink.py --parent "$parent"
python3 -IB tools/ci/native_relink.py --parent "$parent" --candidate "$candidate"
```

第一条在编译前列出额外的对象，第二条在申请 GPU 租约前核对父子关系和两版实际程序、接入程序、服务库、协议来源清单。两条命令都可带 `--reuse-from 目录`。目录内按清单保留相对路径，父记录旁的 `intermediates.json` 提供已验摘要。只有与父版本逐字节相同且本次未受影响的对象可以复用。目录不存在该对象、缺少摘要或文件已改变时需要重编。若链接输入集合本身发生变化，重新确定构建基线。

PR 对提交中的增量 `native.json` 复核父程序、协议、服务库、保留输入及对象继承。历史单程序过渡仅比较具有共同定义的三项身份。CI 不读取设备目录，实际文件核对由上面的本机命令完成。此项检查不能证明源码依赖分析全面，也不能替代运行时业务验收。

## 本次结果

[首轮失败](../serve-sip-recovery-20261214/first-native.json)和[已验程序](../serve-sip-recovery-20261214/native.json)的协议与服务静态库完全相同。旧缓存中三个文件可复用，另外三个文件 `main.cpp.o`、`http_request.cpp.o`、`ingress_main.cpp.o` 与父记录不符。[检查拒绝首轮输入](stale.log)，[修正版实物通过](current.json)。

沿用原 Ninja 最后两条链接指令，核对 35 个项目输入。上述三件旧文件换为与父记录一致的已验对象，其余三件直接使用原缓存。两份程序均与已过 L2 的版本逐字节相同。[文件摘要](comparison.json) · [链接输出](replay.log) · [重用复核](verified-reuse.json) · [35 项合同](contracts.log)

离线复核使用 `python3 -IB docs/evidence/serve-native-relink-20261214/verify.py`。原始[重链接脚本](replay.py)依赖当时的 Thor 原生构建树、保留对象和 SIP 阶段目录，其中 `verify-intermediate.json` 是[已验对象清单](../serve-sip-recovery-20261214/intermediates.json)的本机副本。重放时将脚本放到同一工作区下独立空的 `build/<目录>`，避免覆盖原产物。
