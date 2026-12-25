# 引擎与会话

GUI 引擎注册为 `claude`、`codex`、`pi`、`antigravity` 与仅用于 Shepherd 的 `freehand`。模型是引擎内部的选择，不因使用同一 CLI 的不同模型而新增引擎。

Shepherd Mode 是独立的会话模式，不是额外的执行引擎。它保留当前执行引擎，使用同一个 Caroline Conversation 管理隐藏的原生 Binding。旧 Exp 实现已退役，运行态数据保持原样，不自动删除或原地迁移。

## 接入边界

[engine.py](../caroline/lib/engine.py)负责适配器的创建和查找，具体协议在 [engine_adapters](../caroline/lib/engine_adapters) 目录下。Claude、Codex、Pi、Antigravity、Freehand 的子进程协议、会话发现和恢复方式各自独立实现，不能假定它们共享 transcript 格式或登录目录。

适配器将引擎事件转换为 Caroline 的会话状态和界面事件，应明确区分回答生成、工具运行、等待授权、等待用户输入、完成、中断与失败。连接重建不能伪造新一轮执行，也不能用文本尾部模式代替引擎提供的结束信号。

原生重试、维护操作、终态确认与刷新恢复须遵守[生命周期投影契约](native-lifecycle-projection.md)。新适配器必须覆盖请求送达不明时的不重发边界。

## Antigravity 独立引擎（macOS 预览）

- 从 Google 安装官方 `agy` 后，在「设置 → AI 引擎 → Antigravity」打开 Google 登录。登录与 `agy acp` 使用同一个 Caroline 专用 `--gemini-dir`，由官方 CLI 管理凭证；Caroline 不读取或拷贝令牌，不用 API Key 代替订阅。安装状态、登录状态和账号对应的实际模型权益分别核验：设置页通过本地 `agy acp` 的 `initialize` 与 `session/new` 探测登录态与可用模型列表，并在探测后清理临时会话文件；返回 `-32000` 判为未登录，超时或其他错误保持未核实；结果按内存缓存并支持后台刷新，打开登录或真实会话认证变化时立即刷新缓存。
- 启动使用本地 ACP v1。普通消息由 `session/prompt` 发送；复开同一原生会话用 `session/load`，解析不了或加载失败不会另开会话重发。Caroline 保存自身消息投影，不收录在普通终端直接运行 `agy` 的历史。
- 发出提示前要求官方进程明确回报 `default` 审批档。Caroline 只接管进程交给 ACP 客户端的单次审批；不代执行 ACP 文件或终端请求，不将此配置视为对原生工具的全面沙箱。取消和超时不会授权。只有匹配的 prompt 响应及已知 `stopReason` 才能确认终态。
- 模型与思考强度目录取自 `agy` 会话自报的 `model` 与 `thought_level` 选项并缓存在本机 `adapter/antigravity/catalog.json`（首次打开菜单前通过空会话探测，未登录时回落占位项）；强度档位随模型不同，有的模型没有档位，因此按模型分别记录，未知时不显示，也不借用其他模型的档位。发送前再按当前模型核对：保存的强度不受支持时，改用不高于它的最高档照常发送，提示用户并同步会话设置；所选模型已不提供时明确报错，不替换模型；Antigravity 已接入 Shepherd 连续会话，独立普通会话预览不开放 `/compact` 与原生分支。使用不含敏感内容的新会话验收账号、真实调用、工具审批和取消后再扩大使用。

## Freehand（Shepherd）

