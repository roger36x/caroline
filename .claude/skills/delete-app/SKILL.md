---
name: delete-app
description: 从 Caroline 助理或桌面中删除一个应用。删除无法撤销，必须先预览再确认；不用于删除整个助理。
---

# delete-app

从助理或桌面移除一个应用。该操作不可撤销，必须先预览再确认，不能跳过预览。

## 删除范围

- 同一个应用可以挂在多个助理或桌面上（`targets`）。从单个位置移除时只去掉这一处；**当最后一个挂载位置被移除，或指定从全部位置移除时，才会删除整条应用定义**。脚本预览会标明属于哪一种情况。
- 应用按 `uid` 唯一识别，同名不会冲突；优先用 `uid` 定位，没有 `uid` 时再用 `id`。

## 步骤

1. 明确要删除的应用（名称或 `uid`）及所在位置（助理编号或 `_desktop`）；不确定时先列出来让用户指认。
2. 运行预览命令（不带 `--yes`），把结果展示给用户，说明是仅从当前位置移除还是整条删除。
3. 收到用户明确确认后，再加 `--yes` 执行删除。

```bash
# 预览，不执行删除
bash .claude/skills/delete-app/scripts/delete_app.sh <domain> <uid或id>
# 用户确认后删除
bash .claude/skills/delete-app/scripts/delete_app.sh <domain> <uid或id> --yes
```

`<domain>` 传 `*` 表示从所有位置移除并删除整条定义。删除完成后，刷新面板即不再显示该应用。
