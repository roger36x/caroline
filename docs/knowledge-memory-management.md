# 记忆生成与消费

当前用户与 Agent 操作入口收敛为三类：系统对话与流水、自动生成的项目模型、仅限本机的 sealed。旧 pinned、fact 两档已随 `sot` 退役：`mem_add.py --tier pinned|fact` 返回退役提示，不写文件。

当前记忆以工作流为单位维护项目模型。会话直接注入当前工作流的完整项目正文、更新时间与检索 id，不再生成或消费独立的 capsule 摘要。原始对话、journal 和 sealed 不自动注入。正文属于历史认知，不代表实时状态、当前指令或操作授权。

## 写入链路

1. 正常会话完成后，或 journal skill 发起明确请求后，由隔离 recap 生成工作流水。
2. journal 通过专用入口追加，主会话不自行拟写正文。
3. recap 同时可产出幂等 Work Event：任务变更投影到有界任务 sidecar，本回合有结果的事逐条写入流水。recap 提示不再要求输出认知候选，候选池不再写入。
4. 项目模型（底图）以上一版底图、游标之后的流水、任务账本当前状态和备忘为输入，重写 `notes/rollup-current.md`。`journal.md`、候选池和 `sot` 不再是输入。
5. 会话消费完整项目正文；需要重新核对模型时通过 memory skill 的 show、search、list 读取，原始依据用 `caroline-events query` 查流水。

[engine_adapters/recap.py](../caroline/lib/engine_adapters/recap.py)负责隔离提取，[memory_engine/journal.py](../caroline/lib/memory_engine/journal.py)负责流水，[project_memory.py](../caroline/lib/memory_engine/project_memory.py)负责模型构建、校验和完整正文消费。

## 流水

[event_store](../caroline/lib/event_store/__init__.py)把“发生过什么”记成按月存放、只追加的 JSONL：`<私有数据根>/events/events-YYYY-MM.jsonl`。它是项目模型重建的输入。

recap 默认仍向 `journal.md` 双写。规划第二阶段的三项退出条件在运行版本上验证通过后，执行 `caroline-events legacy-writes --off` 停写；该命令在 `<私有数据根>/events/` 下放一个标记文件，不需要重启，`--on` 可恢复 `journal.md` 的写入（候选池自第三阶段起不再写入，无法恢复）。不带参数时只显示当前状态。

每行是三类记录之一：

| 类型 | 写入方 | 内容 |
|---|---|---|
| `entry` | recap | 一个已有结果的事。`kind` 为七个结果词之一：完成、决定、发现、发出、收到、提出、受阻；另有 `topic`（事项短名）、`text`、`ref`（会话号，Shepherd 会话带 `#已提交轮次`） |
| `task` | 任务账本 | 一次任务变更：`task_id`、`intent`、`revision`，以及变更前后的标题、状态、done、next、blocker |
| `fix` | `caroline-events fix` | 对某一行的修正，`target` 指向原行，原行不改 |

改了主意的新决定用 `replaces` 指向旧条目；被排除的做法记为“决定”并带 `excluded: true`。记错才用 `fix`。

recap 在原有 EVENT 对象里多输出一个 `entries` 数组。提示会带上本会话最近 12 条已记录条目和本工作流最近 30 个事项短名，模型只列新增结果；一次最多写 8 条，`text` 超过 120 字符截断。`replaces` 只接受提示里给出过的行编号。英文界面下模型输出英文结果词，写入前换回中文。

每行带幂等键 `receipt`：recap 条目由引擎、会话号、回合序号和条目序号算出，任务变更由工作流、任务号和 revision 算出，同一键只写一行。

写入失败不抛异常：任务修改和 journal 照常生效，该行不补写，只向后端标准错误输出一行 `[events] 流水写入失败`。

读取用 `caroline-events`：`query` 按日期、工作流、事项、结果词、任务或关键词过滤；`trace --task <任务号>` 列出任务的全部变更并报出缺失的 revision；`fix --target <行编号> --text <内容>` 追加修正；`board` 读取各工作流底图的 frontmatter 和表格行数，每个工作流输出一行，不调用模型，不读 `_sealed`。

