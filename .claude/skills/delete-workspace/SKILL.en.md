---
name: delete-workspace
description: Delete an assistant from Caroline. Deletion cannot be undone and requires previewing before confirmation; removes only the assistant entry, not individual apps inside it.
---

# delete-workspace

Delete an assistant entry from `.workbench/domains.json`. This cannot be undone; always run the preview first and wait for confirmation.

## Scope

- All assistants are runtime entries and can be deleted.
- Deletion **removes only the registry entry**; the assistant's directory (`domains/<id>/`) and past sessions are left untouched. If the user also wants files or sessions removed, state that separately and handle it only after separate confirmation.

## Steps

1. Confirm the assistant's name or id; if unsure, list the existing assistants and ask the user to pick.
2. Run the preview without `--yes` and show the output along with the note that directories and sessions remain intact.
3. Add `--yes` only after explicit user confirmation; otherwise stop at the preview.

```bash
# Preview only, no changes
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id>
# Delete after confirmation
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id> --yes
```

After deletion, refreshing or reopening the interface removes the assistant from the sidebar.
