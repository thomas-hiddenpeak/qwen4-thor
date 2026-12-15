# Graph 的下一页能否继续读取

2026-12-15，A11、A12、Q01、Q02，Thor 本机 L2。用原生提供方代码和回环 HTTP 对端核对调用、请求目标、响应或错误。没有启动模型、发送外部请求、接触真实租户或改变设备登记。

| 旧实现中的问题 | 修复后的行为 |
|---|---|
| 返回相同链接时，新加密的令牌看起来仍在变化 | Outlook 和 Teams 在签发前比对实际的 HTTP 请求目标。即使域名显式附加 443，重复目标也返回提供方响应错误 |
| 旧 Outlook 链接声明每页 1 条，当前页仍可交出 2 条 | 旧式和受保护的续页都核对当前页的条数。链接与原调用分别有限制时采用较小值 |
| 上游声明无效的 `$top` 仍可拿到游标 | 上游的无效值返回 502。客户端直接提交无效旧链接得到参数错误，未发出请求 |
| Graph 搜索会交出大于本工具输入上限的下一偏移量 | 达到本地容量边界且仍有后续记录时，返回明确的 413 容量错误。正好 1,000,000 可续读，末页仍返回空偏移量 |

受保护游标按原有规则绑定账号、工具及查询。比较的是相邻两次请求的目标字节，不改写或推断供应商的查询语义。支持不同目标的空页。未尝试追踪跨多次独立工具调用的长环，也未扩大 URL、授权或响应上限。Graph 搜索覆盖日历、Teams、SharePoint 搜索和最近文档。

## 验证

[四组原版失败](before.log)与[改后 50 项实测](all.log)使用同一被核对的 rev784 基础库。重新编译提供方、HTTP、策略和测试单元。两次构建均启用 `-Wall -Wextra -Werror`。[设备与两包来源](thor.json)确认两个已登记版本的五个 Graph 文件均为修复前版本。依赖这一能力的预构建部署与[Google 和 Dropbox](../serve-provider-pages-20261215/README.md)一起进入下一次综合发行。真实账号的授权、记录和分页行为仍待运营方环境验证。

在仓库根目录可离线复核原始回执。若已构建原生测试入口，以下第二组命令只选取受影响的 Graph 测试。

~~~bash
python3 -IB docs/evidence/serve-graph-continue-20261215/verify.py

sed -n 's/^\[PASS\] //p' docs/evidence/serve-graph-continue-20261215/all.log > build/graph-continued.txt
build/q4t_host_tests --required-list build/graph-continued.txt
~~~
