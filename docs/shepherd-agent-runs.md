# Shepherd 调度的一次性子运行

父会话的模型在回合进行中执行 `caroline-agent`，由后端用指定的“引擎+模型”新建一个隐藏的 Shepherd 会话执行一段任务说明，并在父回合内取回最终回复。用途是把一段独立任务交给与主模型不同的引擎和模型；原生子代理只能在同一引擎内派生。

实现在 `caroline/lib/engine_adapters/shepherd_agent_runs.py`（`ShepherdAgentRunsMixin`），`shepherd.py` 只保留挂钩。

## 与原生子代理、子助理的区别

| | 子运行 | 原生子代理（Claude `Agent`、Codex、Pi） | 子助理 |
| --- | --- | --- | --- |
| 执行位置 | 独立的隐藏 Shepherd 会话，可跨引擎 | 父引擎进程内 | 侧栏可见的 Shepherd 会话 |
| 上下文 | 只有任务说明 | 由原生引擎决定 | 从主助理最近一条回复分支 |
| 生命周期 | 一条消息，结算后不再接受任何消息 | 随父工具调用 | 用户关闭前长期存在 |
| 行标记 | `agent_parent` | 无独立行 | `assistant_parent` |
| 归档与流水 | 不做 recap，不写 journal、流水和自动标题 | 随父回合归档 | 写流水条目 |

## 生命周期

1. `agent_run_start` 通过全部准入检查后新建子会话。子会话带 `shepherd_fork_pending` 出生，写好 `agent_parent`（父会话号、运行号）和运行记录后才解除，所以中途崩溃留下的半成品在下次启动时按未完成分支清除。
2. 任务说明作为唯一一条用户消息经普通 `prompt_async` 派发，回执号为 `agentrun_<运行号后缀>`。子会话的工作目录、助理归属和提示语言与父会话相同，不继承父会话历史、临时授权和会话单独配置的可写目录。
3. 子回合收尾后按回合结果写入终态：`completed`、`failed`、`stopped`（被取消）或 `gone`（进程已不在，无法判定）。最终回复取子会话最后一条助手消息中最后一个工具调用之后的正文；取不到时返回 `reply: null` 和 `reply_missing`，不以空串表示成功。
4. 父回合收尾（完成、失败、中断）、`abort(父)`、后端关闭时取消仍在运行的子运行。后端关闭时在原有的 4 秒上限内等待终态写入记录，未写完的由下次启动收口为 `gone`。取消后 20 秒内未确认终态的，记录按取消原因直接收口并标 `forced`，释放父会话的名额。
5. 总时限 30 分钟，到时取消并记为 `failed`，原因 `timeout`。
6. 后端重启后不存在存活的子运行：启动时把仍为 `running` 的记录改为 `gone`（原因 `backend_restart`），并删除父会话已不存在的子会话。
7. 删除父会话时一并删除其子会话和运行记录。子会话只在这时或上一条的启动清理中删除，结算后仍保留供 `/agents` 查看。

## 准入与限制

- 环境变量 `CAROLINE_AGENT_RUNS=0` 时所有接口返回 403 `agent_runs_disabled`；默认启用。
- 调用方必须是本适配器的会话，且有正在执行、未中断的回合。
- 深度上限 1：带 `agent_parent` 的会话不能调用。
- 同一父会话同一时刻只有 1 个运行中的子运行。
- 目标引擎由常量 `AGENT_RUN_ENGINES` 限定，当前只有 `freehand`。清单取目标引擎的模型目录，每个模型都经过该引擎自己的选项校验（`FreehandAdapter.execution_options`）；Freehand 原生模型另要求凭证探测为就绪。派发前再校验一次，模型失效时报错，不改用其他模型或账号。
- 已绑定受管连接（`model_selections`）的父会话不能派发，与分支和隔离问询的边界一致。
- 任务说明不能为空，UTF-8 编码后不超过 64 KiB；整段是斜杠命令时按普通发送规则拒绝。
- 任何一步拒绝都会清掉已建的子会话、记录和名额。

## 权限

子运行沿用父回合的权限档位，不高于父会话。父引擎为 Claude、Pi 或 Freehand 且档位是 `default`、`acceptEdits`、`bypassPermissions` 之一时原样使用；其他情况（Codex 沙箱档位、Antigravity 的档位、Claude `plan` 等）用 `default`，逐次确认。档位和模型在派发时固定，全局默认值和之后对子会话设置的修改都不能改变它。

需要确认的工具调用走原有审批入口 `_ask_claude_permission`，5 分钟无人处理自动拒绝。审批界面通过两个方法读取和处理子运行会话的审批：

- `agent_approvals()` 返回待处理项，`id` 为 `agentask_<请求号>`，`kind` 为 `agent_tool`。
- `agent_approval_decide(op_id, approved)` 对应 `respond_permission`，每个请求只接受一次决定。请求不存在或不属于子运行时抛 `AppControlError(…, 404)`，已结束或已决定时抛 `AppControlError(…, 409)`。

普通会话的审批不出现在这两个方法里。

## 一次性

子会话派发过任务后，以下入口全部拒绝：