- 可选安装 `uv tool install --force freehand-ai`，通过 `freehand login` 配置本机连接。使用 `freehand` 入口实际所在虚拟环境的 Python，`-I` 隔离导入。没有该解释器或原生模块不兼容时停止，不改用 ACP 或另一套 Python。原生探测只列本机当前连接默认模型和已保存清单，不把跨服务缓存当成可用模型。已配置不等于已验证线上权益。
- Caroline 的 Freehand 菜单另按服务列出 Pi 的聊天模型，内部标识为 `pi/<provider>/<model>`。不再单列原生 `gpt-6.1-sol`；默认值或旧会话指向它时，使用 `pi/openai-codex/gpt-6.1-sol`，不可用时提示重新选择，不改投其他服务。需要本机 Node、兼容的 Pi SDK 和相应服务的 Pi 登录。只复用 [Pi 模型运行时](../caroline/lib/shepherd/freehand_pi.mjs)，不创建 Pi 会话或启用 Pi 工具。普通终端 Freehand 的配置和模型清单不变。切换服务会把此次对话需要的上下文发给所选服务，请确认它有权接收。
- [模型桥接](../caroline/lib/shepherd/freehand_pi.py)仅加载 Caroline 允许的 Provider 扩展，派发前核对模型、输入类型、窗口及档位。凭证由 Pi 在本机解析，不复制到 Freehand。服务报错不会改投其他模型。原生模型与 Pi 模型共用 Freehand 上下文、压缩和审批路径，摘要请求不声明工具。
- Freehand 会转发上游返回的可读思考（原文或摘要，由服务决定），与正文分开显示，不回传给模型。
- Freehand 调用 Pi 时，按 Shepherd 原生会话、模型路由和用途（对话、只读摘要、手动压缩）派生稳定的 `sessionId`。同一对话的工具续答与后续回合可复用缓存；是否发送 `prompt_cache_key` 由 Pi 的服务适配器决定。原生提示用 `$FREEHAND_SESSION/transcript.json` 引用当前临时文件，避免每轮路径变化破坏缓存前缀。`cached` 只累计服务报告的读取量，不代表命中保证。
- [宿主](../caroline/lib/shepherd/freehand_host.py)直接调用原生 `Agent`，每轮独立进程和临时目录。当前系统约定附到原生系统提示，不作为用户历史恢复。检查点按模型、provider、连接、工作目录和 codec 隔离，只从已验证边界恢复原生消息，再转换公共后缀。窗口不足时使用有界历史并回读校验。只有已确认成功的原生终态才能替换检查点；手动压缩未产生更短的有效上下文时显式失败。
- [执行与审批](../caroline/lib/shepherd/freehand_runner.py)按回合启动时的 Freehand 权限生效。默认「逐次确认」；「自动接受编辑」只自动放行结构化 `edit` / `write`，包括重定向在内的 Bash 命令仍逐条确认；「跳过权限确认」也允许 Bash 自动执行。界面会记住普通新会话的引擎默认值，临时子助理不继承免确认授权。未知档位回到逐次确认。拒绝、超时、取消和审批参数变化均不放行。
- [文件工具](../caroline/lib/shepherd/freehand_files.py)不经过 shell，仅在工作目录和已关联项目的现有目录内创建、覆盖或精确替换文本，单文件上限 8 MiB。跳过确认不关闭受管记忆和归档检查；命令检查不是系统沙箱，免确认仅用于可信环境。摘要和手动压缩禁用工具。普通终端的 Freehand 会话不会导入 Caroline。
- [专项回归](../caroline/tests/test_shepherd_freehand.py)使用临时 HOME、本机回环模型和真实 Freehand 模块；没有安装 Freehand 时原生用例跳过。当前核验版本为 0.1.5，未锁定用户安装版本。升级后应复测审批、中断、切换、压缩和历史回读。

## 新会话配置

`engine_opts.<引擎>` 保存最近选择的模型、effort、自动压缩等默认值，Shepherd 创建时将其归一化为会话快照。`shepherd_engine` 独立保存下一段 Shepherd 会话的执行引擎，不修改普通引擎书桌的 `engine` 偏好。创建入口显式指定引擎时优先，尚无有效偏好时沿用当前引擎。前端设置成功回包后同时更新 `sessionOpts`、当前选项及默认快照，不依赖 SSE 来完成本地同步。Pi 的显式空压缩值表示”自动”，必须保留，以免后续全局阈值污染已有会话。角色与 Shepherd 路由字段不写入引擎默认值。

