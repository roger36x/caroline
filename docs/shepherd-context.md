# Shepherd 检查点与压缩

压缩时机、摘要和工具循环由原生 Harness 决定。检查点包含原生工作上下文、覆盖 Turn 和 source hash，按引擎、codec、cwd、明确模型及 provider 隔离。调整 effort、窗口或提示不会丢弃工作记忆，当前系统提示由 Runner 重新安装。未解析的默认模型快照保存为证据，不自动复用。

三引擎均恢复”检查点＋其后完整回合”，早期归档不删除。Codex 从完整 replacement history 与后缀读取工作上下文，不能把 compaction 通知当作完整检查点。迟到的快照不得覆盖较新边界。

跨引擎接管使用 `portable-working-context-v3`（继续读取已冻结的 v2，不重写旧载荷。v3 新增 Pi 分支摘要和扩展消息）。它从已验证并提交的 Claude／Pi 原生检查点纯本地派生出”压缩摘要＋摘要后的完整语义尾部”，不再次调用模型。派生记录以原生 checkpoint hash、覆盖 Turn 与 source hash 锚定，正文保存在会话私有统一归档，Coordinator 仍只存引用和哈希。Codex 0.154 在全新私有 thread 中通过 `thread/inject_items` 导入，摘要使用原生支持的 `content_item_kinds=compaction.summary`，工具调用只作为已配对的历史证据，不执行。注入后回读完整批次，partial 或篡改均在真实用户请求派发前阻断。

旧存储升级后，首次恢复可读取升级备份指定的 retired Binding，但覆盖范围、历史前缀及原生 revision 必须一致，不启动旧线程，也不重跑工具。Codex 在同 provider、cwd、codec 范围内可使用其他模型生成的最新工作快照，由原生引擎验证不透明内容。更晚的可验证 Portable Working Context 可替代较旧的目标缓存。保留来源模型，仅在新回合成功后保存目标模型检查点，不因切换模型而展开全历史。旧来源只有在来源校验和准入允许时才使用完整历史；缺少兼容检查点时按[上下文准入](shepherd-admission.md)生成有界历史。

## 手动压缩

`/compact` 由 Caroline 路由，三引擎均支持。Codex 在临时线程中恢复检查点与后缀，再调用 `thread/compact/start`。RPC 接受不代表完成，必须核对同线程通知和原生终态，并在停止 Writer 后导出完整 replacement history。成功的检查点与归档一起封存；取消、失败和原生 declined 不替换已有检查点。

Pi 的取消经 `abortCompaction` 确认。Claude 的命令 success 不覆盖较早的 `compact_result=failed`，相关版本记录和事件处理见[事件契约](shepherd-event-contract.md)。

## 清空上下文

`/clear` 在账本的 `context_clears` 追加一个回合序号，不调用模型，不新增回合，也不改写回合、归档和检查点。`UnifiedConnector.context()` 只取该序号之后的回合；序号同时进入检查点、超窗记录和常驻进程的复用键，因此旧检查点、迁移检查点、跨引擎检查点、降级摘录、流水条目和旧进程都不能把清空前的内容带回来。切换引擎、重启后仍然有效。清空前的常驻进程会被提前释放，但不以释放成功作为隔离依据。

- 聊天记录仍完整显示，并留一条“上下文已清空”分隔线；历史检索仍能读到旧回合，模型在用户要求或自行检索时可以取回。
- 系统约定、项目记忆、子助理名单和工作目录不属于聊天历史，照常带入。
- 从某条回复建分支，沿用该回复当时的上下文；新建子助理沿用当前上下文，刚清空就新建则从空上下文开始。
- 清空后才执行的 recap 仍按已完成的那一回合生成，避免漏记。
- 回合运行、压缩、切换或恢复期间拒绝清空；重复执行不会产生第二个边界。
- 旧版本程序不认识该字段，回退到旧版本后清空不再生效。

上下文不足时见[准入与超窗恢复](shepherd-admission.md)；执行时间见[等待与超时](shepherd-execution.md)。依据：[工作上下文](../caroline/lib/shepherd/codex_working_context.py)。
