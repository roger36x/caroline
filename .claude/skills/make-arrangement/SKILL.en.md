---
name: make-arrangement
description: Create a scheduled or manual arrangement in Caroline. Confirm what to run and when before creating it.
---

# Create an arrangement

An arrangement is a scheduled message: at the set time it is sent to a conversation as the user, and that conversation carries it out. Arrangements you create do not trigger until the user confirms them on the Arrangements page.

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
4. Choose the recipient. The default is the current conversation; `--session <id>` sends to another one (check the id with `caroline-msg list`); `--new-session-in <assistant id>` starts a new conversation under that assistant each time, for work that needs no earlier context. Then run the script:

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

If the conversation is busy, the message waits, and only one per arrangement is kept. For time-sensitive work, set `--expire-minutes` to limit the wait; after that it is dropped.

The instruction must make sense on its own: say what to do, where to look, and when to stop. For releases, deployments, and similar work, say to check the actual state first and never submit twice.

Times use this machine's time zone; convert if the user specifies another. After creating, report the name, recipient, and schedule, and ask the user to open it from "Schedules" in the information panel to the right of the conversation and choose "确认并启用" (confirm and enable). Do not say the arrangement is active before that.

## Limits

- Never stand in for the user's confirmation, with the page request marker or by any other means.
- Editing a confirmed arrangement requires the user to confirm it again.
- Do not guess conversation or assistant ids; ask when they are ambiguous.
