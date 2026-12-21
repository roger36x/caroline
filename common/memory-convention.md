# 记忆写入约定

> 本文件是助理记忆的通用语义约定。实际命令、参数和准入规则以 memory skill 为准；物理目录名不作为用户接口。

## 三部分

| 部分 | 用途 | 写入者 |
| --- | --- | --- |
| 流水 | 记录发生过什么：完成、决定、发现、发出、收到、提出、受阻 | Caroline 隔离 recap 与任务账本，只追加 |
| `notes/rollup-current.md` | 当前项目模型 | 记忆引擎根据流水和任务状态整篇重写 |
| `sealed` | 仅限本机的敏感信息和禁止事项 | memory skill |

`pinned`、`fact` 两档和旧目录 `sot` 已退役。`mem_add.py --tier pinned|fact|sot|shared` 返回退役提示，不写文件；存量 `sot` 文件留在原处，不再被读取。

## 一条信息写哪里

- 项目过程由系统写入流水；当前整体状态由项目模型维护。主会话不直接写这两部分。
- 用户确认的长期约束和纠正：在对话中定下后，由 recap 记为“决定”进入流水，再进入项目模型的最后一节并原文保留。改主意时用新的决定取代旧条目。
- 术语、接口、字段、口径等领域事实：留在原平台、助理资料或对应的正式文档中，不写进记忆。
- 政治、私聊、具名个人评价及其他不得外流的结论：只进入 sealed。

记忆是本机单用户运行数据，不随 Git 或发行包流通。需要跨用户共享时，先经人审贡献到产品文档、Skill、App 或业务权威源。

## 写入

不得直接编辑 `.memory/` 的受管文件。memory skill 只提供 sealed 的新增和更新：

```bash
python3 .claude/skills/memory/scripts/mem_add.py \
  --tier sealed --id <id> [--type user|feedback|project|reference] \
  [--source "出处"] [--gaps "仍缺什么"] \
  --summary "一句话" --body "正文"

python3 .claude/skills/memory/scripts/mem_update.py \
  --id <id> [--summary ...] [--source ...] [--body ...|--body-stdin]

python3 .claude/skills/memory/scripts/mem_lint.py
```

写入前检查编号格式、正文非空、正文不含 emoji，并按摘要查重；命中已有条目时改用更新，确属新条目加 `--force`。需要立即把本轮要点记入流水时，用 journal skill 发出请求，不自行拟写正文。

项目模型不经命令修改。确需改动时在界面的记忆区编辑正文，下一次重建以编辑后的文件为上一版。

## 读取

统一使用 memory skill 的只读入口，不裸读受管文件：

```bash
python3 .claude/skills/memory/scripts/mem_read.py show --id <id>
python3 .claude/skills/memory/scripts/mem_read.py search <词> [更多词] [--tier notes|sealed]
python3 .claude/skills/memory/scripts/mem_read.py list [--tier notes|sealed]
```

多个词须同时出现在同一条中；双引号内保持整句。原始依据用 `caroline-events query` 查流水，再按其中的引用回到会话原话。图谱、冲突、来源追踪和到期复审命令已退役。

## 证据

条目不再有置信度档位。`source` 字段只记录出处，供人核对；是否可信仍须按出处实际核验。

流水的修正只能新增条目并指向原记录；项目模型可以重写。当前状态应包含版本、时间、任务或下一步等可核对信息。
