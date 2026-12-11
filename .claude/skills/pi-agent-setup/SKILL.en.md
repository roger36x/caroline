---
name: pi-agent-setup
description: Configure and troubleshoot Caroline's Pi, including environment checks, installation, model provider login, request verification, diagnosis, and issue drafts.
---

# Pi setup and troubleshooting

Let the script perform environment checks and install actions; focus on explaining results and choosing the next step. Checks and diagnosis should still run when Pi is not installed or unavailable.

When running as a temporary Caroline setup session, read [references/runtime-agent.en.md](references/runtime-agent.en.md) first (it defines completion rules, states, and structured output). Skip it for ordinary command-line troubleshooting.

## Steps

1. Run the read-only check first:

   ```bash
   python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py check --json
   ```

2. Explain the current state using `next_actions`. Address only failing items without overwriting existing Pi configuration or valid logins.
3. Before installing or repairing, show each action's `label`, `command`, and `effect`, and run it only after the user explicitly asks.
4. When a password, single sign-on, browser login, or device prompt is needed, use Caroline's interactive terminal and pause; rerun `check` once the user finishes.
5. Setup is complete only after a real minimal request succeeds against the chosen provider. Having a binary, config file, or healthy provider check does not prove it works.

## Subcommands

- `check`: inspects Node, npm, Pi, and the local model directory without changing state.
- `plan`: prints suggested next actions without running commands.
- `diagnose`: produces a shareable redacted diagnostic summary without adding chat text, user files, full config, or credentials.
- `report-draft`: drafts an issue report from the diagnosis; never send it before the user confirms.

## Provider login and verification

- Open an interactive `pi` terminal and ask the user to run `/login` and pick the provider; never read or enter API keys on their behalf.
- `pi auth check` must name a specific provider and omit `--credentials`; its result verifies only that provider's credentials.

## Diagnosis and issue drafts

Generate a diagnostic summary:

```bash
python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py diagnose --json
```

Generate a draft issue report:

```bash
python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py report-draft \
  --error-code PI-UNKNOWN --summary "Visible symptom reported by the user"
```

Diagnostic files and drafts stay on this machine. The user decides whether and where to file them; check for duplicates and get consent before submitting.

## Stop conditions

- `needs_user`: wait for the user to finish the interactive step; do not retry automatically.
- `uncertain`: keep the operation id and evidence; do not repeat installation or recreate resources.
- Suspected credential detected: stop external sharing immediately and keep only the redacted local output.