依据：[设置与创建回归](../caroline/tests/test_shepherd_settings_inheritance.py)、[模式回归](../caroline/tests/test_shepherd_mode.py)。

## Pi 模型目录

Pi 始终以 `--no-extensions` 启动，只显式加载 Caroline 自带的 `pi_providers.ts`，以及本机私有 Provider 目录 `$CAROLINE_DATA_HOME/pi-providers/`（默认 `~/.local/share/caroline/data/pi-providers/`）顶层的 `*.ts`。该目录用于内网网关等不能进入仓库的 Provider，由机器所有者自行放置，不随发行包分发。目录和文件必须属于当前用户、不可被组或其他用户写入，符号链接一律拒绝；被拒绝的条目写入后端日志。子目录只放扩展自身的配置与辅助脚本，不会被加载。会话、模型探测、recap 和 Pi 子代理使用同一份筛选结果。企业目录和跨引擎转接按固定的文件名与 Provider ID 识别其中的企业扩展，不锁定文件内容，扩展更新后无需修改源码。

本机 Provider 扩展可以用 `ctx.ui.notify` 向宿主发控制通知，消息体为“前缀 + JSON”。宿主在 Pi 进程环境里设置 `CAROLINE_PROVIDER_NOTICES=1` 表示认识这些通知；扩展没见到该变量时不应发出，否则旧宿主会把它们显示成普通警告或报错。负载可带 `provider`（`[A-Za-z0-9_.:-]{1,64}`）标明来源，缺省时取当前回合的 Provider。

| 前缀 | 负载 | 宿主行为 |
|---|---|---|
| `CAROLINE_PROVIDER_WAIT:` | `kind` 为 `request_start`、`progress` 或 `waiting`；`waiting` 带 `elapsed_ms`、`remaining_ms` | `request_start` 建立请求边界并清除上一请求的排队、等待和重试；`waiting` 满 60 秒后界面显示“等待模型响应”；`progress` 清除等待 |
| `CAROLINE_PROVIDER_QUEUE:` | `phase` 为 `queue_begin`、`request_wait_in_queue`、`queue_end` 或 `request_dequeue`，可带 `position` | 发布 `session.queue`，界面显示排队及位置 |
| `CAROLINE_PROVIDER_RETRY:` | `attempt`、`delay_ms`、`remaining_ms`，以及 `status`（429、503、529），或 `sampling: true` 加 `code`（`UPSTREAM`、`NETWORK`、`TIMEOUT`、`TRUNCATED`） | 发布 `session.retry`，界面显示第几次重试和倒计时 |
| `CAROLINE_PROVIDER_ERROR:` | `code`（`[A-Z0-9_]{1,32}`）、`message` | 作为带分类码的 Provider 失败进入统一的失败与恢复状态机；压缩期间只记为压缩异常 |
| `CAROLINE_PROVIDER_COMPAT:` | `compatibilityVersion`、`direction`、`action`、`kind`、`fields` | 回合级提示“部分运行信息暂不可用”，细节只写入追踪 |

带 `request_epoch`（UUID v4）、`request_seq`、`notice_seq` 的通知按请求和发出顺序过滤：同一请求须先发 `request_start`（`notice_seq` 为 1），迟到或跨请求的通知被丢弃。格式不合法的通知一律忽略，不显示。实现见 `caroline/lib/engine_adapters/pi.py` 的 `_pi_ui_request`，契约测试见 `caroline/tests/test_pi_provider_notices.py`。

Caroline 的 Pi 模型菜单以 Pi 自己注册并通过 RPC `get_available_models` 自报的目录为准。OpenAI、旧 `openai-codex` 与其他 provider 使用同一规则；Codex `model/list` 只决定 Codex 引擎的菜单，不再与 Pi 目录求交集。模型路由、能力、上下文窗口与 effort 均取 Pi 自报；目录条目只证明已登记，不等同于真实调用已经成功。`openai` 与订阅登录的 `openai-codex` 分别按 GPT 版本从新到旧排序，不混合 provider 路由，不改变当前选择。

