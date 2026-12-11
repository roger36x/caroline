# 底图、流水与 curator 下线合并规划

本规划改写于 2026 年 12 月 9 日 17:41，17:50 按第 178、179 轮的决定修订，基于源码仓分支 `agy-resident-acp` 的现状。该分支工作树当前有 175 项未提交改动。本文只说明设计，尚未修改任何代码。

本版以“底图加流水”为骨架，替换此前以“事件”为骨架的版本。旧版备份在 `domains/as-example01/.backup/curator下线与事件索引-合并规划.20261209-1625.md`，修订前的版本备份为同目录的 `…20261209-1748.md`。格式样例见[工作底图与流水样稿](event-log-sample.md)（制品目录中的文件名为 `工作底图与流水-样稿.md`），本文不重复样例。

---

## 1. 目标与边界

本规划合并处理两项工作。

1. **建立底图、流水和总表。** 每个工作流有一份底图，说明现在的情况；有一份只追加的流水，记录走到了哪一步以及任务的每次变更；另有一张按需读取的总表，汇总各工作流的底图。新会话读底图了解现状，查流水了解经过，沿引用回到 Shepherd 原话。
2. **下线 curator。** 用更小的读写模块替换 `caroline/lib/curator/`，清理对应的配置、命令和外围脚本。

以下边界保持不变：

- Shepherd 是对话原文的唯一权威归档，流水不复制对话原文。
- 各工作流的 `TASKS.md` 是人可读的任务清单，`DATA_HOME/task-ledger.json` 保存任务当前状态。
- 视图只输出普通 Markdown，不引入 Obsidian 或其他外部可写同步副本。
- `_sealed` 内容不进入流水、底图、总表、外部通道或自动生成模型的输入。

---

## 2. 已定事项

以下各项均于 2026 年 12 月 9 日由用户确定，括号内是会话 `adp_0123456789abcd` 的轮次。

### 2.1 结构

| 事项 | 决定 | 已排除的做法及原因 |
|---|---|---|
| 底图分节（165） | 五节：等你决定、等你操作、各事项的进展与下一步、风险与问题、已定方案与长期约束 | 无 |
| 流水的存储（162） | 按月一个 JSONL 文件，只追加；与任务变更历史是同一份文件 | 每天另生成 Markdown：多一份需要保持一致的副本 |
| 流水的格式约定（163） | 每条带事项短名；短名固定不变，由助理在事项首次出现时起名；D1、R3 类编号跨工作流引用时写成 `<工作流>/D1`；每条带 Shepherd 引用 | 用序号标识事项：底图重写后序号会变 |
| 流水的结果词（173） | 七个：完成、决定、发现、发出、收到、提出、受阻 | “纠正”“放弃”单独成词：与“决定”重叠，查“全部决定”会漏 |
| “发出”的范围（171、173） | 只有他人已可见的对外动作才算，包括已启动但结果未回的；本地提交归入“完成” | 另设“启动”一词：与“发出”边界难分 |
| 多助理总表（172、175） | 做；按需读取，不自动注入；读全部工作流的底图，含“首要风险”文字 | 自动注入：多数会话只处理本工作流的事。只读指定名单、只取数字与时间：当前选择之外的两种做法，之后可再调整 |
| 单条记忆对象（173） | 不设；重建底图时把本次采纳的流水条目编号写进状态文件 | 让候选带状态：重建时要多产出一份采纳记录 |

### 2.2 事件层的删减（165）

| 事项 | 决定 | 原因 |
|---|---|---|
| 检索索引 | 不建，查询时直接扫描按月的 JSONL | 按本机数据量，一个月的文件只有几 MB |
| 记录类型 | 减为 3 类 | `model.rebuilt` 只用来存游标，游标放进已有状态文件即可 |
| 进行中回合的读取 | 移出本规划，单独立项 | 它读的是 Shepherd 状态，与流水无关 |
| `.curator/` 目录 | 不改名 | 改名带来迁移、兼容和回滚三段工作，没有功能收益 |
| `journal.md` | 停止生成 | 查看改用命令排版 |

### 2.3 写入与迁移

| 事项 | 决定 |
|---|---|
| 流水写入失败（165、166、173） | 任务修改照常生效；该条不写、不重试、不补写；只在后端日志留一条失败记录 |
| 界面新建任务（155） | 改经任务账本写入 |
| 存量认知候选（155） | 迁入流水 |
| 第二阶段的数据改动（155） | 迁移前先备份 |
| `sot` 读写（173） | 删除 |
| 实施顺序（173） | 先建流水与底图，再拆 curator |

### 2.4 记录形态与切换条件（178、179）

第 178 轮给出对 N1 至 N8 的建议，用户于第 179 轮采纳。

| 事项 | 决定 | 已排除的做法及原因 |
|---|---|---|
| 记录类型（N1） | `entry`、`task`、`fix` 三类；同一回合按独立结果分行，不按句子拆 | 一个回合一条摘要：同回合的决定和发出无法分别查到 |
| 取代与修正（N2） | 改主意用新“决定”加 `replaces`；原记录记错才用 `fix`；排除的做法用 `excluded` | 改主意也用 `fix`：查历史时会把改主意当成记错 |
| 认知候选（N3） | 新记录并入流水条目，停止单独提取；存量 256 条保留原文、原类别和来源迁入，不强制标结果词 | 按类别对应表统一转成结果词：会把旧建议迁成已定方案 |
| 旧 `journal.md`（N4） | 原地只读，不迁入流水 | 逐条迁入：每条是累计摘要，同一件事会重复计算 |
| 重建读入量（N5） | 200 行是每批上限；每批成功后才前移游标，有积压就继续下一批；没追平时在底图头部标明 | 每次重建只读 200 行：积压时底图长期落后而读取方不知道 |
| 底图头部（N6） | 结构化字段放进 frontmatter；生成时间和覆盖范围由程序填写，两者分开 | 无 |
| 总表命令（N7） | `caroline-events board` | 无 |
| 新旧双写（N8） | 第一阶段双写；满足三项退出条件后才停旧写入（见第二阶段） | 进入第二阶段即切换：新流水未验证时旧链路已停 |
| 长期约束（178） | 删除 `sot` 读写不变；底图第 5 节每条约束引用原决定，没有取代它的新决定时，重建不得改变其含义 | 由模型自由重写约束：已确认的约束可能被悄悄改掉 |

---

## 3. 现状核对

本节只陈述从源码仓和本机运行目录核实到的事实。除标明“本次核对”的数字外，其余沿用旧版规划的核对结果，本次没有重新逐项核对。

