---
name: journal
description: Ask Caroline to save this turn's key points immediately when the user asks to record something now or a correction or blocker must be saved right away.
---

# journal

Normally Caroline saves key points automatically after each turn. Run the following only when the user explicitly asks to record something immediately, or a correction or blocker cannot wait:

```bash
python3 .claude/skills/journal/scripts/journal_append.py --request
```

The command only issues a save request for this turn and takes no text. Do not edit memory files directly or write the saved entry from the current session.

Older records and project memory are updated periodically by the system; routine work does not require manual file cleanup.