模型菜单的剩余额度由 [engine_quota.py](../caroline/lib/engine_quota.py) 读取，接口为 `GET /workbench/model-services/quota?engine=`。Codex 用 app-server 的 `account/rateLimits/read`，Claude 用 CLI 控制请求 `get_usage`（官方标为实验接口），Antigravity 在 Caroline 自己的登录目录里执行 ACP 内置命令 `/usage`；都不调用模型。Antigravity 未声明该命令时不发送，以免文字被当成提问。Pi 与 Freehand 只在 Pi 登录的 OpenAI 账号与 Codex 相同时显示 Codex 的额度。成功结果缓存 5 分钟，失败缓存 1 分钟并写日志；失败或窗口已重置时返回空，不显示旧数字。

Pi 的模型执行、会话恢复和 RPC 探测继续使用 `--offline` 与 `PI_OFFLINE=1`，避免启动时产生不受控的网络目录操作。只有模型菜单发出的显式 `refresh_models=1` 配置请求才会调度联网更新；普通设置、登录态、安装检查和会话配置读取保持纯离线。后端最多每五分钟在后台单飞执行一次 `pi update --models --no-approve`，临时移除 `PI_OFFLINE` 并关闭更新遥测，只刷新模型元数据，不发送模型请求，也不阻塞请求线程。在线写目录与后续离线 RPC 重载共用串行锁；只有可靠回读到非空目录后才原子替换共享缓存，失败只记录失败类别并保留旧目录。登录状态变化会清除目录与刷新节流状态，使下一次菜单读取立即重建。

浏览器目录缓存升级为 `desk.modelCatalog.v3`，不复用旧的 Codex 交集目录。每次打开菜单先即时展示缓存；后台刷新仍在运行时，菜单最多有限重取约四秒。模型增删时更新仍打开的主菜单，标签变化则保留节点与滚动，不覆盖已关闭菜单或二级菜单；刷新失败或尚未完成时保留目录中的过期标记，但菜单不逐行显示“状态待刷新”，只将负载、额度的百分比置灰，模型名称与档位保持原色且仍可选择。负载在菜单中只显示百分比，不带“负载”字样；额度保留字样。既有会话保存的模型及执行路由不会被自动替换。

依据：[目录与缓存回归](../caroline/tests/test_pi_catalog_cache.py)、[浏览器缓存回归](../caroline/tests/test_frontend_model_catalog_cache.py)。

## 会话生命周期

[term.py](../caroline/lib/term.py)及 `term_sessions.py` 管理会话注册、恢复和历史接入。PTY 交互与 GUI 流式回答是不同通路。操作助手的首次命令必须写入成功后才清除 pending，避免出现”窗口已开但脚本未执行”的情况。

跨会话 `ask` 使用 [peer_context.py](../caroline/lib/peer_context.py) 的独立只读进程，最多运行 5 秒，不取得目标回合锁，不启动引擎，也不写 mailbox。Shepherd 会固定稳定的 ledger head，已有索引只选候选，正文通过 ReadProjector 校验来源，结果携带引用、覆盖范围和缺口。普通会话只提供近期收口消息投影。旧版进行中的请求仍由 peer_mailbox 持久化，`wait` 可继续领取，不自动回投普通回合。历史证据不构成用户授权。

Shepherd 的普通 `send` 不保证忙时排队。未收口请求阻止新请求准入，返回 409 并明确消息未被接收。上一条仍在受理、执行或收尾时返回 `request_pending`，界面把消息留在待发队首，等会话再报 ready 后重发。结果待核验（uncertain）时返回 `session_busy`，不得自动重放。未知程序错误仍返回 500。回合结束的 ready 必须在本轮请求回执收口后才发布。

