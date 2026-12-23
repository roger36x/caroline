---
name: make-arrangement
description: Create a scheduled or manual arrangement in Caroline. Confirm what to run and when before creating it.
---

# Create an arrangement

Arrangements run directly on Caroline's current engine by default; no separate Agent is required first.

## Steps

1. Confirm from the conversation what should run each time and how it triggers; ask if required details are missing instead of guessing times.
2. Choose one of six trigger kinds:
   - `manual`: manual runs only, no time required.
   - `once`: runs once on a given date; requires `--date YYYY-MM-DD --time HH:MM` in the future.
   - `interval`: runs on a fixed interval; requires `--minutes 1..10080`, counting from save or resume.
   - `daily`: runs every day at local time `HH:MM`.
   - `weekdays`: runs on weekdays at local time `HH:MM`.
   - `weekly`: runs weekly on weekday `0` to `6` (`0` = Monday) at local time `HH:MM`.
3. Restate the task and schedule in one sentence and ask for confirmation before creating. If the user already supplied all details and asked to create it now in the same turn, proceed directly.
4. Run the script. Omit `--agent-id` by default so Caroline executes it:

```bash
python3 .claude/skills/make-arrangement/scripts/create_arrangement.py \
  --instruction "Summarize yesterday's project changes and list issues to handle" \
  --kind weekdays --time 09:00
```

Weekly example:

```bash
python3 .claude/skills/make-arrangement/scripts/create_arrangement.py \
  --name "Friday review" --instruction "Summarize this week's progress" \
  --kind weekly --weekday 4 --time 17:00
```

Each run is limited to 300 seconds by default. For work expected to take more than 5 minutes, such as releases, deployments, or batch jobs, set `--timeout` in seconds, from 60 to 3600, and mention it when restating the schedule. A run that exceeds the limit is terminated and completed operations are not rolled back; the instruction for such work should say to check the actual state first, then decide whether to continue, and never submit twice.

Times use the selected runtime's local time zone; if the user specifies another time zone, check the runtime time zone before converting. Report the name, execution mode, and schedule after success. Do not open a separate chat session for scheduled runs; results appear on the Arrangements page.

## Limits

- Pass `--agent-id` only when the user explicitly names an existing Agent or Feishu Bot. Check the id and runtime via `/workbench/lark-bot/agents`; never guess ids or create Agents on the user's behalf.
- Binding a Feishu Bot reuses its engine, directory, and context settings, while results return only to the Arrangements page and are not posted to Feishu automatically.
- Only the local Caroline API is supported currently; `--backend` selects a connected runtime.
