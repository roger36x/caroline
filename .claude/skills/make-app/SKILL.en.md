---
name: make-app
description: Turn a working procedure from the current session into a Caroline app attached to an assistant or the desktop. Use when the user explicitly asks to make it an app.
---

# make-app

Package a verified procedure from the current session into a reusable Caroline app attached to an assistant or the desktop.

## Two kinds of app

- **agentic (model-backed):** defines fixed steps via 5W fields and a parameter form, run by a model.
- **non-agentic (local page):** a deterministic local HTML page that runs without calling a model, suited to calculators, dashboards, or utility pages.

## Agent operability (required for every app)

Whether an app calls a model is independent of whether an Agent can operate it programmatically. Every `app.json` must declare `agent_operability`:

- `none`: no structured control in this version; must also supply a specific `agent_operability_reason` naming the missing observation or action adapter, rather than defaulting to `none` for convenience.
- `L1`: can be opened and observed.
- `L2`: adds local, reversible edits.
- `L3`: adds external writes gated by user confirmation.
- `L4`: adds background execution, event waits, and recovery.

Choosing `L1`–`L4` requires a matching `agent_control` following `caroline-docs/reference/app-control.md` and `schemas/agent-control.schema.json`. Never expose arbitrary JavaScript, credentials, or sensitive values to the model. Registration rejects missing choices, `none` without a reason, or mismatched levels.

## Agentic apps: 5W fields

Required: `who`, `what`, `how`. Optional: `when`, `where`, `params`, `skill`:

- `who`: role and constraints (for example, read-only lookup and rate limits).
- `what`: expected output, format, and labels.
- `how`: fixed steps, which may reference skill commands and use `${param}` placeholders.
- `when`: trigger mode, `manual` (default), `scheduled`, or `event`.
- `where`: scope constraints, optionally using `${param}` placeholders.
- `params`: form fields, each `{name, label, required?, default?, enum?[], placeholder?}`.
- `skill`: referenced skill name, which must exist in `.claude/skills/`.

Registration validation rules:

- `id` uses `a-z0-9_-` only; `label` is non-empty.
- `agent_operability` must be `none` or `L1`–`L4` under the rules above.
- Every `${name}` in `params` must appear in `who`, `what`, `how`, or `where`.
- If `skill` is set, that skill must exist.

At runtime, form inputs fill the placeholders and are assembled into Role, Scope, Steps, and Output sections for the engine.

## Non-agentic apps: local HTML page

Write the page to `.workbench/pages/<id>.html` (local; overrides any built-in page with the same name):

- Set the background to `transparent` to blend with the frosted overlay, matching existing pages for dark text contrast.
- Keep it client-side (calculations, forms, SVG, or Canvas); do not send data to external domains, call `eval`, or read credentials.
- Optionally call `window.parent.postMessage({type:'app-used'}, '*')` when real use occurs to track usage counts.

## Registration

1. For non-agentic apps, write `.workbench/pages/<id>.html` first.
2. Run the registration script. `<domain>` must be an existing assistant id (created via `make-workspace`) or `_desktop`; create the assistant first with `make-workspace` if it does not exist.

```bash
bash .claude/skills/make-app/scripts/register_app.sh <domain> <path-to-app.json>
```

Example agentic `app.json`:

```json
{"id":"meeting-review","label":"Meeting review","desc":"Summarize meetings and to-dos for a date","icon":"clipboard",
 "agentic":true,"agent_operability":"none",
 "agent_operability_reason":"Runs through a session; there is no separate observable and operable interface","when":"manual",
 "who":"You are an office assistant. Read calendars and to-dos only; do not change external state for the user.",
 "what":"List meetings, open to-dos, and follow-ups in time order, with their sources.",
 "how":"Query ${date} with the installed calendar and task capabilities, merge duplicates, then output.",
 "where":"Target date=${date}.",
 "params":[{"name":"date","label":"Date","required":true,"placeholder":"2026-08-31"}]}
```

Example non-agentic `app.json`:

```json
{"id":"my-calc","label":"My calculator","desc":"Work out a quick value","icon":"monitor","agentic":false,"page":"my-calc",
 "agent_operability":"none","agent_operability_reason":"No observation or input adapter for the calculator form yet"}
```

Successful registration returns a stable `uid` (`author.shortname.random`). Report and retain it:

- **Updating an existing app:** include the original `uid` in `app.json` and register again to update in place while preserving author and creation time. Locate existing apps by `uid`, not by name.
- **Creating a new app:** omit `uid` so one is generated automatically.

Fix `app.json` according to any returned validation error and register again.

## Data and limits

- App outputs stay in the app or original platform rather than being written directly to memory files. Use `journal` if this turn's key points must be saved immediately, and `memory` only for local sensitive entries or prohibitions.
- Apps must not store credentials, account identifiers, tokens, evaluations of named individuals, or other unnecessary personal data.
- This skill creates local apps under `.workbench/` only. To ship an app in official releases, move it into the `caroline` repository with `contribute` for human review.

## Basics

- Do not decide to build an app on the user's behalf; first confirm the scenario, inputs, outputs, and whether it is read-only or calls a model.
- Keep one app focused on one job; update an existing app instead of duplicating it.
- Use lowercase hyphenated `id` values and short `label` names.
- `icon` defaults to `monitor`; allowed values: `zap bell shield clipboard activity layers list book monitor code memory`.
- Write only under `.workbench/` during creation; do not edit `frontend/` directly.