### 3.1 curator 的规模与调用方

`caroline/lib/curator/` 有 35 个 Python 文件、4,979 行，注册 21 个子命令。该目录之外有 57 个文件引用 `curator` 或 `.curator`，10 个文件引用 `kbkit`。运行代码实际使用的能力有 8 类：

1. **frontmatter 读写：** `project_memory.py`、`memory_store.py`、`larkbot/context.py` 调用 `curator.note` 的 `read_note` 和 `write_note`。
2. **读取与检索：** `mem_read.py` 把 `show`、`search`、`list` 等只读子命令转给 `curator`；`larkbot/context.py` 启动子进程执行 `mem_read.py search`，再用正则解析输出。
3. **写入与校验：** `memory_engine/commands.py` 调用 `curator` 的 `add`、`update`、`lint`；`memory_store._memory_edit()` 启动子进程执行 `caroline/bin/curator update --body-stdin`。
4. **索引文件：** `project_memory._reindex()` 与 `layout._reindex()` 生成 `.memory/INDEX.md`。`domains._grounding_index()` 已不读该文件。
5. **访问次数：** `memory_store._record_access()` 与 `curator show` 写 `.memory/.curator/access.json`。
6. **调度报告：** `scheduler.py` 每轮调用 `curator gc --dry-run --json` 和 `curator journal append`。
7. **状态目录：** `layout.state_dir()` 指向 `.memory/.curator/`，`agents_status.py` 与 `memory_inputs.py` 从中读取状态。
8. **安装与发布：** `caroline/bin/caroline`、`caroline/bin/curator`、`desk_launcher.py`、`scripts/check_engine_copies.py`、`scripts/dev/release.sh`。

没有调用方的子命令与模块：`subkb`、`promote`、`rm`、`compact`、`temp`、`reconcile`、`suggest`、`doctor`、`commitgate`、`authority`、`conflicts`、`trace`，以及图谱相关的 `graph_cmd.py`、`graphdata.py`、`graphmetrics.py`（共 1,140 行）。

### 3.2 底图的现状（本次核对）

- 底图即 `.memory/<工作流>/notes/rollup-current.md`，由 `memory_engine/project_memory.py`（1,279 行）经 Pi 调用模型整篇重写。
- 正文固定四个二级标题：项目概况、已定方案、长期约束、待确认问题（`HEADINGS`），上限 2,500 字符（`BODY_CHAR_LIMIT`）。
- 输入包括上一版底图、新增的 `journal.md` 行、任务备忘、认知候选，以及经 `_sot_judgments()` 读入的 `sot` 条目。
- 本机有 4 个工作流目录：`as-example01`、`as-example02`、`as-example03`、`as-example04`。前三个有底图，`as-example04` 没有。

### 3.3 流水与认知候选的现状（本次核对）

- 回合结束并空闲 120 秒（`CAROLINE_RECAP_IDLE_S`）后，`engine_adapters/recap.py` 生成一段摘要。`_recap_journal()` 把它追加到 `.memory/<工作流>/journal/journal.md`，`_recap_project_event()` 把认知候选写进 `task-ledger.json` 的 `memory_candidates`。
- 现有 `journal.md` 每条是对整个会话的累计摘要，同一件事在多条里重复出现；时间是摘要生成的时间。
- `task_ledger.store_memory_candidates()` 在候选超过 256 条时按 `updated` 只保留最新的 256 条。**候选池已写满：** 当前 256 条，其中 `as-example01` 248 条、`as-example02` 8 条。当天 16 时前后还有 3 条属于 `as-example03`，现已不在池中，与截断规则相符。
- 256 条按类别为：`decision` 57、`open_question` 48、`context` 46、`lesson` 42、`rejection` 30、`pinned_candidate` 22、`constraint` 11。`confirmed` 字段没有写入方。
- 每次重建底图时，`project_memory.py` 只把前 64 条候选（`mc[:64]`）拼进提示词。
- `project_memory._journal_since()` 靠匹配 `HH:MM ` 开头的行和最多 5,000 条行哈希识别新增流水。`journal.compact()` 会把超过 7 天的日段替换为占位文字并丢弃原文，目前只有手工脚本调用它。

### 3.4 任务变更的现状

- `task_ledger.apply()` 处理 `caroline-task` 和 recap 投影的写入。界面新建任务（`task/api.py` 的 `add`）直接调用 `tasks.add_task()`，不经过账本；界面修改和删除经 `task_ledger.ui_override()`。
- 账本只保存当前状态。任务删除时，对应键值直接移除，没有历史。
- 本机账本当前有 60 条任务、16 条写入回执（本次核对）。

### 3.5 拦截规则的现状

`memory_engine/gate.py` 与 6 处宿主钩子（`mem_gate_hook.py`、`kn_read_hook.py`、`claude_bash_gate.py`、`codex_gate.py`、`cursor_gate.py`、`pi_gate.ts`）承担三类规则（此为盘点时的状态；`cursor_gate.py` 已于 2026-12-09 删除，见第 8 节限制 14）：

1. **记忆写入拦截：** 阻止直接编辑 `_sealed`、`<工作流>/sot`、已退役的 `knowledge/`，以及在受管会话中直接写 `<工作流>/journal`。
2. **归档回读拦截：** 拒绝读取 `live-request-context-*.txt`，拦截超过 32,768 字节的适配器归档整份读取。
3. **笔记直接读取拦截：** 向上查找 `ontology.yaml` 判断是否为 curator 实例，引导改用 `curator show`。

阻止 `_sealed` 外泄的机制在使用方：`larkbot/context.py` 的白名单 `TIERS = ("sot", "notes")` 和路径校验，`larkbot/redline.py` 的出站检查，以及 `project_memory._read_material()` 拒绝读取 `_sealed`。

---

## 4. 目标结构

### 4.1 各部分的分工

| 部分 | 路径 | 写法 | 回答的问题 |
|---|---|---|---|
| 对话原文 | `DATA_HOME/shepherd/archive/<会话>/history.sqlite3` | 只追加，保持现状 | 当时原话是什么 |
| 任务当前状态 | `domains/<工作流>/TASKS.md`、`DATA_HOME/task-ledger.json` | 原地更新，保持现状 | 任务现在是什么状态 |
| 流水（新增） | `DATA_HOME/events/events-YYYY-MM.jsonl` | 只追加 | 走到了哪一步，任务怎么变过 |
| 底图 | `.memory/<工作流>/notes/rollup-current.md` | 整篇重写 | 现在是什么情况 |
| 总表（新增） | 不落盘，执行命令时生成 | 每次读取时生成 | 各工作流有什么事在等 |
| `_sealed` | `.memory/_sealed/` | 经命令写入，保持现状 | 仅限本机的敏感内容和禁止事项 |