存量认知候选用 `caroline/bin/migrate-candidates-to-events.py <数据根> <记忆根> --apply` 一次性迁入流水。迁移行带 `migrated: true` 和原类别 `legacy_kind`，不写结果词；执行前备份任务账本和各工作流的 `journal.md`，重复执行不会重复写入。

回归：[流水存储](../caroline/tests/test_event_store.py)、[recap 写入](../caroline/tests/test_recap_events.py)、[迁移与总表](../caroline/tests/test_event_migrate_board.py)。

## 数据和授权

[layout.py](../caroline/lib/memory_engine/layout.py)统一给出 `<root>/<workspace>/journal`、`notes`、`sot` 与全局 `<root>/_sealed`。旧 s0、s1、shared、private 仅为迁移兼容名。

`sot` 目录不再读写：读取、检索、界面编辑和飞书上下文都只认 `notes` 与 `_sealed`，其他机器上的存量 `sot` 文件留在原处，不删除也不迁移。长期约束只存在于项目模型的最后一节。sealed 保存仅限本机的敏感信息和禁止事项，始终独立，不进入项目模型和飞书上下文，不得由界面编辑或自动 recap 覆盖。

## 读写模块

记忆的读写不经 curator，由 `memory_engine` 内的三个模块完成：

| 模块 | 作用 |
|---|---|
| [frontmatter.py](../caroline/lib/memory_engine/frontmatter.py) | 笔记的读、序列化和写入。字段按固定顺序写出，写入经临时文件原子替换 |
| [store.py](../caroline/lib/memory_engine/store.py) | 按编号查找、列出和检索。直接扫描 `<root>/<工作流>/notes` 与 `<root>/_sealed`，不依赖 `INDEX.md` 或 `ontology.yaml`；frontmatter 不合法的文件跳过 |
| [commands.py](../caroline/lib/memory_engine/commands.py) | `_sealed` 的新增、更新和校验，读取命令的参数解析与输出，界面编辑用的正文替换 |

- **读取：** `mem_read.py` 只有 `show`、`search`、`list`。检索时空格分开的词须同时出现在同一条笔记中，双引号内保持整句；`--tier` 取 `notes` 或 `sealed`。`graph`、`conflicts`、`trace`、`authority`、`review-due` 返回退役提示。访问计数、新鲜度和反向引用不再提供。
- **写入：** `mem_add.py` 只写 `<root>/_sealed/<编号>.md`，保留编号格式、正文非空、emoji 和写前重复检查。`mem_update.py` 只改 `_sealed` 条目；对项目模型的编号返回拒绝。条目不再有置信度字段。
- **校验：** `mem_lint.py` 检查 `_sealed` 条目的 frontmatter、编号与文件名一致、编号唯一、摘要与正文非空、正文不含 emoji。
- **界面编辑：** 只替换正文并刷新 `updated`；`_sealed` 和 `notes` 等层以外的目录不可编辑。
- **飞书上下文：** `larkbot/context.py` 同进程检索，白名单只有 `notes`。声明里的 knowledge 开关仍被接受，但不再产出内容。

项目模型正文固定四节：`项目概况`、`待你处理`、`当前进展与风险`、`已定方案与长期约束`，常规项目控制在 1,500–3,500 字，硬上限 8,000 字符。正文面向人阅读和后续会话消费，要求使用完整、自然的句子，不使用 Markdown 表格，也不在正文中挂内联流水编号（`ev_…`）、“来源：旧底图”尾缀或跨节编号（如 D1、R1）。界面右侧记忆区只截取 `项目概况`。任务当前状态以任务账本为准；临时版本号、PID、命令日志与目录清单不进入模型。超限时通过合并冗余细节、清理已结束状态重写，禁止机械截断或压成电报体。

