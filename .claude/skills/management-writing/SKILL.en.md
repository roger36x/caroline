---
name: management-writing
description: Draft management-facing weekly or biweekly reports, set OKRs, and write OKR reviews. The general method lives in this skill; business areas, length, sources, and scoring rules come from a local preferences file. Use when the user asks for a status report, OKR draft, or OKR retrospective.
---

# management-writing

Covers three kinds of management writing: weekly or biweekly reports, OKR setting, and OKR reviews. This file holds only the general method. Team-specific areas, length, sources, and scoring rules belong in a local preferences file, never in this skill or any Git repository.

## 1. Before Writing

1. **Load local preferences.** Look in order at the file named by `CAROLINE_MANAGEMENT_WRITING_PREFS`, then `~/.config/caroline/management-writing.md`. See [preferences.template.en.md](preferences.template.en.md) for the format. If none exists, draft with the template defaults, say so on delivery, and ask whether to save them as local preferences.
2. **Confirm the mode.** If it is unclear whether the user wants a report, an OKR draft, or an OKR review, ask once. Do not mix modes.
3. **Check the material.** Use only what the user provides and the sources listed in the preferences file. Mark missing, stale, or conflicting information as "to confirm" instead of filling it in.
4. **Follow the last approved version.** If the preferences or the user point to the previous final draft, read it first and keep its structure, tone, and terms; update only the content.

## 2. Shared Rules

- **Lead with the conclusion.** Every item opens with one bold conclusion, followed by supporting data and impact.
- **Report results, not process.** Write only this period's increments, milestones, key blockers, and support needed. Leave out meetings, discussions, and debugging history.
- **Keep data consistent.** Compare numbers from the same period; distinguish new from cumulative and estimated from actual; state units and denominators.
- **Record data sources.** Put each number's source, time range, and definition in a separate "Data sources and definitions" note delivered with the draft, not in the body.
- **Never invent.** Numbers, scores, and dates without support are marked "to confirm". State inferences as inferences.
- **No sensitive content.** The body contains no individual performance judgments, unannounced personnel information, or credentials.

## 3. Mode 1: Weekly or Biweekly Report

**Audience**: management, short on time, scanning by business area.

**Structure**:

```text
<Title: period + team or business>
1. <Area A>
   1. **<Conclusion>**: <data and this period's increment>; <impact or next step>.
   2. ...
2. <Area B>
...
(Optional) Support needed: <blocker + specific request + expected date>
```

**Method**:

1. Take the number of areas, items per area, and total length from the preferences file; otherwise use the template defaults.
2. Pick only the most important progress per area: new results, milestones reached, and blockers that affect delivery. Skip anything unchanged since the last report.
3. For special projects, use the latest status. When sources disagree on timing, use the newer one and record the choice in the note.
4. Measure the length with `python3 .claude/skills/management-writing/scripts/count_chars.py <file>`. If it runs long, cut process description and secondary data, not conclusions.

## 4. Mode 2: OKR Setting

**Objective (O)** states the change you want: how the business or users will be different, not an activity.

**Key Result (KR)** states an objectively verifiable outcome: a metric, baseline, target, and acceptance definition, so that at the deadline it is clear whether it was met.

**Method**:

1. Usually 3–5 Os with 3–5 KRs each. Explain any deviation; do not split or merge items just to hit the range.
2. Check each KR: it is an outcome, not a task ("ship feature X" is a task; "raise metric Y from A to B" is an outcome); it has a baseline, target, and definition; it can be judged at the deadline. Where any of these is missing, write "To confirm: missing …".
3. Check each O: if every KR is met, does that show the O was achieved? If not, name the missing kind of result, then add a KR or narrow the O.
4. Output format:

```text
O1: <the change you want>
  KR1: <metric> from <baseline> to <target>, definition: <…>
  KR2: …
  Coverage check: <whether meeting all KRs shows the O is achieved; gaps>
```

Writing the draft into an OKR system requires the user's confirmation and a separate tool. This skill does not write to it.

## 5. Mode 3: OKR Review

**Basis**: the OKRs as set at the start of the period. Do not rewrite goals to match mid-period changes; describe any changes separately.

**Structure**: one section per area, each with a four-column table, followed by milestone and metric details.

```text
## <Area>
| Original OKR | Went well | Fell short | Score |
|---|---|---|---|
| O1: … / KR1: … | <result and evidence> | <gap and cause> | <score> (suggested) |

Milestones and metrics:
- <milestone or metric>: target <…>, actual <…>, definition <…>
```

**Method**:

1. Keep each cell to one or two sentences covering result, gap, and cause. Do not expand the review into a complex form or turn it into a progress report.
2. Score with the rules and weights in the preferences file. Without rules, give no score and write "To confirm: missing scoring rules".
3. Label every score you compute as "suggested". Only scores the user provides are official. Put weights and calculations in the note.
4. If a KR has no supporting data, its score is "to confirm"; do not score by impression.

## 6. Delivery

Deliver three parts:

1. The draft body.
2. Data sources and definitions: source, period, new or cumulative, estimated or actual, for every number.
3. Open items: missing material, baselines, or scoring rules, and choices the user must make.

Save drafts to the current assistant's artifact directory (`caroline-artifact dir`) with the mode and period in the file name. Get the user's confirmation before sending, publishing, or writing to any external system.

## Examples

[examples/](examples/) contains a complete sample for each mode. All data is fictional and only illustrates structure and style. The samples are in Chinese; the same rules apply to English drafts.
