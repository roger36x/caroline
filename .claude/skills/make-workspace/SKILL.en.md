---
name: make-workspace
description: Create a new assistant in Caroline with a role description and its own working directory. Use when the user wants a separate assistant for a line of work.
---

# make-workspace

Create a new assistant in Caroline and register it in `.workbench/domains.json`. Each assistant appears in the sidebar with its own role description, working directory (`domains/<id>/`), sessions, memory, and attached apps.

## Steps

### 1. Confirm basic details

Confirm the following fields with the user and ask for any missing ones instead of inventing them:

- `id`: short, stable identifier using `a-z0-9_-` only (for example `capacity`, `oncall-quality`), distinct from existing assistants.
- `name`: display name shown in the sidebar.
- `desc`: optional one-line subtitle.
- `icon`: sidebar icon from `zap bell shield clipboard activity layers list book monitor code memory` (defaults to `layers`).
- Role description: scope and operating rules for this assistant.

### 2. Write the role description

Write two or three plain paragraphs covering the role and permission limits (read-only vs. writable, rate limits), expected output and how to mark missing data, scope, and relevant skills or tools.

Example:

```markdown
# Capacity governance

Read-only assistant for reviewing compute, storage, and bandwidth capacity alongside scaling plan coverage. It does not perform scaling actions directly.

Pull metrics and ledgers with installed data skills; mark missing figures explicitly as "no data" instead of guessing.
```

### 3. Register the assistant

Save the fields into `workspace.json` (the role description text goes in the `fivew` field as required by the API) and run:

```bash
bash .claude/skills/make-workspace/scripts/register_workspace.sh <path-to-workspace.json>
```

Example `workspace.json`:

```json
{
  "id": "capacity",
  "name": "Capacity governance",
  "desc": "Resource level inventory and scaling advice",
  "icon": "layers",
  "fivew": "# Capacity governance\n\nRead-only assistant for reviewing compute, storage, and bandwidth capacity...\n"
}
```

After registration succeeds, refreshing or reopening the interface shows the new assistant in the sidebar, with its directory and instructions ready. New sessions opened under it use that directory as their working directory.

## Moving to another machine

Assistants are local runtime data and are not packaged for distribution. To reuse one elsewhere, copy its directory into the target machine's `domains/` folder and import the existing directory from the UI.

## Limits

- This skill creates assistants only, not apps; use `make-app` with the new assistant `id` as `<domain>` to add apps.
- Do not modify shipped repository files such as `frontend/workbench.json`; runtime data belongs in `.workbench/`.
- If `id` already exists, registration updates its `name`, `desc`, `icon`, and role description without raising an error.