任务变更在任务修改或删除后无法从别处推出，所以流水中的任务变更行是任务历史的唯一来源。流水条目是对 Shepherd 原话的提取，原话仍以 Shepherd 为准。

### 4.2 流水的记录格式

流水文件权限为 `0600`，写入时加文件锁并以追加模式打开。每行一条 UTF-8 的 JSON 记录，写入后不修改。记录分 3 类，用 `type` 区分：

| `type` | 含义 | 写入方 |
|---|---|---|
| `entry` | 流水条目，一件有结果的事 | 回合结束后的 recap |
| `task` | 一次任务变更 | 任务账本 |
| `fix` | 对某一行的修正 | 修正命令 |

**流水条目：**

```json
{"v":1,"id":"ev_01J...","type":"entry","ts":"2026-12-09T12:04:10+08:00","workflow":"as-example01","kind":"决定","topic":"pi-agy","text":"恢复 agy 常驻进程与用时上报","ref":"adp_0123456789abcd#121","replaces":"ev_01H...","receipt":"recap-<hash>-2"}
```

- `kind` 限于七个结果词。迁移行（`migrated: true`）可以没有 `kind`。
- 同一回合有几个独立结果就写几行，例如决定一件事并发出另一件事是两行；一个结果不按句子拆成多行。
- `topic` 是事项短名，与底图第 3 节的事项对应。
- `ref` 是 Shepherd 引用（会话号加轮次）。
- `replaces` 可选，指向被本条取代的那一行，对应原来的“纠正”。它表示改了主意：昨天选 A、今天改选 B。原记录本身记错（选的是 B 却记成 A）不用它，用 `fix`。
- `excluded` 可选，值为 `true` 时表示本条是一项被排除的做法，对应原来的“放弃”。
- `ts` 取回合结束的时间（recap 快照中已有 `completed_at`），不取摘要生成的时间。同一回合的多条共用一个时间。

**任务变更：**

```json
{"v":1,"id":"ev_01J...","type":"task","ts":"2026-12-09T16:10:22+08:00","workflow":"as-example01","task_id":"t-9f2a","intent":"complete","revision":12,"actor":"user","before":{"state":"doing"},"after":{"state":"done"},"receipt":"task-as-example01-t-9f2a-rev12"}
```

- `intent` 区分创建、认领、进展、受阻、释放、完成、界面修改和删除。
- `before` 与 `after` 只记有变化的字段。删除时 `before` 记最后已知的标题和状态。

**修正：**

```json
{"v":1,"id":"ev_01J...","type":"fix","ts":"...","workflow":"as-example01","target":"ev_01H...","text":"原行的时间应为 10:40","receipt":"fix-<hash>"}
```

`fix` 只用于原记录与事实不符的情况。查询时，被修正的行与修正行一并返回。

### 4.3 写入路径、去重与失败处理

1. **流水条目：** recap 的提示改为让模型按“结果词、事项短名、一句话”逐条输出本回合有结果的事，没有结果的回合不输出。`engine_adapters/recap.py` 在原有的取消锁内逐条追加。现有“摘要一段加认知候选”的输出在第二阶段满足退出条件后停用，此后不再单独提取认知候选。
2. **任务变更：** `task_ledger.apply()` 与 `task_ledger.ui_override()` 在账本写入成功后、释放 `.transaction` 锁之前追加一行。界面新建任务改为经 `task_ledger.apply()` 的 `create` 写入，新建也有 `revision`。
3. **去重：** 每行带幂等键 `receipt`。流水条目用 `recap-<回合哈希>-<序号>`，任务变更用 `task-<工作流>-<任务号>-rev<版本号>`。键不含时间戳。写入前在当月文件中查找同一键，已存在则跳过。
4. **失败处理：** 追加失败时，任务修改和 recap 的其余流程照常完成，该行不写、不重试、不补写。失败记录写到后端日志，含幂等键、工作流和错误原因；失败记录不写在 `DATA_HOME/events/` 内，因为该目录本身可能就是故障点。
5. **缺行的发现：** 账本的 `revision` 连续递增，`caroline-events trace` 发现版本号断档时在结果中标出缺了哪几版。

### 4.4 底图的结构与重建

底图正文改为五节，标题固定、顺序固定：

1. **等你决定：** 表格，列为编号、事项、选项、我的倾向、不定的后果。
2. **等你操作：** 表格，列为事项、需要的动作、关联任务。
3. **各事项的进展与下一步：** 每个事项一段，标题带事项短名和状态，下列进展、下一步、未验证。
4. **风险与问题：** 表格，列为编号、类型、内容、影响、下一步、状态。
5. **已定方案与长期约束：** 沿用现有两节的内容，已定方案须写明排除的做法和原因。

frontmatter 增加四个字段，总表直接读取，不解析正文：

| 字段 | 含义 | 填写方 |
|---|---|---|
| 生成时间 | 本版底图何时生成 | 程序 |
| 覆盖到 | 读到流水的哪一行及该行的时间、账本多少条任务 | 程序 |
| 是否追平 | 游标之后是否还有未读入的流水行，以及剩余行数 | 程序 |
| 总体状态 | 正常、需关注、受阻 | 模型 |

“生成时间”晚不代表内容新：读取方判断底图是否过时，看的是“覆盖到”和“是否追平”。

重建流程的改动：

- **输入：** 上一版底图、游标之后的流水行（`entry` 与 `task`）、任务账本当前状态。不再读 `journal.md`、认知候选池和 `sot`。
- **游标：** 上次读到的流水行编号存入现有的 `.memory/.curator/project-memory/engine-state.json`，不再用行哈希比对。
- **分批读入：** 每批最多读入游标之后最早的 200 行。一批生成并通过校验后，游标才前移到该批最后一行；还有积压就以刚生成的底图为上一版，继续下一批。某一批失败时停在上一批的结果，游标不动，“是否追平”记为否。200 是初值，实施时按提示词长度实测调整。这一条用来替代现有的 256 条池上限和 64 条截断。
- **长期约束的保持：** 第 5 节每条约束后带它所依据的流水行编号。重建后由程序比对：上一版中带编号的约束，若本批输入里没有 `replaces` 指向该编号的新“决定”，新版必须原文保留，否则本批判为校验失败。切换前已有的约束没有对应的流水行，首次切换时沿用原文并标注“来源：旧底图”，同样受原文保留的约束。
- **迁移行的用法：** `migrated: true` 且没有 `kind` 的行作为“未确认的旧候选”读入，可以进入第 1 节或第 3 节的“未验证”，不得直接写进第 5 节。
- **采纳记录：** 每次重建后，把本次写进底图的流水条目编号写入状态文件，用来回答“某个决定进没进底图”。
- **生成校验：** 现有校验改为检查五个标题、四个 frontmatter 字段和长期约束的保持。2,500 字符上限是否够五节使用，需在第二阶段用本工作流的真实内容实测后确定。