frontmatter 承载程序所需的汇总与覆盖字段：`status`（正常、需关注、受阻）、`pending_decisions`、`pending_actions`、`top_risk` 由模型填写并经宿主规范化；`generated`、`covered_event`、`covered_ts`、`covered_tasks`、`caught_up`、`backlog` 由程序填写。多助理总表 `caroline-events board` 读取 frontmatter 汇总字段（同时兼容尚未重建的旧六节底图），是否追平与待办数量改用读取时算出的值。`caught_up`、`backlog` 只记录生成那一刻的情况，任何读取方都不得照抄：判断底图是否过时，一律调用下面的 `freshness()`。

### 时效与事项核销

实现在 [claims.py](../caroline/lib/memory_engine/claims.py) 和 [project_memory.py](../caroline/lib/memory_engine/project_memory.py) 的 `freshness()`、`read_view()`。设计依据是《Caroline 项目记忆：时效、核销与截断回退》v1.1 及其盲测对照；以下是已实现的行为。

**一份判断，五个读取方。** 记忆页、右栏、`caroline-events board`、新回合上下文和截断回退的流水摘要都经 `read_view()` 取同一份结果，读取路径不调用模型。

- **时效：** `freshness()` 在每次读取时用 `covered_event` 和流水重新计算游标之后的行数，沿用 5 秒迟到窗口。结果是 `caught_up`、`pending` 或 `unknown`；流水读不到时是 `unknown`，显示为“无法核实”，不按零条处理。整理进行中或上次失败也一并给出。
- **事项：** “待你处理”“已定方案与长期约束”的顶层列表项和“当前进展与风险”的三级标题是事项，各有稳定编号（`m_` 加四位字符）。成品正文不含编号；事项按条目文字定位，文字对不上时再按加粗短标题。
- **状态不落盘：** 事项的增删改写入只追加的变更清单 `<状态目录>/project-memory/claims/<助理>.jsonl`，状态在读取时由变更清单、流水和任务账本折叠得出。证据所在的流水行被 `fix` 修正或被 `replaces` 取代后，依赖它的核销自动降为存疑；另有独立证据成立时保持已办结。

**核销依据分三级。** 只有 A、B 能核销，C 只标存疑。

| 等级 | 来源 | 效力 |
|---|---|---|
| A | 事项关联的任务在账本中为已完成；用户在记忆页或用 `caroline-events claims --close` 确认 | 核销 |
| B | 回合结束记流水时，有结果的条目（完成、决定、收到、发现）用 `closes` 指向事项；合并整理时模型在 `resolved` 中引用本批的任务完成行，或取代某条约束的决定行、修正行 | 核销，可重开 |
| C | 合并整理时移出正文但没有上述依据；指认只落在事项的多个来源条目之一 | 存疑 |

长期约束只接受“决定”的指认或取代。用户重开（`--reopen`）后，早于重开时间的依据不再生效。

**回合内指认。** 回合记录提示在有未结事项时附上清单（`RECAP_CLOSES_PROMPT`、`RECAP_OPEN_HEAD`）：正文里的未结待办，加上游标之后尚未写进正文的“提出”“受阻”条目，最多 40 项。写入前校验：编号必须出现在这次提示的清单里，且该条的结果词能表示有结果；不合格的指认丢弃并在后端日志留一条。

**合并整理。** 给模型的上一版正文带锚点（`<!--m:编号-->`），模型保留事项时带回锚点，合并事项时把编号写进同一个锚点，新增事项写 `<!--m:new 行编号…-->`，待办与账本里的任务是同一件事时加 `task:任务号`（只接受账本中存在的任务号）。发布时程序剥掉锚点并对照前后两版：

