---
name: contribute
description: Move a Caroline app or skill already verified on this machine into the product source for a future release. Prepares changes and checks only; never commits, pushes, publishes, or restarts automatically.
---

# contribute

Move a reusable local app or skill into the `caroline` source repository so it ships with future releases.

## Destinations

- **App:** add the entry to `desktopApps` in `frontend/workbench.json`, and place pages, icons, and assets in the matching `frontend/` directories.
- **Skill:** place the full directory under `.claude/skills/<name>/`, including `SKILL.en.md`.
- **Excluded:** assistants, sessions, memory, and project bindings are user runtime state and do not go into the repository.

## Steps

1. Locate the app by `uid` in runtime state, or the skill in the skills directory; confirm it has been used in practice and is not a placeholder.
2. Find the `caroline` source repository: prefer the current Git root, then `CAROLINE_SOURCE`, then `~/work/caroline`.
3. Check the working tree. Edit only the files needed for this change; uncommitted edits may belong to the user or another session, so never overwrite them or stage the whole tree.
4. Keep the migration minimal: preserve the app's `id`, `uid`, and page contract; pin dependencies and keep builds reproducible. If an official app with the same `id` already exists, update it in place by `uid` rather than adding a duplicate.
5. Scan for credentials, personal absolute paths, judgments about named individuals or organizations, and compliance-sensitive content. Stop immediately on any hit; do not bypass the check.
6. Run matching checks:
   - App: run `python3 scripts/check_frontend.py` and `node --check` on edited JS; run `bash scripts/dev/build-builtin-apps.sh` when touching Excalidraw, Monaco, or Reader.
   - Skill: verify valid frontmatter in both `SKILL.md` and `SKILL.en.md`, and run relevant tests (`test_grounding_wording.py`, `test_prompt_locale.py`, and any side-effect-free script tests).
7. Report the changed files, verification results, and items needing human review. Do not automatically commit, push, release, sync the runtime directory, or restart Caroline.

## Limits

Third-party Git packages installed through pkgstore are separate from built-in product assets. Merging into the source repository enters Git history and affects every new install, so human review is required. When parallel edits exist in the working tree, prefer isolated files or minimal patches; pause on a file if you cannot be sure you will not overwrite another session's work.
