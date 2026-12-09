# 流水：发生过什么

> 流水按月追加写入数据目录的 `events/events-<年>-<月>.jsonl`，全部工作流共用。它只追加、不改写，是项目模型的输入，不是成品记忆。字段与格式见 `docs/event-log-sample.md`。

## 谁写

- 正常会话：Caroline 在回合收尾后由隔离 recap 支线逐条写入流水条目，每条带结果词（如“决定”“完成”“阻碍”）和指回原话的 `ref`。
- 任务变更：`caroline-task` 与界面对任务的新建、修改、删除经任务账本写入。
- 主动留存：仅在用户明确要求，或缺口、关键纠正、阻碍必须立即留存时，用 journal skill 设置即时 recap 请求；正文仍由隔离支线生成，主会话不自己写摘要。
- 不为普通完成态再补一条同义流水。

## 怎么查

```text
caroline-events query --kind 决定 --date 2026-12-09
caroline-events query --q <关键词>
caroline-events trace --task <任务号>
caroline-events board
```

记错的条目不改原行，用 `caroline-events fix` 追加一条指向原行的修正。

## 与旧 journal.md 的关系

`.memory/<工作流>/journal/journal.md` 是旧的流水文件，自流水上线后不再写入，存量留在原处。受管会话直接写这个目录仍会被拦截。项目模型只读流水和任务账本，不读 `journal.md`。

## 边界

具名个人评价、政治判断、私聊与私有理由不得写进仓库；须留在本机的敏感信息和禁止事项经 memory skill 写入 `_sealed`。