Shepherd Pi 的旧协议模型型 peer 问询支线（不同于当前 `caroline-msg ask` 的只读历史检索）以只读方式复用主回合的工作检查点、尾部和上下文准入，不再展开已覆盖的全量历史。准备后的临时原生文件回读一致后才启动无工具生成。源 archive、检查点、请求与普通历史均不写入。降级后缺失的精确材料只能回答无法确认，不得假装检索。生成超时与准备超时分别保留 `generation_timeout` 和 `preparation_timeout`，不与用户取消混同。前台等待超时仍不取消后台生成。普通 recap 的同前缀内存宿主与该无工具问询路径不同，见[recap 契约](shepherd-recap.md)。

## 会话名称

Caroline 右键重命名是名称的唯一权威来源（SOT），保存在 `.workbench/custom-titles.json`。原生引擎名称是单向同步副本，不反向覆盖 Caroline。改名与清空会同时清理已知 ID 别名。索引保存改名前的名称来源，避免清空后误读原生同步副本而恢复旧名字。

下一轮发送用户消息前，Codex 调用 `thread/name/set`，Claude 发送 `rename_session` 控制请求，Pi 发送 `set_session_name`。这些命令不启动模型回合，保存改名时也不额外启动引擎。原生不支持时记录 `name_sync=unsupported`，其他失败单独记录，不把 `/rename` 伪装成用户提示词。

侧栏、适配器列表与 `caroline-msg` 共用名称投影。Agent 可用 `caroline-session rename "新名称"`，指定其他会话时传 `--session`。原生名称同步在下一轮执行时进行，失败或 Binding 重建后可重试。名称不进入模型提示，不改变用户气泡，也不额外启动模型。

首轮受理时，同步保存首条真实用户消息的最多 24 字作为默认名。它只是自动命名失败、取消或超时时的回落，不覆盖自动名或手动名。名称优先级依次为：Caroline 手动名、原生手动名、自动名、首条用户默认名、兼容旧名。

Codex 的会话列表优先读原生标题索引和上述默认名，不遍历 rollout。只有旧会话或外部导入会话缺少这两类索引时，请求线程才读取总计最多 256 KiB 的头尾窗口。旧文件中部的 `/rename` 由后台游标分批补扫，完成后续扫只处理新增内容。文件替换或截断时游标自动失效并重建。

依据：[名称实现](../caroline/lib/session_names.py)、[同步与通知](../caroline/lib/engine_adapters/session_naming.py)、[rollout 标题索引](../caroline/lib/term_titles.py)、[名称回归](../caroline/tests/test_session_names.py)、[有界索引回归](../caroline/tests/test_rollout_title_bounds.py)。

## 记忆与上下文

系统约定中的文档导航只提供实际存在的使用手册及适用的开发目录入口，不解析目录主题列表，文章正文按需读取。应用上下文另含完整项目模型、更新时间、约束入口和检索方式，经系统/developer 载体投递，不拼入用户原话。详见[上下文投递](context-delivery.md)。Pi 普通会话和 Shepherd 会话都关闭原生技能与上下文文件发现，以免技能清单和 `AGENTS.md` 重复进入系统提示，技能按需查找并直接读取 `SKILL.md`。recap 使用隔离分支，不回写主会话历史。新一轮到来或前序上下文失效时可以取消 recap，但不得为了提取记忆再次触发原任务工具。

## 专项入口

子代理见[执行与回投](pi-subagents.md)，延迟测量见[响应延迟](engine-response-latency.md)，认证见[认证提示与恢复](engine-auth-recovery.md)。

## 修改后的检查

验证首轮、续聊、取消、授权、进程退出、历史重开和断线恢复。引擎切换还要检查模型标签与当前引擎一致。

依据：[GUI 适配回归](../caroline/tests/test_engine_adapters_gui.py)、[事件契约](../caroline/tests/test_engine_ui_contract.py)、[recap](../caroline/tests/test_recap.py)、[mailbox](../caroline/tests/test_peer_mailbox.py)。统一测试命令见[开发与验证](development.md)。

## GUI 待发消息队列

队列与草稿由浏览器保存，页面级调度支持切换会话后续发；后端保留回合互斥和回执。详见[前端队列与旧数据迁回](frontend-message-queue.md)。
