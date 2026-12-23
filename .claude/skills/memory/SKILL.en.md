---
name: memory
description: Read Caroline project memory and event logs, ask to save this turn's key points immediately, or keep sensitive information and prohibitions on this machine.
---

# memory

Assistant memory holds three parts only: conversation records and event logs saved automatically by the system, the current project situation in `notes/rollup-current.md`, and sensitive information and prohibitions kept only on this machine in `_sealed`. Do not modify the first two directly from the main session.

## Reading

Use these commands instead of opening files in `.memory/` directly:

```bash
python3 .claude/skills/memory/scripts/mem_read.py show --id <id>
python3 .claude/skills/memory/scripts/mem_read.py search <keyword> [more-keywords]   # all terms must appear
python3 .claude/skills/memory/scripts/mem_read.py search '"exact phrase"' other-term # single quotes preserve double quotes
python3 .claude/skills/memory/scripts/mem_read.py list [--tier sealed]
caroline-events query [--date YYYY-MM-DD | --since 7d] [--q <keywords>]
caroline-events trace --task <task-id>
caroline-events claims --workflow <assistant-id>      # item states in project memory and what settled them
```

The session context already includes the current assistant's project memory, update time, and lookup id. It reflects past records only, not live state or authorization to act. Use `mem_read.py show` when it is missing or needs checking against the latest copy, `mem_read.py search` to search project memory or `_sealed`, and `caroline-events query` for event logs and original evidence. Original conversations, event logs, and `_sealed` entries are not injected automatically. Confirm the task actually needs local sensitive content before reading it, strip unrelated personal information from output, and never leak it.

## Asking to save this turn's key points immediately

Routine recording happens automatically after each turn. Run the following only when the user asks to record something immediately or a correction or blocker must be saved right away:

```bash
python3 .claude/skills/journal/scripts/journal_append.py --request
```

The command only issues a request; the current session does not write the entry. When the user says "remember this" or "save this to memory", this is the step they mean, not `_sealed`. After the request, project memory updates only once the background rewrite finishes, so do not claim it is already saved there. If the command fails, say plainly that nothing was saved immediately; do not substitute the commands below.

## Saving sensitive content on this machine

Use these commands only for sensitive information or prohibitions that must stay on this machine long term. `_sealed` is not shown under Project memory and is not carried into later conversations; do not put project background, plans, or progress here:

```bash
python3 .claude/skills/memory/scripts/mem_add.py \
  --tier sealed --id <kebab-slug> --type user|feedback|project|reference \
  [--source "source"] [--gaps "what is still missing"] \
  --summary "one sentence" --body "body text"

python3 .claude/skills/memory/scripts/mem_update.py \
  --id <id> [--summary "one sentence"] [--source "source"] [--body "body text"|--body-stdin]

python3 .claude/skills/memory/scripts/mem_lint.py
```

Keep a stable id for the same subject; update the existing entry instead of creating duplicates. Put only verifiable conclusions in the body, not analysis, maintenance notes, or unrelated personal information.

## Limits

- Project progress, decisions, and user corrections are recorded into event logs by the system and then folded into project memory.
- Non-sensitive material stays on its original platform, in assistant files, or in formal documentation.
- This skill does not cover Git commits, releases, or syncing to external systems.
