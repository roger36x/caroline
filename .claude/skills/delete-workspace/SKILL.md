---
name: delete-workspace
description: 从 Caroline 中删除一个助理。删除无法撤销，必须先预览再确认；只删除助理条目，不用于删除其中的单个应用。
---

# delete-workspace

从 `.workbench/domains.json` 中删除一个助理条目。该操作不可撤销，必须先预览再确认，不能跳过预览。

## 删除范围

- 所有助理均保存在运行态注册表中，均可删除。
- 删除**只移除注册表条目**，不会删除该助理的独立目录（`domains/<id>/`）和历史会话。如果用户希望连同目录或会话一并清理，单独说明并另行确认，不要默认删除数据。

## 步骤

1. 明确要删除的助理名称或编号；不确定时先列出全部助理让用户指认。
2. 运行预览命令（不带 `--yes`），向用户展示将删除的条目以及“目录和会话保留不动”的提示。
3. 收到用户明确确认后，再加 `--yes` 执行删除；未明确确认前停在预览。

```bash
# 预览，不执行删除
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id>
# 用户确认后删除
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id> --yes
```

删除完成后，刷新或重新进入界面，该助理即从左侧栏移除。
