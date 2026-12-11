---
name: delete-app
description: Delete an app from a Caroline assistant or desktop. Deletion cannot be undone and requires previewing before confirmation; not for deleting a whole assistant.
---

# delete-app

Remove an app from an assistant or the desktop. This cannot be undone; always run the preview first and wait for confirmation.

## Scope

- An app can be attached to multiple assistants or the desktop (`targets`). Removing it from one location removes only that target; **the full app definition is deleted only when its last target is removed, or when removed from all locations**. The preview states which applies.
- Apps are identified uniquely by `uid` even when names match; locate by `uid` first, falling back to `id` only if `uid` is absent.

## Steps

1. Confirm which app (name or `uid`) to remove and from which location (assistant id or `_desktop`); if unsure, list them and ask the user to pick.
2. Run the preview without `--yes` and show the output, noting whether it removes only this target or deletes the entire definition.
3. Add `--yes` only after explicit user confirmation.

```bash
# Preview only, no changes
bash .claude/skills/delete-app/scripts/delete_app.sh <domain> <uid-or-id>
# Delete after confirmation
bash .claude/skills/delete-app/scripts/delete_app.sh <domain> <uid-or-id> --yes
```

Passing `*` as `<domain>` removes the app from every location and deletes its definition. Refreshing the panel hides it immediately.
