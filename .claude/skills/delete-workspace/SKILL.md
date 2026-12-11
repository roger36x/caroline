---
name: delete-workspace
description: 从 Caroline 中删除一个助理。删除后助理进入「设置 › 已删除助理」，可以恢复；必须先预览再确认，不用于删除其中的单个应用。
---

# delete-workspace

把一个助理从 `.workbench/domains.json` 移入已删除助理归档。必须先预览再确认，不能跳过预览。

## 删除范围

- 所有助理均保存在运行态注册表中，均可删除。
- 删除**只把登记移入归档**，该助理的独立目录（`domains/<id>/`）、历史会话和项目记忆都保留，可在「设置 › 已删除助理」中恢复。
- 彻底删除会话、目录和记忆不可撤销，只在「设置 › 已删除助理」中由用户本人操作；本技能不执行彻底删除。

## 步骤

1. 明确要删除的助理名称或编号；不确定时先列出全部助理让用户指认。
2. 运行预览命令（不带 `--yes`），向用户展示将删除的条目，并说明目录、会话和记忆保留、可在设置中恢复。
3. 收到用户明确确认后，再加 `--yes` 执行删除；未明确确认前停在预览。

```bash
# 预览，不执行删除
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id>
# 用户确认后删除
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id> --yes
```

删除完成后，刷新或重新进入界面，该助理即从左侧栏移除，并出现在「设置 › 已删除助理」中。
