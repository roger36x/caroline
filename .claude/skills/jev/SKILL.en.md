---
name: jev
description: Call TypeSafe's Jev decision model via OpenRouter for probability-weighted yes/no, single-choice, or ordered-score verdicts, several per request (~1-2s, ~$0.00002). Best for classification, routing, and screening; not for reasoning, calculation, or fact-checking.
---

# jev

Jev only decides and generates no prose: pass the current state and described questions, and it returns selections with probabilities. Developer notes are in `docs/jev.md`.

## When to use it

- Classification and routing: categorizing feedback, assigning ownership, deciding whether human review is needed.
- Yes/no questions, single choice, and ordered scales such as urgency.
- First-pass screening that a person or full reasoning model still checks afterward.

Do not use it for questions requiring reasoning, calculation, multi-step judgment, or fact-checking; decisions with direct external effects; or open-ended questions without fixed options.

## Data boundary

`state` and the questions are sent to OpenRouter and TypeSafe. Send only the minimum required for the verdict; never send personal information, credentials, or compliance-restricted data, and skip the call if that cannot be avoided. Requests over 40,000 characters fail without truncation, so extract the relevant slice first.

## Usage

A single-choice question can use command-line shorthand:

```bash
python3 .claude/skills/jev/scripts/jev_decide.py --question "Which category is this feedback? Feedback: Chinese text turns into boxes when exporting PDF." \
  --option bug --option suggestion --option question [--state-file material.txt]
```

The full form reads JSON from standard input and can ask multiple questions in one request:

```bash
printf '%s' '{
  "state": {"ticket": "Chinese text turns into boxes when exporting PDF"},
  "questions": {
    "is_bug":  {"type": "noul",   "instructions": "Is this a software defect?",
                "criteria": {"true": "Describes abnormal behavior", "false": "A question or suggestion"}},
    "team":    {"type": "choice", "instructions": "Which team owns it?",
                "criteria": {"export": "Export and printing", "editor": "Editor", "account": "Accounts"}},
    "urgency": {"type": "score",  "instructions": "How urgent?",
                "criteria": ["Fix in the next release", "Fix this week", "Fix now"]}
  }
}' | python3 .claude/skills/jev/scripts/jev_decide.py --json -
```

- `state`: an object or text providing the basis for the verdict.
- `criteria` for `noul` accepts only `true` and `false`; `choice` needs at least two `"option": "description"` pairs; `score` needs at least two ordered levels.
- `--dry-run`: validates and prints the request body without network access or credentials.

## Reading results

- `noul`: probability of "yes" on 0-1. Near 0.5 means uncertain, not "moderate".
- `choice`: `choice` is the chosen option, `probabilities` gives each option's probability, and `confidence` reflects how concentrated they are.
- `score`: probability-weighted position where 0 is the first level; `legend` lists all levels.
- `usage.cost`: call cost in US dollars, billed on input only.

Probabilities are not calibrated to your data, and Jev often returns 1 for clear cases. For automatic routing, choose thresholds from labeled samples based on error cost rather than round numbers chosen by feel; send anything below threshold to full reasoning or a human.

## Failures

Incomplete input, missing credentials, unreachable OpenRouter, or server rejection returns exit code 1 with `{"error": …}`. Only the error category or HTTP status is printed, never server text that could echo credentials. Credentials come from `OPENROUTER_API_KEY` or Pi's openrouter login, and proxy settings follow `httpProxy` in Pi settings. The script never falls back to another model automatically.

The script refuses all HTTP redirects so credentials are never forwarded elsewhere. Responses must pass schema validation on question types, options, probabilities, and usage; otherwise an error is returned rather than a verdict.

Each successful call logs numeric usage to the Caroline usage store under category `jev`. A logging failure prints a clear warning without discarding the returned verdict.
