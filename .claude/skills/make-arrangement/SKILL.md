---
name: make-arrangement
description: 在 Caroline 中创建定时或手动安排。先确认执行内容和触发时间，再按说明创建。
---

# 创建安排

安排是定时留言：到点以用户身份把指令发给一个会话，由该会话执行。你创建的安排须由用户在安排页确认后才会触发。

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
4. 选择接收方：默认发给当前会话；`--session <会话号>` 发给其他会话，会话号用 `caroline-msg list` 核对；`--new-session-in <助理标识>` 每次在该助理下新开会话，适合不需要前文的任务。然后调用脚本：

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

会话忙时留言会等待，同一安排只保留一条。有时效的任务用 `--expire-minutes` 设置最多等待的分钟数，超时作废。

执行内容要能独立读懂：写明做什么、查哪里、做到什么程度停下。涉及发布、部署等操作时，写明先核对实际状态，不重复提交。

时间按本机时区解释；用户指定其他时区时先换算。创建后报告名称、接收方和触发时间，并请用户到「安排 → 本地」点「确认并启用」。未确认前不得说安排已生效。

## 边界

- 不得用页面请求标记或其他方式代替用户确认。
- 修改已确认的安排后，需要用户重新确认。
- 不猜测会话号或助理标识；有歧义时先问用户。
