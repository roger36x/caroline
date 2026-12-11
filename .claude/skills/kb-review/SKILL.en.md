---
name: kb-review
description: Read-only check before committing documentation, verifying factual basis, location, duplication, and sensitive information. Gives advice only without editing files or committing.
---

# kb-review

Run a final read-only check before documentation enters Git history.

## Checks

1. **Scope:** keep only verifiable statements; put step-by-step procedures in the matching skill or user guide, and keep project judgments in project memory.
2. **Location:** Caroline product docs go in `caroline-docs/` or `docs/`; business-specific content stays in its own formal source; user-specific notes do not enter Git.
3. **Evidence:** verify item by item that sources directly support the text. When a source is unavailable, outdated, or only partial, narrow the claim and note the missing evidence.
4. **Duplication:** compare with existing docs and the target source; when content overlaps, update the existing formal entry instead.
5. **Sensitive information:** remove or rewrite credentials, personal identifiers, evaluations of named individuals, and compliance-sensitive details first.

## Output format

```text
Checked: <file or entry>
Factual basis: pass / issue
Location: pass / suggested change
Duplication: none / existing entry
Sensitive information: none / needs handling
Conclusion: ready for review / revise first
```

This check does not commit, push, open merge requests, publish, or write memory.
