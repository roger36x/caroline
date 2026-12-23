---
name: make-arrangement
description: 在 Caroline 中创建定时或手动安排。先确认执行内容和触发时间，再按说明创建。
---

# 创建安排

安排默认直接由 Caroline 当前引擎执行，不需要先建 Agent。

## 步骤

1. 从对话中确认“每次做什么”和触发方式；缺少必要信息时继续询问，不猜测时间。
2. 触发方式从以下六种中选一种：
   - `manual`：仅手动运行，不需要时间。
   - `once`：指定日期运行一次，需要 `--date YYYY-MM-DD --time HH:MM`，且必须是未来时间。
   - `interval`：按固定间隔运行，需要 `--minutes 1..10080`，从保存或恢复时起算。
   - `daily`：每天运行，需要本地时间 `HH:MM`。
   - `weekdays`：工作日运行，需要本地时间 `HH:MM`。
   - `weekly`：每周运行，需要星期 `0` 至 `6`（周一为 `0`）和本地时间 `HH:MM`。
3. 创建前用一句话向用户复述执行内容和触发时间并确认；如果用户已在同一轮给全信息并要求立即创建，可直接执行。
4. 调用脚本创建。默认不传 `--agent-id`，由 Caroline 直接执行：

```bash
python3 .claude/skills/make-arrangement/scripts/create_arrangement.py \
  --instruction "汇总昨天的项目变化，列出需要处理的问题" \
  --kind weekdays --time 09:00
```

每周示例：

```bash
python3 .claude/skills/make-arrangement/scripts/create_arrangement.py \
  --name "周五回顾" --instruction "汇总本周进展" \
  --kind weekly --weekday 4 --time 17:00
```

单次执行默认最多 300 秒。发布、部署、批量处理等预计超过 5 分钟的任务，用 `--timeout` 设置秒数，范围 60 至 3600，并在复述时一并说明。任务超时会被终止，已完成的操作不会撤销；这类任务的执行内容应写明：先核对实际状态，再决定是否继续，不重复提交。

时间按所选运行端的本地时区解释；用户指定其他时区时，先核对运行端时区再换算。创建成功后报告名称、执行方式和触发时间。不要为定时任务另建聊天会话，运行结果显示在安排页。

## 边界

- 只有用户明确指定现有 Agent 或飞书 Bot 时才传 `--agent-id`。先通过 `/workbench/lark-bot/agents` 核对编号和运行端，不猜测编号，也不代用户创建 Agent。
- 绑定飞书 Bot 时复用其引擎、目录与上下文配置；运行结果只回到安排页，不会自动发往飞书。
- 当前只支持本机 Caroline API，`--backend` 用于指定已连接的运行端。