### 4.5 查询命令

新增 `caroline/bin/caroline-events`，调用方不需要预先知道会话号。查询直接扫描按月的 JSONL，不建索引，不调用模型。

- `caroline-events query [--date YYYY-MM-DD | --since ISO|7d] [--until ISO] [--workflow <工作流>] [--topic <短名>] [--kind <结果词>] [--legacy-kind <原类别>] [--task <任务号>] [--q <关键词>] [--json]`：按条件返回流水。默认按“时间、结果词、内容”排版，事项短名和引用默认隐藏；`--json` 返回原始记录。`--q` 复用 `caroline/lib/search_terms.py` 的分词规则。
- `caroline-events trace --task <任务号> [--workflow <工作流>] [--json]`：按时间返回一个任务的全部变更，任务删除后仍可查；同时报告版本号断档。
- `caroline-events board [--json]`：生成多助理总表。
- `caroline-events fix --target <行编号> --text "…"`：追加一条修正。

需要原话时，调用方沿 `ref` 使用已有的 `shepherd retrieve around`、`read` 或 `verify`。

### 4.6 存量数据的迁移

第二阶段开始前，先备份 `task-ledger.json` 和各工作流的 `journal.md`，备份路径写进迁移输出。

- **认知候选：** 256 条全部写成 `entry` 行，原文不改，保留原 `workflow`、`session` 和 `receipts`，另带 `migrated: true` 和原类别 `legacy_kind`。`ts` 取候选的 `updated`。`topic` 留空，因为候选没有事项信息。原 `receipts` 是哈希，不能还原出轮次，所以迁移行的 `ref` 只有会话号。
- **结果词：** 迁移不调用模型，也没有人逐条确认，且候选的 `confirmed` 字段没有写入方，所以迁移行一律不写 `kind`。按结果词查询时不返回这些行，按 `--legacy-kind` 或关键词可以查到。日后确认某条属实，另写一条带 `replaces` 的新“决定”，不改迁移行。
- **旧 `journal.md`：** 文件留在原处，不再写入，也不迁入流水，因为其中每条都是累计摘要，逐条迁入会重复。
- **`sot` 目录：** 文件留在原处，不删除、不迁移。本机没有该目录。

### 4.7 多助理总表

`caroline-events board` 读取 `.memory/` 下全部工作流的底图，每个工作流输出一行：

| 列 | 来源 |
|---|---|
| 工作流 | 目录名 |
| 总体状态、生成时间、覆盖到、是否追平 | frontmatter |
| 等你决定、等你操作 | 第 1、2 节表格的行数 |
| 首要风险 | 第 4 节表格第一行的“内容”列 |

- 生成过程是固定的格式提取，不调用模型。
- 没有底图的工作流显示“无底图”；底图仍是旧四节结构的，显示“旧结构”并只给更新时间。
- 命令只读 `notes/rollup-current.md`，不读 `_sealed`。
- 总表不自动注入会话，只在执行命令时输出。

选择“读全部”的后果：其他工作流底图中的“首要风险”文字会进入执行命令的会话，之后可能被写进该会话的流水或转给别的会话。日后如有工作流涉及对具名个人或组织的判断，需要改为只取数字与时间，或为该工作流加“不进总表”标记。

---

## 5. curator 的替代与清理

### 5.1 替代模块

在 `caroline/lib/memory_engine/` 内实现 3 个模块，替换实际被调用的 curator 功能。不包含 `ontology.yaml` 与 `rules.yaml` 解析、实体图谱、置信度推导、分代清理和 `sot` 读写。

1. **`frontmatter.py`：** 替换 `curator.note`，提供 `read_note`、`dump_note`、`write_note`，保留稳定的字段顺序和临时文件原子替换。
2. **`store.py`：** 替换 `show`、`list`、`search` 和按编号查找。直接扫描 `.memory/<工作流>/notes` 与 `_sealed`，不依赖 `INDEX.md` 或 `ontology.yaml`。检索复用 `search_terms.py`。输出格式与原 `curator search` 兼容，供 `mem_read.py` 使用；`larkbot/context.py` 改为同进程调用。
3. **`commands.py` 重写：** 去掉 `run_curator()`，直接调用上述两个模块。保留编号格式校验、正文非空校验、emoji 拦截、写前重复检查，以及 `_sealed` 条目固定写入 `.memory/_sealed/<编号>.md`。写入命令只接受 `--tier sealed`；`pinned` 与 `fact` 两档随 `sot` 一起删除，传入时返回明确的退役提示。`memory_store._memory_edit()` 改为同进程调用。

### 5.2 引用的处置