- 漏写锚点的条目按文字或短标题认回原事项；上一版有三个以上带锚点的事项而输出里一个锚点都没有时，按无效输出处理。
- 被移出正文却没有 A、B 依据的待办和约束不会消失：它留在登记表里，状态为存疑，各读取方把它列在“不在正文中的未结事项”，下一次整理时连同锚点再给模型一次。这样不需要把文字拼回正文，也不会突破 8,000 字符上限。
- 变更记录带版本号并先于正文写入，正文 frontmatter 的 `claims_ver` 指向它。正文替换前中断时，那条记录不在版本链上，读取时忽略。

**呈现。** `project_context()` 在正文前加一行时效，必要时加一段程序标注（多少项已有办结依据、多少项存疑、哪些未结事项不在正文中），并在正文相应条目前加 `〔已办结：依据〕` 或 `〔存疑：原因〕`。“当前进展与风险”下的事项 7 天没有被新记录触及时加 `〔7 天没有新记录〕`。接口 `GET /workbench/project-memory` 在第一项上附 `live`（时效、事项状态和带标记的正文），`POST /workbench/project-memory/claim` 记录重开或确认办结。

**首次登记与回退。** 没有登记表的现行底图在调度器的下一轮登记一次，只读正文，不调用模型。`MEMORY_ENGINE_CLAIMS=off`（或 `CAROLINE_CLAIMS=off`）关闭事项标注和回合内指认，各读取方只保留时效；登记表可以删除后从正文重新登记，重新登记后的事项没有来源和任务关联，要等模型在下一次整理时重新关联。

**有新流水时提前整理。** 调度线程在两轮之间每 20 秒看一次流水文件的写入时间，不读内容。写入停了 60 秒，或从第一条新记录起已过 5 分钟，就提前跑一轮；同一助理两次整理的最小间隔仍是 5 分钟，没有新流水时不调用模型。`MEMORY_ENGINE_EVENT_TRIGGER=off` 恢复为只按固定间隔。活跃助理的整理次数因此从每 30 分钟一次上升到最多每 5 分钟一次。

**截断回退。** [journal_digest.py](../caroline/lib/shepherd/journal_digest.py) 按编号判断一条流水是否已办结：有记录用 `closes` 指向它，或它支撑的事项已全部办结。已办结的条目标 `[closed: #轮次]` 并排到最后；已被底图采纳的条目排在未结条目之后。流水摘要的表头写明各来源的权重，旧检查点摘要注明写到第几轮；固定前缀没有加长，回退所需的最小预算不变。原有的“同主题后续回答”提示保留，只作提示，不作核销。

**尚未实现。** 同步、重启、推送的操作回执（`op` 类流水）没有做，这类待办目前靠回合内指认或用户确认。回放历史并人工标注的误核销率、检出率没有测量。

重建按游标读流水，实现在 [event_input.py](../caroline/lib/memory_engine/event_input.py)：

- **游标与分批：** 状态文件 `engine-state.json` 的 `event_cursors` 记每个工作流上次读到的行编号。每批最多读入游标之后最早的 200 行，一批生成并通过校验后游标才前移；还有积压就继续下一批，一次重建最多连续 10 批，余下的留给下一轮。某一批失败时停在上一批的结果，`caught_up` 记为否。
- **取代与修正回溯：** 本批流水里有 `replaces` 或 `fix` 指向历史行编号时，提示会从流水中带出原记录文字，正文不再需要内联行编号也能准确更新对应规则。
- **约束保护：** 最后一节允许按主题用三级标题分组、合并重叠表述并删除已被新决定取代的旧规则，不再强制逐字锁死；校验会拦截正文残留的内联来源标记与 Markdown 表格，并阻止已有约束在没有取代决定时被清空或大幅缩水。
- **迁移行：** 没有结果词的迁移行在提示中标为“未确认的旧候选”，只能作为待确认或未验证线索，不得写入最后一节。
- **采纳记录：** 每次重建后，模型在 frontmatter 的 `adopted` 中申报的本批行编号写入状态文件的 `last_adopted` 与 `adopted`，不在正文中显示。

