# 安排调度

安排是定时留言：到点把一条指令发给一个会话。执行、权限、审批、重启续接和历史都归该会话，安排不另起执行进程。

## 声明

[API](../caroline/lib/arrangement/api.py) 提供 `/workbench/arrangements` 的增改删、confirm、run、toggle 及记录查询。声明由 [scheduler.py](../caroline/lib/arrangement/scheduler.py) 校验。

| kind | 主要字段 |
| --- | --- |
| manual | 无时间字段 |
| once | date、time |
| interval | minutes，1–10080 |
| daily、weekdays | time |
| weekly | time、weekday，周一为 0 |
| custom | unit 为 day/week/month；every、start_date、time；按需 weekdays、end_date |

时间格式 HH:MM，日期 YYYY-MM-DD；计算使用本机时区。这里不是任意 cron 表达式接口。

`target` 为 `{mode: session, session_id}` 或 `{mode: new, domain}`，只支持 Shepherd 会话。`expire_minutes` 为等待上限，0 表示一直等。

## 用户身份与确认

到点的指令作为普通用户消息进入会话，显示为用户气泡，不带跨会话留言的边界说明。因此只有 `confirmed` 的安排会触发：

- 页面请求带 `X-Caroline-Settings: 1` 且同源，创建和修改即视为用户确认。
- 脚本与助理的请求不带该标记，创建后等待确认；它们改动指令、目标或时间会撤销已有确认。排队中的留言在发送前再次核对。
- 其他网站的写请求被拒绝。

该标记不能防御同一系统账号下刻意伪造请求的本机进程，这类进程本来就能直接调用发消息接口。

## 投递与状态

到点先推进 `next_at` 再写入一条 `waiting` 记录。同一安排最多一条等待中的记录，再次到点只累计 `skipped`。会话空闲且用户没有待发消息时才发送，判断与跨会话留言共用 [peer_slots.py](../caroline/lib/peer_slots.py) 的 `idle`。

请求编号固定为 `schedule_<记录号>`，由会话的持久回执去重；发送后、落盘前退出，重启后只跟进结果，不会再发一次。状态只取自回执：`running` 为已送达，`succeeded` 仅对应正常完成，`unknown` 为结果待核对。计划内重启打断的回合由[重启续接](restart-policy.md)继续，对应记录仍为未完成。

[store.py](../caroline/lib/arrangement/store.py) 原子写入 `.workbench/arrangements.json` 与 `arrangement-runs.json`，后者上限 200 条。没有 `target` 的旧安排在启动时移入 `arrangements-legacy.json`，不再触发。

系统安排通过各自维护模块呈现，不能将其与普通时间调度记录视为同一数据源。

依据：[投递回归](../caroline/tests/test_scheduled_messages.py)、[时间规则回归](../caroline/tests/test_arrangement_scheduler.py)、[API 回归](../caroline/tests/test_arrangement_api.py)、[前端入口](../caroline/tests/test_frontend_arrangements.py)。