| 范围 | 处置 |
|---|---|
| `caroline/lib/curator/`（35 个文件） | 第四阶段整体删除 |
| `caroline/bin/curator`、`caroline/bin/caroline`、`desk_launcher.py` | 删除入口和安装条目；`caroline prepare` 清理旧软链 |
| `memory_engine/seeds/` | 删除；`layout.ensure_instance()` 只确保 `.memory` 根目录存在 |
| `memory_engine/layout.py` | `state_dir()` 仍指向 `.memory/.curator/`，改为自行拼接路径，不再调用 `curator.state.resolve_dir()`；删除 `_reindex()` 和配置替换逻辑 |
| `memory_engine/scheduler.py` | 保留 `project_memory.refresh(host)` 和运行状态写入；删除 `curator gc --dry-run` 与 `curator journal append` |
| `memory_engine/project_memory.py` | 删除 `_sot_judgments()` 和 `_journal_since()`；改接 `frontmatter.py` |
| `memory_engine/journal.py` | 停止写 `journal.md`；删除 `compact()` 与对应的手工脚本 |
| `agents_status.py`、`memory_inputs.py` | 路径不变；状态汇总中去掉 `sot_nominations` |
| `domains.py` | 删除未调用的 `_cap_index_desc`、`_slim_index_rows` 并更新注释 |
| `memory_store.py` | 改接 `frontmatter.py` 与 `commands.update`；删除 `_record_access()` |
| `larkbot/context.py` | 改为同进程调用 `store.py`；白名单改为 `TIERS = ("notes",)`，保留 `_sealed` 路径校验 |
| `.claude/skills/memory/scripts/` | `mem_read.py` 只保留 `show`、`search`、`list`，其余返回退役提示；`mem_add.py` 去掉 `pinned`、`fact` 两档 |
| `gate.py` 与 6 处宿主钩子 | 保留写入拦截与归档回读拦截；删除依赖 `ontology.yaml` 的笔记直接读取拦截；把 `kn_read_hook.py` 中的归档回读拦截移到 `.claude/skills/memory/scripts/`，再删除 `.claude/skills/knowledge/` |
| `prompt_locale.py`、文档与脚本 | 更新 `prompt_locale.py`、`common/doc-authority.md`、`common/memory-convention.md`、`common/journal-template.md`、`caroline-docs/glossary.md`、`caroline-docs/en/glossary.md`、`docs/knowledge-memory-management.md`、`scripts/check_engine_copies.py`、`scripts/dev/release.sh`；删除 `common/sot-schema.md` 与 `scripts/graph_candidates.py` |
| `caroline/tests/test_curator_cli.py` 等 13 个测试文件 | 删除纯 curator 测试；补流水写入、查询、底图重建、替代模块和四宿主拦截的测试 |

---

## 6. 分阶段实施与验收

**前置条件：** 工作树现有 175 项未提交改动，来自多个会话。开始前先按主题拆分提交，盘点时须覆盖全部改动、暂存区和相关会话。

四个阶段按顺序独立提交，每个阶段完成后系统都能正常运行。

### 第一阶段：流水写入与查询

只新增模块和写入点，不改底图的重建逻辑。本阶段 recap 同时写新流水和旧的 `journal.md`、候选池，旧链路不受影响。

- **内容：** 新增 `caroline/lib/event_store/`（按月追加写入、扫描查询、任务轨迹、排版）和 `caroline/bin/caroline-events` 的 `query`、`trace`、`fix`。把写入接进 `task_ledger.apply()`、`task_ledger.ui_override()` 和 `engine_adapters/recap.py`。`task/api.py` 的 `add` 改经账本。修改 recap 提示，使其逐条输出流水条目。
- **验收：**
  1. 对同一任务依次创建、更新进展、在界面改状态、删除，`caroline-events trace --task <任务号>` 按时间返回 4 行，版本号连续。
  2. 完成一个含决定的真实回合后，`caroline-events query --kind 决定 --date <当天>` 返回该条，`ref` 经 `shepherd retrieve verify` 核对有效。
  3. 用相同 `receipt` 重复写入，文件中只有一行。
  4. 把 `DATA_HOME/events/` 设为不可写后执行 `caroline-task`，任务修改成功，后端日志中有一条含幂等键的失败记录，目录内没有新增文件。
  5. 人为删去一行任务变更后，`trace` 报告对应版本号缺失。

### 第二阶段：底图切换到流水

- **停旧写入的退出条件：** 以下三项都在当前运行版本上验证通过后，才停止写 `journal.md` 和候选池；未通过时保持双写。
  1. 新流水中的条目能沿 `ref` 查回 Shepherd 原话（第一阶段验收第 2 条）。
  2. 只用新流水和任务账本能重建出通过校验的五节底图（本阶段验收第 2 条）。
  3. 流水写入失败时后端日志有记录（第一阶段验收第 4 条）。
- **内容：** 备份并迁移 256 条候选（4.6）。`project_memory.py` 改为五节结构、按游标分批读流水、写采纳记录，去掉 `sot`、`journal.md` 和候选池输入。退出条件满足后停止写 `journal.md` 和候选池。`scheduler.py` 去掉两处 curator 调用。新增 `caroline-events board`。
- **验收：**
  1. 迁移后流水中 `migrated: true` 的行数等于迁移前候选数，各 `legacy_kind` 的条数与迁移前各类别一致，这些行都没有 `kind`；备份文件存在且可读。
  2. 重建本工作流的底图，正文有且只有五个标题，frontmatter 四个字段齐全，状态文件中有本次采纳的条目编号。
  3. 新增超过 200 行流水后重建一次，分两批读完，没有行被跳过，“是否追平”为是；让第二批失败时，游标停在第一批末尾，“是否追平”为否。
  6. 上一版带编号的一条长期约束，在输入中没有取代它的“决定”时，重建后原文不变；加入一条 `replaces` 指向它的“决定”后，重建后该约束按新决定更新。
  4. `caroline-events board` 对本机 4 个工作流各输出一行，其中 `as-example04` 显示“无底图”；在 `_sealed` 下放一个测试文件，其内容不出现在输出中。
  5. 执行一次完整的 `scheduler.tick()`，不调用任何 `curator` 命令，`/workbench/agents-status` 返回正常。
- **回滚：** 还原提交，再从备份恢复 `task-ledger.json`。已追加的流水行留在原处，旧版程序不读它们。

### 第三阶段：替代模块上线

- **内容：** 新增 `frontmatter.py`、`store.py`，重写 `commands.py`。把 `project_memory.py`、`memory_store.py`、`larkbot/context.py` 和 `.claude/skills/memory/scripts/` 切到新模块。清理 `domains.py`。
- **验收：**
  1. 在测试环境中禁止导入 `curator` 后，底图生成、界面记忆读取与编辑、`mem_read.py`、`mem_add.py`、`mem_update.py`、`mem_lint.py` 和 `larkbot/context.py` 的自动化测试全部通过。
  2. 界面编辑 `_sealed` 仍被拒绝；`larkbot/context.py` 与 `project_memory.py` 读不到 `_sealed` 下的测试文件。
  3. `mem_add.py --tier pinned` 与 `--tier fact` 返回退役提示，不写入文件。
- **回滚：** 还原提交。

### 第四阶段：删除 curator

- **内容：** 按 5.2 删除 `caroline/lib/curator/`、`caroline/bin/curator`、`kbkit` 链接、Windows 启动器中的条目、`memory_engine/seeds/`、`scripts/graph_candidates.py` 和纯 curator 测试。收敛 6 处宿主钩子。更新提示文案、发布脚本和文档。`.memory/.curator/` 目录不改名。
- **验收：**
  1. 全仓运行代码中没有对 `curator` 模块或 `kbkit` 的引用。状态目录路径 `.curator` 和文档中的历史说明除外。
  2. 写入拦截（直接改 `_sealed`、受管会话直接写 `journal`）和归档回读拦截（`live-request-context-*.txt`、超过 32,768 字节的归档）的测试在 Claude、Codex、Pi 三个宿主下通过。（原文含 Cursor；该引擎已于 2026-08-05 退役，见第 8 节限制 14。）
  3. `caroline prepare`、Windows 打包验证脚本和全量测试通过。
