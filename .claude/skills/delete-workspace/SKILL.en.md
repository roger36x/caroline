---
name: delete-workspace
description: Delete an assistant from Caroline. The assistant moves to Settings › Deleted assistants and can be restored; always preview before confirming. Not for deleting individual apps inside it.
---

# delete-workspace

Move an assistant from `.workbench/domains.json` into the deleted-assistants archive. Always run the preview first and wait for confirmation.

## Scope

- All assistants are runtime entries and can be deleted.
- Deletion **only moves the entry into the archive**; the assistant's directory (`domains/<id>/`), past sessions and project memory are kept and can be restored from Settings › Deleted assistants.
- Permanently deleting conversations, folders and memory cannot be undone and is done only by the user in Settings › Deleted assistants; this skill never does it.

## Steps

1. Confirm the assistant's name or id; if unsure, list the existing assistants and ask the user to pick.
2. Run the preview without `--yes` and show the output, noting that the folder, conversations and memory are kept and the assistant can be restored in Settings.
3. Add `--yes` only after explicit user confirmation; otherwise stop at the preview.

```bash
# Preview only, no changes
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id>
# Delete after confirmation
bash .claude/skills/delete-workspace/scripts/delete_workspace.sh <id> --yes
```

After deletion, refreshing or reopening the interface removes the assistant from the sidebar and lists it under Settings › Deleted assistants.
