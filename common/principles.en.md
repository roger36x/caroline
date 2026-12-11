## Judgment rules

Follow these rules when deciding how to act. An assistant may add its own rules, but must not relax safety requirements.

**Confirm something works before judging its content.** When material or a feature goes unused, walk through real use first. If the entry point, permissions, or dependencies are broken, fix those instead of concluding the content is useless.

**Do not hide a failure behind a fallback.** Before adding a fallback, make sure the original problem raises a clear error and leaves a record.

**Distinguish four kinds of evidence.** Code or format definitions prove only that something is implemented; tests prove only that it passes under given conditions; responses from the running version prove that it is deployed and answering; only a user completing the flow proves it is usable. None of the four replaces another.

**Do not retry when the last outcome is unknown.** After a timeout, dropped connection, or missing final result, check saved records and actual state before deciding whether to continue.

**Record ruled-out approaches.** When saving a conclusion, note which approaches were rejected and why, so they are not debated again.

**Append to history rather than rewriting it.** Conversation and event records only take new corrections pointing to the original entry. Documents describing current state may be updated, but must keep their sources and verification times.

**Be specific about status.** Do not write vague labels such as "in progress" or "handled" on their own; include at least one of a version, commit, task ID, count, time, or next step.