- **回滚：** 还原提交。

以上验收中，自动化测试只证明给定条件下通过。第一、二阶段的第 2 条和第二阶段的第 4 条须在当前运行版本上实际执行，这需要同步和重启后端，执行前须得到用户同意。

---

## 7. 限制与待定事项

### 7.1 已知限制

1. **绕过接口直接编辑 `TASKS.md`：** 流水记不到这类变更。本规划不引入文件监听。
2. **进行中的回合：** 流水只在回合结束、recap 完成后才有记录。读取进行中的回合已移出本规划。
3. **按意思查找：** `--q` 只做关键词匹配，“有没有讨论过类似的问题”这类查询做不到。
4. **底图不是实时状态：** 底图定时重写，可能落后于最近几轮，读取方须看更新时间和依据范围。
5. **用户确认的约束不再有单独存放处：** 删除 `sot` 后，长期约束只存在于底图第 5 节。它靠 4.4 的“长期约束的保持”校验防止被重写改掉；该校验比对的是原文，模型换一种说法也会被判失败并保留上一版。
6. **其他机器的存量数据：** 本机没有 `sot`、图谱或 `_sealed` 文件。本机核对不能代替其他安装环境的盘点。
7. **跨月去重：** 去重只查当月文件。月末写入、月初重放的同一键会各写一行。
8. **流水体积：** 按月文件没有归档策略。按本机数据量暂不需要，文件明显变大后再定。

### 7.2 改写时补充的细节

N1 至 N8 已于第 178、179 轮定下，结果见 2.4 节。其中 N3、N5、N8 与改写时的写法不同，正文已按决定修改。

本次修订中有三处是我按决定推出的具体写法，决定本身没有说到这一层：

| 编号 | 内容 | 位置 |
|---|---|---|
| M1 | 迁移行一律不写 `kind`。决定是“不能确认的不标”，而迁移过程无法逐条确认，所以全部不标 | 4.6 |
| M2 | 长期约束的保持用原文比对来校验，带流水行编号；旧约束标“来源：旧底图” | 4.4 |
| M3 | 一次重建内连续分批直到追平，没有设批数上限 | 4.4 |

### 7.3 尚未核实

1. 用户在 120 秒空闲期内发出新消息时，被取消的 recap 之后是否补做。不补做的话，那一回合不会有流水条目。
2. 后端日志的具体文件和日志器名称。4.3 的失败记录写到哪一个，实施第一阶段时确定。
3. 五节结构的底图在 2,500 字符内是否放得下。
4. 不同引擎的 recap 是否都能稳定按七个结果词逐条输出。recap 复用会话当时的模型，各模型的遵从程度没有测过。
5. 一次重建连续分批时每批调用一次模型。积压很多时单次重建的耗时和费用没有估算，是否需要批数上限待实测。
6. 事项短名由助理起名并沿用。跨会话时新会话如何得知已有短名，目前的设想是从底图第 3 节读取，没有验证。

### 7.4 与本规划无关的待定事项

- D6：提示文件审阅从哪一份开始，任务 dfda 在等。

---

## 8. 实施记录

本节记录实施中与正文不同或正文没有说到的做法，核对时间为 2026 年 12 月 9 日。正文各节保持撰写时的原样。

### 8.1 进度

- **第一阶段：** 已在运行版本上线。验收第 1、2、3、5 条通过；第 4 条只有自动化测试，没有在运行版本上做故障注入，因为注入期间其他会话的流水行会丢失且不补写。
- **第二阶段：** 代码为 `75d55a6`，12 月 9 日 21:44 在运行版本上线，22:24 停止写 `journal.md` 和候选池。
  - **迁移：** 39 条候选全部写入流水，各类别条数与迁移前一致，迁移行都没有结果词；重复执行没有多写。备份在 `data/backups/event-log-migration-20261209-221919`。
  - **在运行版本上通过的验收：** 第 1、2、4、5 条。本工作流重建后为六节，旧底图的 9 条约束逐字保留；总表对本机 3 个工作流各输出一行，`_sealed` 下的测试内容没有出现；`tick()` 没有调用 curator，状态接口返回 200。
  - **在本机数据副本上通过的验收：** 第 3、6 条，使用运行目录的代码和实际的模型通道。追加 205 行后一次重建分两批读完并追平；让第二批失败时，游标停在第 200 行，总表显示“否，剩 5 行”；加入带 `replaces` 的“决定”后，对应约束按新决定更新，其余不变。这两条要向流水写构造数据，因此没有在真实流水上执行。
  - **退出条件：** 第 1、2 项在运行版本上通过。第 3 项用运行目录的代码对临时只读目录注入，失败行写到标准错误；后端的标准错误指向 `/tmp/caroline-web.log`。没有在运行中的后端进程内注入。

- **第三阶段：** 代码为 `e637086`，12 月 9 日 22:47 在运行版本上线。
  - **内容：** 新增 `memory_engine/frontmatter.py`、`store.py`，重写 `commands.py`；`project_memory.py`、`memory_store.py`、`larkbot/context.py` 和 `.claude/skills/memory/scripts/` 已切到新模块；`domains.py` 删除 `_cap_index_desc`、`_slim_index_rows`；recap 提示不再要求输出认知候选。
  - **验收第 1 条：** `test_no_curator.py` 在子进程中经 `sitecustomize` 禁止导入 curator，重跑底图生成、界面记忆读取与编辑、memory 技能脚本和 `larkbot/context.py` 的 8 个测试文件，全部通过。
  - **验收第 2、3 条：** 自动化测试通过。界面编辑 `_sealed` 被拒绝且文件不变；`larkbot/context.py` 与 `project_memory.py` 读不到 `_sealed` 下的测试文件；`mem_add.py --tier pinned|fact|sot` 与 `--scope area` 返回退役提示，退出码 2，数据目录下没有新增文件。
  - **全量测试：** 在两个临时工作树中分别运行未改动的 `76662d8` 和加上本阶段改动的代码，失败的 20 个文件、43 个用例完全相同，均与本阶段无关。
  - **在运行版本上的核对（12 月 9 日 23:12）：** 用运行目录的脚本和后端接口执行。`mem_read.py` 的 `show`、`search`、`list` 与 `mem_lint.py` 输出正常；后端的记忆读取接口返回项目模型，界面编辑接口对 `notes` 下的项目模型写入成功、对 `_sealed` 返回 422 且文件不变；临时写入一条 `_sealed` 条目后，飞书上下文、项目记忆接口和总表都读不到它，条目已删除；`mem_add.py --tier pinned|fact` 返回退役提示，记忆目录的文件摘要前后一致。重启后底图在 22:50 重建成功，`INDEX.md` 的修改时间停在 22:20。