- `prompt_async`（含 HTTP `prompt_async`／`prompt`／`message`、留言投递和带 `peer_request_id` 的调用）与 `peer_prompt_async`；
- `fork_session`（普通分支和子助理分支），`can_fork_session` 返回否；
- 留言路由 `POST /session/<子会话>/notices`；子会话自己也不能发留言；
- `switch_engine`、`update_session_options`、`update_model_selection`、压缩。

`caroline-msg list` 不列出子会话。中断（`abort`）和审批仍然可用。

## 隐藏

`list_sessions`（会话列表与侧栏）和 `search_sessions` 不返回子会话。子运行出现在父会话的 `/session/<父>/agents` 列表中，`id` 为 `shepherd:agent:<运行号>`，`engine` 是子运行的引擎，`kind` 是模型标签，`task` 是任务首行；`/agents/<id>` 返回子会话的消息，结构与主会话相同。

## 运行记录

`<数据目录>/agent-runs/<父会话号>/<运行号>.json`，原子写入。字段：运行号、父会话号、父回合标识（`client_request_id`、回合序号、消息号）、子会话号、引擎、模型、档位、任务首行、任务全文的 SHA-256、状态、原因、起止时间。任务全文只保存在子会话归档中。

## 接口

HTTP 路由挂在父会话下，全部要求请求头 `X-Caroline-Agent-Run`：以该会话的 App Control 能力为密钥，对域分隔常量、方法、路径和请求体计算 HMAC-SHA256（`caroline/lib/agent_run_auth.py`）。它与留言的证明不可互换。请求体上限 512 KiB。

| 方法与路径 | 作用 |
| --- | --- |
| `GET /session/<父>/agent-runs/targets` | 可选目标 |
| `POST /session/<父>/agent-runs` | 派发，请求体 `target`、`task`、可选 `request_id`（相同值重试返回同一运行） |
| `GET /session/<父>/agent-runs/<运行号>` | 状态，不含回复 |
| `POST /session/<父>/agent-runs/<运行号>/wait` | 等待至多 `timeout` 秒（服务端上限 300），结算后带回复 |
| `POST /session/<父>/agent-runs/<运行号>/cancel` | 请求取消 |

等待只占用该请求自己的线程，不持有锁或工作准入登记。

命令 `caroline-agent` 的子命令为 `list`、`run`、`wait`、`status`、`cancel`，均支持 `--json`。退出码：0 完成；1 失败、无法判定或请求被拒绝；2 参数、任务说明或会话身份无效；3 仍在运行；4 已取消；5 已结束但没有最终回复。`run` 和 `wait` 默认等 90 秒。

## 界面与审批提醒

查看入口沿用原生子代理的那一套（`frontend/app-chat-tasksbar.js`）：输入框下沿的代理按钮、菜单和盖在正文区上的只读视图。子运行经 `/agents` 并入后不需要专门的入口；只读视图把子会话消息里 `type: "approval"` 的部件画成回执，待批时不带按钮。

待批审批并入全局审批提醒（右侧信息卡或右上通知，`frontend/app-approval.js`），仍然只有一份清单和一条决定路径：

- `GET /workbench/app-control/approvals` 在浏览器动作之后并入各适配器 `agent_approvals()` 的结果；`POST …/approvals/decide` 对 `agentask_` 开头的编号调用 `agent_approval_decide`。两类都要先通过可信审批界面校验（`_approval_ui`）。带票据的链接决定不支持子运行审批。
- 子运行审批不写入 `operations` 表。那张表要求活动租约，`approve` 还会把动作重新排给浏览器调度器；合并只发生在 `caroline/lib/app_control/api.py` 这一层，适配器从已加载的注册表里取，没有子运行时等同于没有这类条目。
- 卡片的上下文行是“子代理：任务首行 · 用途：父会话名称”，处理完的回执写“子代理可以继续执行”。条目不画进任何会话的主线过程；记录只在子代理只读视图里。
- 有待批时，父会话的代理按钮、菜单行和只读视图页头显示“等待你批准”。按钮靠 `op.agent.row_id`（即 `/agents` 行的 `id`）对应到行。
- 运行中的行的 `size` 叠加了内存中回合状态的签名。只读视图只在 `size` 变化时重取正文，审批的提出和决定都先发生在内存里。

回归：`caroline/tests/test_app_control_agent_approvals.py`、`caroline/tests/test_frontend_agent_runs.py`。界面只经过脚本断言，尚未在真实窗口中验收。

## 已知未做

- 父回合归档里没有子运行的关联记录；关联只存在于运行记录和子会话行的 `agent_parent`。
- 飞书审批通知不覆盖子运行审批。
- 卡片上的命令摘要截断到 300 字符；完整命令要到子代理只读视图里看。

- 没有“5 分钟无进展即取消”。现有进展信号把 Provider 排队和限流等待视为无进展，而这些等待按[执行约定](shepherd-execution.md)最长可达 1 小时，据此取消会误杀正常运行。
- 目标引擎只有 Freehand；不支持受管连接作为目标。
- 子会话的回合事件（`session.idle`、`permission.asked` 等）仍经 SSE 广播给所有页面。
- 用量统计把子会话作为单独一行列出，标题为任务首行。
- `shepherd history catalog` 和存储升级进度（`promote_sessions`）仍会列出子会话号。
- 结算后的子会话不会自动清理，随父会话删除。

回归：`caroline/tests/test_shepherd_agent_runs.py`（真实 Freehand 运行时与本机回环假模型）。