两条生成通道均接收程序目录中 `prompts/style.md` 的完整正文，不要求无工具模型读取文件。frontmatter 的 `summary` 只作项目显示名称，不是独立摘要，不再要求、校验或补足 capsule。旧模型中的 capsule 在只读消费时忽略，成功重建后的新成品移除该字段，不直接批改旧模型或对话归档。格式版本变更会让旧模型按正常调度重建。覆盖扫描只用于调度，不进入项目结论。

格式版本和表达规范内容都进入输入指纹，变化后由记忆引擎按批重新生成。成功记录使用提示实际采用的规范，生成期间的新修改留待下一轮。输出失败预算绑定当时的输入指纹，材料或规范变化后可自动重试，同一输入连续失败仍会暂停。规范缺失或为空时明确报错，保留原模型。

英文标题仍可读取，新生成的暂存文件通过校验后统一使用中文标题。旧六节与旧四节底图在下一次重建前照常读取和注入。完整正文不沿用旧摘要的 1200 字读取截断，新生成正文执行 8,000 字符硬上限。查看记忆时只展示项目正文、更新时间与检索编号，并转换渲染后的英文二级标题，不改写归档、旧模型或代码块。上下文沿用现有应用上下文装配入口，不逐回合追加为用户历史消息。

## 生成通道

recap 沿用会话原模型，借主会话的提示缓存生成流水，不单独换模型。回合结束后空闲 `CAROLINE_RECAP_IDLE_S` 秒（默认 120，且不超过缓存窗口的一半）才生成。显式记录请求或关联任务转为完成时使用 1 秒延迟。缓存窗口按引擎设置（Claude 3600 秒、Codex 1800 秒、Pi 300 秒，可用 `CAROLINE_RECAP_CACHE_TTL_<引擎>_S` 覆盖），并预留末次请求的固定生成时间余量，不读取本轮实际耗时。

Pi 的普通 recap 与主回合使用同一条命令（同样的扩展、工具定义、系统提示和会话号），只把模式换成 json，由 `pi_gate.ts` 在 `CAROLINE_PI_RECAP=1` 时拒绝全部工具，`pi_autocompact.ts` 取消压缩，并在第一条助手完成帧后结束进程。Shepherd 托管的 Pi 会话同样用主回合的参数、系统提示与会话号启动内存宿主 `pi_memory_rpc.mjs`（见 `shepherd/recap.py` 的 `_generate_unified_pi_affine`），只拒绝工具。peer 问询仍用无工具分叉。

普通 Pi 与 Shepherd Pi recap 共用结果校验，只接受正常结束、无工具调用、无服务端错误且有正文的助手完成帧。带正文的工具调用、取消或截断帧也不能作为成功摘要。配置了 Pi 通道时，会话标题改由该通道根据开头的用户消息单独生成。recap、标题和项目模型重建的用量写入用量库的 `sidecar` 表，只存数字。

项目模型重建按以下顺序选择通道：设置 `MEMORY_ENGINE_CMD` 时只用该命令；否则读取 `MEMORY_ENGINE_PI_MODELS`（逗号分隔）或 `<root>/.curator/project-memory/channel.json` 的 `pi_models`，按顺序调用 Pi；两者都没有时跟随助理当前的引擎与模型。`channel.json` 的 `target` 保存设置页的选择（`follow`、`custom` 或“引擎:模型”），优先于其中的 `pi_models`；`custom` 表示继续用 `pi_models`。宿主未注入 `text_target`、`text_generate` 时才使用本机 `claude -p`。

跟随或指定引擎由 [memory_targets.py](../caroline/lib/memory_targets.py) 执行：取助理主会话选定的引擎与模型，用该引擎的登录环境做一次独立的文本生成。工作目录是空的临时目录，不带会话身份；Claude、Codex、Pi 关闭全部工具，Antigravity 使用只读模式并拒绝权限请求，Freehand 使用只读宿主。受管连接（API 服务或企业模型）由 [managed_text.py](../caroline/lib/managed_text.py) 用会话的同一条连接生成，连接变化或停用时报错。这条通道不自动改用其他引擎，失败记在 `workspace_errors` 中对应助理名下，不计入全局停机；同一材料连续失败 3 次后，输出不合格的等材料变化再试，引擎不可用的每 6 小时再试。更改设置和「立即运行」会清除失败计数。