- **第四阶段：** 已提交为 `0a0e6ca`，2026-12-09 23:40 同步运行目录并重启（后端 pid 6541），在运行版本上核对通过。
  - **运行版本核对：** 运行目录与源码一致，`curator` 目录、命令入口、`seeds/` 和 `knowledge` 技能均不存在，`~/.local/bin` 下没有 `curator`、`kbkit`。在一个 Claude 受管会话里实际触发：直接写 `_sealed` 被拒；向 `journal.md` 追加被拒；用 Read 和 `cat` 读 `live-request-context-*.txt` 被拒；用 Read 和 `cat` 整份读 `adapter/*/tool-results/` 下 40,000 字节的文件被拒，带区间或 6 字节的读取放行；读 `notes/rollup-current.md` 放行。`mem_read.py list|search`、`mem_lint.py` 输出正常，`--tier fact` 返回退役提示。状态接口返回 200，不含 `sot_nominations`。重启后 23:42 的底图重建成功，六节结构，总表显示已追平。
  - **运行版本未核对：** Codex、Pi 两个宿主的拦截没有在真实会话中触发，依据仍是自动化测试。
  - **删除：** `caroline/lib/curator/`（47 个文件）、`caroline/bin/curator`、`memory_engine/seeds/`、`scripts/graph_candidates.py`、`common/sot-schema.md`、`.claude/skills/knowledge/`、`mem_migrate.py`、`journal_compact.py`、`test_curator_cli.py`、`test_no_curator.py` 及其支撑目录。
  - **修改：** `layout.py` 自行拼接状态目录路径，`ensure_instance()` 只确保根目录存在，旧布局迁移不再替换 `ontology.yaml`、不再重建索引；`caroline prepare` 与 Windows 启动器不再安装 `curator`、`kbkit`，并清理旧版本装下的同名入口；`agents_status.py` 去掉 `sot_nominations` 和 `.kbkit` 回落；拦截文案不再指向 `--tier fact` 和 `curator show`（8.3 第 8 条已解决）。
  - **验收第 1 条：** `test_curator_removed.py` 8 项通过。运行代码中没有导入、模块路径、命令调用或安装条目；`curator` 不可导入时 `memory_engine` 及其调用方照常加载。保留的只有状态目录路径 `.curator`、清理旧入口的两处，以及注释中的历史说明。
  - **验收第 2 条：** `test_host_gates.py` 34 项通过，对 Claude、Codex、Cursor、Pi 逐一核对：直接改 `_sealed` 被拒；受管会话直接写 journal 被拒，非受管环境放行；读 `live-request-context-*.txt` 被拒；整份读回 40,000 字节的归档被拒，带区间或小于上限的读取放行；读 `notes` 下的笔记放行。Pi 的规则用 node 加载 `pi_gate.ts` 后调用。
  - **验收第 3 条：** 全量测试与未改动的 `2dd86e4` 对比，失败的 19 个文件、41 个用例都在基线的失败集合内。Windows 打包验证脚本要求 Windows 主机，本机返回 `Windows runner required`，没有执行。`caroline prepare` 没有在真实的用户目录上执行，清理旧入口的一段在临时目录中测试通过。


### 8.2 与正文不同的做法

| 编号 | 正文 | 实际做法 | 原因 |
|---|---|---|---|
| I1 | 底图五节（4.4） | 六节，在五节之前保留“项目概况” | 界面右侧的记忆区只显示这一节，会话开头注入的项目正文靠它说明背景 |
| I2 | 2,500 字符上限是否够用待实测（4.4） | 上限改为 4,000 | 本工作流首次切换后为 2,337 字符，增加一条约束后为 2,541 字符 |
| I3 | 连续分批不设批数上限（M3） | 一次重建最多连续 10 批，余下留给下一轮 | 每批调用一次模型，避免积压很多时单次重建无限延长；`caught_up` 如实记为否 |
| I4 | 游标只记行编号（4.4） | 另记游标前 5 秒内已读过的行编号 | 行编号在取得写锁之前生成，两个进程的写入顺序可能与编号顺序相反，只比较编号会跳过晚到的行 |
| I5 | 只有 `replaces` 能放开一条约束（4.4） | 指向该行的 `fix` 也可以 | 原记录本身记错时用的是 `fix`，不放开就无法改正 |
| I6 | 退出条件满足后停止写旧链路（第二阶段） | 用 `caroline-events legacy-writes --off` 放标记文件来停写 | 停写不需要改代码和重启，可以在运行版本验证通过后立即执行，也可以恢复 |
| I7 | `tick()` 不调用任何 curator 命令（第二阶段验收 5） | 调度器已不调用；`project_memory` 落盘后仍调用 `curator reindex` | `mem_read.py` 在第三阶段替换前仍可能依赖索引 |
| I8 | `store.py` 替换 `show`、`list`、`search`，输出格式与原命令兼容（5.1） | `search` 的输出逐字兼容；`list` 的方括号内只剩层名；`show` 只输出路径行与笔记原文，不再附反向引用、就近覆盖、访问次数和新鲜度 | 置信度、访问计数和新鲜度随 curator 下线，没有数据来源 |
| I9 | `commands.update` 供界面编辑调用（5.2） | `update` 只改 `_sealed` 条目，对项目模型的编号返回拒绝；界面编辑改用 `commands.replace_body`，按路径替换正文 | 主会话不应经命令改写项目模型；界面按路径定位，不需要按编号查找 |
| I10 | `mem_lint.py` 的去留正文没有说到 | 保留，改为只校验 `_sealed`：frontmatter、编号与文件名一致、编号唯一、摘要与正文非空、正文不含 emoji | 验收第 1 条要求它在禁止导入 curator 时仍通过；表达黑名单依赖 `rules.yaml`，不再保留 |
| I11 | `larkbot/context.py` 白名单改为 `("notes",)`（5.2） | 同时去掉“领域事实”一段；声明里的 knowledge 开关和 `/knowledge` 命令仍被接受，但不产出内容 | 该段只取 `sot` 中的 `kind=fact`，`sot` 不再读取后恒为空 |
| I12 | `project_memory` 落盘后调用 `curator reindex`（I7） | 第三阶段已移除，`INDEX.md` 不再更新 | 读取不再依赖索引 |
| I13 | `common/memory-convention.md` 等文档在第四阶段更新（5.2） | `common/memory-convention.md`、`common/knowledge-convention.md`、`caroline-docs/knowledge-memory.md` 已在第三阶段改写 | 这些文档给出的 `--tier pinned`、`--tier fact` 和 `graph` 命令在第三阶段后已不可用 |
| I14 | `journal.py` 停止写 `journal.md`（5.2） | 删除 `compact()`、积压识别和 `journal_compact.py`；`append()` 保留，仅在 `legacy-writes --on` 或非受管的维护环境中被调用 | 第二阶段上线不到一天，保留恢复 `journal.md` 写入的回滚办法 |
| I15 | 收敛 6 处宿主钩子（第四阶段） | `kn_read_hook.py` 的归档回读拦截移到 `memory/scripts/archive_read_hook.py`，`.claude/settings.json` 同步改指；笔记直接读取拦截在四个宿主中全部删除 | 与 5.2 一致，这里记下新文件名 |
| I16 | 四个宿主都有写入拦截与归档回读拦截（验收 2） | 实施前 `pi_gate.ts` 没有受管会话写 journal 的拦截，也没有归档回读拦截；`cursor_gate.py` 没有受管会话写 journal 的拦截。本阶段补上 | 不补则验收第 2 条在 Pi 和 Cursor 下不成立 |
| I17 | 正文没有说到 | 删除钩子中按命令名匹配旧内核流水追加命令的规则 | 该命令已不存在；经 shell 直接写 journal 文件仍由路径规则拦截 |
| I18 | 正文没有说到 | 对已退役的 `knowledge/` 的写入拦截保留，文案改为“不再接受新内容”；`gate_command()` 改为 `gate_guide()`，返回一句处理办法 | 原文案指向已退役的 `--tier fact` |
| I19 | 删除 13 个纯 curator 测试文件（5.2） | 本仓只有 `test_curator_cli.py` 一个；`test_no_curator.py` 由 `test_curator_removed.py` 取代 | 13 个是另一台机器上的盘点数；模块删除后“禁止导入”的对照断言不再成立 |
| I20 | 正文没有说到 | 状态汇总不再返回 `sot_nominations` | 前端读取该字段的代码和三条英文文案已随后删除，记忆引擎卡片不再显示“SOT 合入提名”一行 |
| I21 | 正文没有说到 | 实例根下已有的 `ontology.yaml`、`rules.yaml` 和 `INDEX.md` 留在原处，不再读取也不再更新 | 删除用户数据目录中的文件不在本规划范围内 |

