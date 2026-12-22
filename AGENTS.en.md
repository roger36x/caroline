# Caroline Working Rules

## Data and security

- Any model source may be used, but never send personal data or other compliance-restricted data to external models or services not authorized to receive it. When individual user data is not needed, query only results without identifying information or summary totals; if that is not possible, refuse.
- Do not write compliance-sensitive content, or judgments about organizations or named individuals, into this repository; treat Git history as visible to other collaborators.
- Never put API keys, tokens, or other credentials in the repository, logs, command arguments, or release packages. Keep only placeholders in configuration and store credentials in controlled directories on this machine.

## Shared changes and restarts

- Restarting the backend interrupts running turns; never restart without the user's explicit consent. Do not repeat an external operation whose outcome has not been confirmed.
- Before running `sync-home`, committing shared changes, or restarting, check every change, the staging area, and related sessions in the shared working tree; never overwrite or include another session's unfinished edits.
- After the user agrees to a restart, read `/caroline-probe` first. If `supervised` is not `true`, install the new native shell from outside Caroline, reopen it, and confirm `supervised` is `true` before continuing; never let an old version upgrade itself.
- If `supervised` is `true`, run `bash caroline/bin/caroline sync-home` from the source repository root, then run `"$HOME/.local/share/caroline/home/caroline/bin/caroline-restart" --detach --yes --note "what to do afterwards"`. After recovery Caroline automatically notifies you and every other interrupted conversation to continue; do not message them one by one, and step in manually only when the returned `resume.ok` is not `true`. Leave the restart to the native shell; do not use launchd, nohup, process scanning, or manual signals.