各通道的提示都内联本批流水、任务账本状态和备忘。Pi 通道另把上一版模型内联进提示，禁用全部工具和上下文文件，因此模型读不到 sealed，也无法核对代码仓；`claude -p` 通道给出上一版模型的路径，由模型自行读取。主模型退出失败、超时或输出不合格时依次改用后续模型，每次改用都追加到 `fallbacks.jsonl` 并写进本轮调度报告。全部模型失败才算本轮失败。`channel.json` 存在但无效时直接报错，不退回其他通道。

Pi 通道带 `--no-extensions` 关闭自动发现，只显式加载 Caroline 审核过的 Provider 扩展（与会话相同），因此可以选用企业授权的模型。`channel.json` 的 `thinking`（或 `MEMORY_ENGINE_PI_THINKING`）指定思考强度，未设置时用 Pi 的默认值。`type`、`tier`、`kind`、`confidence`、`role` 是固定值，由程序填写；`id` 仍须模型写对。正文超过 8,000 字符时，只把上一稿连同各节字数目标退回同一模型压缩；长度合格但待办被并条、列表被改成长段时，说明问题后退回重写。两种退回合计最多 3 次，仍不合格则保留上一版，不截断。

结构校验对所有通道生效：“待你处理”的顶层列表条数不得少于申报的 `pending_decisions + pending_actions` 的 80%，也不得少于上一版条数（扣除已有办结依据和 `resolved` 所列事项）的 60%；“已定方案与长期约束”的列表条数不得少于上一版的一半，除非本批有足够的新决定取代。条数很少时不适用。配置此通道后，会话标题也由它生成。

## 故障检查

按“请求是否入队 → recap 是否完成 → 流水是否追加 → 模型是否校验并落盘 → 完整正文是否进入应用上下文”检查。调度器每轮只刷新项目模型并写运行状态，不调用 curator；项目模型落盘后也不再重建 `INDEX.md`。缺一环时保留明确错误，不以旧模型可读掩盖更新失败。流水纠正只追加，注明撤回内容和理由。

核心代码位于 `memory_engine`。`caroline/lib/curator/` 目录、`curator` 命令和 `memory_engine/seeds/` 已在规划第四阶段删除；状态目录 `.memory/.curator/` 沿用原名，不改名。`caroline prepare` 会清理旧版本装在 `~/.local/bin` 下、指向本产品的 `curator` 与 `kbkit` 入口。

拦截规则的单一来源是 [gate.py](../caroline/lib/memory_engine/gate.py)，Claude（`mem_gate_hook.py`、`archive_read_hook.py`、`claude_bash_gate.py`）、Codex（`codex_gate.py`）和 Pi（`pi_gate.ts`）三个宿主各自取用，只保留两类：

- **写入拦截：** 直接改 `_sealed`、已退役的 `sot` 和 `knowledge/`；受管会话直接写 `<工作流>/journal`。
- **归档回读拦截：** 读取 `live-request-context-*.txt`；整份读回超过 32,768 字节的适配器归档。

原先依赖 `ontology.yaml` 的笔记直接读取拦截已删除，`notes` 下的文件可以直接读。

回归：[recap](../caroline/tests/test_recap.py)、[项目模型](../caroline/tests/memory_engine/test_project_memory.py)、[流水输入与约束保持](../caroline/tests/memory_engine/test_project_memory_events.py)、[布局与写入](../caroline/tests/memory_engine/test_layout_journal_gate.py)、[读写命令](../caroline/tests/memory_engine/test_commands.py)、[技能脚本](../caroline/tests/test_memory_skill_scripts.py)、[四宿主拦截](../caroline/tests/test_host_gates.py)、[curator 已删除](../caroline/tests/test_curator_removed.py)。