### 8.3 新增的限制

1. **“来源：旧底图”的约束无法由流水取代。** 这类条目没有行编号。确需修改时直接编辑 `notes/rollup-current.md`，下一次重建以编辑后的文件为上一版。
2. **最后一节只增不减。** 约束只能被取代，不能因为过时而自动删除。积累到接近字符上限后，重建会因超限失败。届时需要人工合并或删除条目，或另定归档办法。
3. **迁移后“覆盖到”的时间偏早。** 迁移行的 `ts` 取候选的更新时间，行编号却是最新的。迁移后第一次重建的 `covered_ts` 显示的是最后一条迁移行的旧时间。
4. **recap 提示仍要求输出认知候选。** 停写后这部分输出被丢弃，提示的清理留到第三阶段。
5. **`ref` 的轮次可能偏后。** 一次 recap 覆盖多轮时（例如中间有被中断的回合），各条目的 `ref` 都指向 recap 运行的那一轮。会话号是对的，原话要在该会话内按关键词检索。
6. **验收 5 的接口路径有误。** 正文写的 `/workbench/agents-status` 不存在，实际路径是 `/workbench/agents/status`。
7. **`legacy-writes --on` 只能恢复 `journal.md`。** recap 提示自第三阶段起不再要求输出认知候选，候选池的写入点已删除。
8. **拦截提示曾指向已退役的入口。** 第三阶段上线后，`memory_engine/gate.py` 与 `prompt_locale.py` 中的提示仍写着 `mem_add.py --tier fact --kind fact` 和 `curator show`。第四阶段已改写，同步到运行目录后生效。
9. **其他机器上的 `sot` 存量不再可读。** 读取命令、检索、界面编辑和飞书上下文都不再进入 `sot` 目录，文件留在原处。本机没有 `sot` 文件，这一点没有用真实存量验证。
10. **英文 recap 提示的译文按原文整句匹配。** 修改 `RECAP_PROMPT` 时须同步修改 `prompt_locale.py` 中对应的键，否则英文界面退回中文提示。
11. **shell 读取规则曾认不出带独立取值的参数（已修复）。** 原写法只取读命令后第一个不以 `-` 开头的词，`head -n 5 <文件>` 把 `5` 当成路径，`cat a.txt <文件>` 的第二个文件不被检查。现在由 `memory_engine/gate.py` 的 `shell_read_operands()` 取出全部操作数，Claude、Codex 的钩子共用；Pi 扩展自带一份等价实现，`test_host_gates.py` 逐条比对两侧结果。带长度上限的 `xxd -l`、`od -N` 不算整份读回。变量展开、命令替换和 `xargs cat` 这类间接写法仍不在解析范围内。
12. **Pi 的拦截规则只有静态核对和 node 调用测试。** 没有在真实的 Pi 会话里触发过新增的两类拦截。
13. **旧入口要执行一次 `caroline prepare` 才会清理。** 同步运行目录只删除产品目录中的文件，`~/.local/bin` 下的旧软链留到下次 `prepare`。本机没有这两个软链。
14. **Cursor 不是现行宿主。** `cursor-agent` 引擎已于 2026-08-05 退役，没有任何代码安装或调用 `cursor_gate.py`。本节 I15、I16 和验收第 2 条的记录写作“四个宿主”，其中为 Cursor 所做的修改没有运行入口。2026-12-09 已删除 `cursor_gate.py`、`PATCH_EXEMPT_CURSOR` 及其测试用例，并一并删除会话列表、标题、交接、删除逻辑和浏览器 MCP 配置中的 `cursor-agent` 分支；现行宿主为 Claude、Codex、Pi 三个，`test_host_gates.py` 相应减为三个宿主。5.1 节与 5.2 节中的“6 处宿主钩子”是实施前的盘点，保留原文。

