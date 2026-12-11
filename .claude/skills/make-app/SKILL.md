---
name: make-app
description: 把当前会话里跑通的做法整理成 Caroline 应用，加入指定助理或桌面。用于用户明确要求“做成应用”时。
---

# make-app

把当前会话里验证过的做法整理成可重复打开的 Caroline 应用，挂到指定助理或桌面上。

## 两类应用

- **agentic（调模型）：** 用 5W 说明和参数表单定义固定步骤，运行时由模型按步骤执行。
- **non-agentic（本地页面）：** 一个本地 HTML 页面，确定性运行，不调模型，适合计算器、看板或工具页。

## Agent 可操作性（每个应用都必须选择）

应用是否调模型，与能否被 Agent 结构化操作，是两件独立的事。创建或更新 `app.json` 时必须声明 `agent_operability`：

- `none`：本版不提供结构化控制，同时必须填写具体的 `agent_operability_reason`（说明缺少哪类观察或动作适配，不要仅因嫌麻烦默认填 `none`）。
- `L1`：可打开、可观察。
- `L2`：增加本地、可撤回的修改。
- `L3`：增加经用户确认闸放行的外部写入。
- `L4`：增加后台执行、事件等待和恢复。

选择 `L1`–`L4` 时必须同时提供同等级的 `agent_control`，遵守 `caroline-docs/reference/app-control.md` 和 `schemas/agent-control.schema.json`；不得开放任意 JavaScript，不得把凭证或敏感值暴露给模型。注册接口会强制校验，缺少选择、`none` 未写原因或等级不一致都会被拒绝。

## agentic 应用：5W 字段

必填字段为 `who`、`what`、`how`；选填字段为 `when`、`where`、`params`、`skill`：

- `who`：角色定位与纪律（如“只读检索，遵守限流”）。
- `what`：产出内容、格式和标注要求。
- `how`：固定执行步骤，可引用技能命令，用 `${参数名}` 占位。
- `when`：触发方式，默认 `manual`，可选 `scheduled` 或 `event`。
- `where`：范围约束，可含 `${参数名}` 占位。
- `params`：表单声明，每项为 `{name, label, required?, default?, enum?[], placeholder?}`。
- `skill`：引用的技能名，必须存在于 `.claude/skills/`。

注册时的强制校验：

- `id` 只允许 `a-z0-9_-`，`label` 不能为空。
- `agent_operability` 须为 `none` 或 `L1`–`L4`，规则同上。
- `params` 中每个 `${name}` 都必须在 `who`、`what`、`how` 或 `where` 中实际出现。
- 填写 `skill` 时，对应技能必须存在。

运行时，系统把表单值填入占位符，按「角色」「范围」「步骤」「产出」四段拼装后发给引擎。

## non-agentic 应用：本地 HTML 页面

页面写入 `.workbench/pages/<id>.html`（本机文件，会覆盖同名内置页）：

- 底色设为 `transparent` 以融入毛玻璃浮层；深色配色参考现有内置页面。
- 只做纯前端逻辑（计算、表单、SVG 或 Canvas 图表）；不要把数据发往外部域，不要用 `eval`，不要读取凭证。
- 实际触发功能时，可选调用 `window.parent.postMessage({type:'app-used'}, '*')` 记录使用次数。

## 注册应用

1. non-agentic 应用先写好 `.workbench/pages/<id>.html`。
2. 调用注册脚本。`<domain>` 必须是已存在的助理编号（用 `make-workspace` 创建）或 `_desktop`；助理不存在时先用 `make-workspace` 创建。

```bash
bash .claude/skills/make-app/scripts/register_app.sh <domain> <app.json 路径>
```

agentic 应用示例：

```json
{"id":"meeting-review","label":"会议回顾","desc":"整理指定日期的会议与待办","icon":"clipboard",
 "agentic":true,"agent_operability":"none",
 "agent_operability_reason":"通过会话执行，没有独立的可观察与操作界面","when":"manual",
 "who":"你是办公助理，只读检索日历和待办，不替用户修改外部状态。",
 "what":"按时间顺序列出会议、未完成待办和需要跟进的事项，并标注来源。",
 "how":"用已安装的日历与任务能力查询 ${date}，合并重复事项后输出。",
 "where":"目标日期=${date}。",
 "params":[{"name":"date","label":"日期","required":true,"placeholder":"2026-08-31"}]}
```

non-agentic 应用示例：

```json
{"id":"my-calc","label":"我的计算器","desc":"算个临时值","icon":"monitor","agentic":false,"page":"my-calc",
 "agent_operability":"none","agent_operability_reason":"尚未提供计算表单观察与输入适配"}
```

注册成功后会返回一个稳定不变的 `uid`（形如 `作者.短名.随机`），告知用户并记下：

- **更新已有应用：** 在 `app.json` 里带上原 `uid` 重新注册，会按 `uid` 就地更新并保留作者和创建时间；优化应用时用 `uid` 定位，不靠名称。
- **新建应用：** 不填 `uid`，注册时自动生成。

注册失败会返回具体报错，按提示修正 `app.json` 后重试。

## 数据与边界

- 应用产生的结果默认留在应用或原平台，不直接写入记忆文件。需要立即记下本轮要点时按 `journal` 技能发出请求；只有必须留在本机的敏感信息或禁止事项，才按 `memory` 技能写入。
- 应用不得保存凭证、账号标识、令牌、具名个人评价或其他不必要的个人信息。
- 本技能只在本机 `.workbench/` 下创建应用；如需纳入官方版本随安装包分发，另用 `contribute` 技能整理进 `caroline` 源码仓并经人工评审。

## 基本要求

- 不要替用户决定是否做成应用；先问清使用场景、输入输出、是否只读以及是否调模型。
- 一个应用只做一件事；与已有应用重复时优先改原有应用。
- `id` 用小写字母加短横线，`label` 用简短名称。
- `icon` 默认为 `monitor`，可选值：`zap bell shield clipboard activity layers list book monitor code memory`。
- 创建阶段只写 `.workbench/`，不直接改源码仓中的 `frontend/`。
