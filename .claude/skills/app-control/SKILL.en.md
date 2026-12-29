---
name: app-control
description: Operate Caroline's built-in browser to open and read pages, fill forms, click, press keys, and take screenshots. Uses an isolated page without user identity by default; obtain user consent before using login state.
---

# App Control

Use the `app-control` CLI to operate Caroline's built-in browser and controlled windows; the runtime enforces leases, permissions, idempotency, and receipts. Never call `/host/*` endpoints directly, inject arbitrary JavaScript, or attempt to read the host token.

## Opening or claiming a page

- **Open an isolated page (default):** Run `app-control open <url>` to open and hold an isolated tab without user prompts. It uses separate storage with no user cookies or intranet single sign-on, suitable for public research, docs, and public forms.
- **Open with login state:** Run `app-control open <url> --with-identity` only when the task needs an authenticated session. Caroline prompts the user on the first visit and remembers approval for that site for one day; authorized sites are hidden from the model and managed in Caroline settings. If denied, do not retry in a loop or switch to an isolated tab to bypass login.
- **Claim an existing user tab:** When the user wants you to work on a tab they already opened, ask them to click "Hand to Agent" first, then run `app-control claim`. This gates acting under the user's identity and must be user-initiated.

## Core workflow

1. **Probe runtime and tabs:** Run lightweight `app-control probe` first to check runtime/host readiness and feature flags (such as `host.observe_after`), and `app-control tabs` to list tabs held by this session; run `app-control list` only when you need full app manifests and action parameter schemas.
2. **Acquire a lease:** Open a new tab with `app-control open`, or wait for "Hand to Agent" and run `app-control claim`. If told no delegation exists, stop and ask the user to click the button.
3. **Inspect page structure:** Run `app-control inspect document` for a structured node tree (`role`, `name`, `states`, `state_sources`, `selected_values`, `frame_id`, and modal/menu/popover stacks). It reads after main-document commit and waits up to 3 seconds by default for document stability (`settle_ms` defaults to `3000`; `settle_ms: 0` skips only stability waiting, not navigation checks). `settled: true` indicates load completion with two consecutive matching samples of URL, document identity, and node count in the same navigation epoch (a committed page may return `settled: false` if the wait budget expires), so avoid blind polling or inflating `max_nodes` immediately after `open` or navigation. Top-level `text` preserves line breaks for direct reading. `canvas`, `svg`, `video`, `audio`, and `iframe` appear with bounds to signal unreadable content that needs a screenshot instead. On large pages, narrow results with `--input '{"find":"keyword"}'`, `root_node_id`, or `include_offscreen`; if `truncated` is true, raise `max_nodes` or narrow the query. Pass the returned `observation_version` to subsequent actions, and inspect again if navigation or redraws invalidate it.
4. **Perform interactions:** Use `app-control act <action> --input '<JSON>' --expected-version <version>` for `fill`, `select`, `type`, `hover`, `scroll`, `dblclick`, `check`, `uncheck`, `focus`, and `blur`, and `drag` with `source` and `target`. Targets accept `node_id` (valid for the current observation), `selector`, or a stable `locator` (`role`, `name`, `text`, `test_id`, `selector`, `exact`, `nth` where `0` is first and `-1` is last). Actions wait automatically until the target is present, visible, enabled, and stable; pointer actions pick an unobscured point inside the target and return the obstructing node and candidates on failure without clicking through. `fill` updates values without submitting; pointer and keyboard actions send real host mouse and key events.
5. **External writes and idempotency:** Actions that may cause external writes (`click`, `dblclick`, `check`, `uncheck`, `drag`, `press`, `coordinate_click`) require a unique `--idempotency-key` and `--intent "one-sentence business purpose"` explaining what the user is approving. State the business purpose rather than restating low-level clicks; `--intent` is informational and does not alter permission levels. The runtime waits for confirmation before executing. Use `coordinate_click` only when structured nodes cannot target the element, always with the latest inspect version, and never fake submission through other actions.
   A single click is checked against the whole page: any change between submission and approval returns `approval_target_changed` and nothing was executed. Inspect again before resubmitting instead of retrying the same click. Confirmations wait 3 minutes by default, and the user clicking, scrolling, or typing in the page cancels a pending one.
6. **Submit several steps at once (preferred):** When you already know the next few steps, use `app-control run` instead of one `act` at a time; see the next section.
7. **Navigation and tabs:** Use `navigate`, `back`, `forward`, and `reload` to navigate; `activate` confirms the background target without stealing foreground focus; `handoff` displays and returns the bound tab after confirmation when a person must continue a form (do not reopen the URL); `close` closes a tab after confirmation.
8. **Receipts and traces:** When a receipt sets `requires_reinspect: true`, re-inspect before continuing. Fetch final receipts with `app-control receipt <operation_id>`, and debug failures or slow calls with `app-control trace <operation_id>` (shows wait counts, target bounds, obstructions, page ownership, event timeline, and `timing` fields `queued_ms` and `run_ms`, plus sub-phases `settle_ms`, `adapter_ms`, and `return_ms` inside `run_ms` on supported hosts, while masking typed text and form values).
9. **Release control:** Run `app-control yield` when finished.

## Running several steps in a row

`app-control run` submits 2-8 steps. The user confirms once; the runtime reads and verifies the page, acts, and waits for the result of each step, then returns only the outcome and page changes:

```
app-control run - --expected-version <version> --idempotency-key <unique-key> --intent "Rename the instance to demo" <<'EOF'
[{"action":"click","target":{"role":"button","name":"Edit"},"expect":{"locator":{"role":"dialog"},"state":"visible"}},
 {"action":"fill","target":{"role":"textbox","name":"Name"},"value":"demo"},
 {"action":"click","target":{"role":"button","name":"Next"},"expect":{"text":"Review"}}]
EOF
```

- **Actions:** `click`, `check`, `uncheck`, `hover`, `fill`, `select`, `type`, `press`. Opening, navigating, closing, dragging, and coordinate clicks still run on their own.
- **Targets:** `role` and `name` are required and must match `inspect` output exactly; add `node_id` when the current page has duplicates. Elements that only appear after an earlier step can be named directly.
- **Expected result:** `click` and `press` require `expect` (same fields as `wait_for`). Choose something that appears only after the step; text already on the page proves nothing.
- **Separate confirmation:** Submit, delete, publish, pay, Enter, and steps whose name or type does not make the effect clear ask the user again when reached. Leave a submitting step until last.
- **On success:** `changes` lists new elements (with `node_id`) and text, and `observation_version` works for the next action without reading the whole page again; inspect only when `truncated` is true.
- **On stop:** `stopped_at` is the step number and `steps` gives each status. Never redo `done` steps. `executed_unverified` ran without the expected result and `unknown` may or may not have run; verify the page for both. Inspect again and submit a new group for the remaining steps only. `target_not_found` and `target_ambiguous` mean the name did not match or was not unique; `origin_changed` means the page left the site.
- No other action is accepted on the same page while a group runs (`plan_in_progress`), and a group does not resume after Caroline restarts.

## Background execution and screenshots

- **Background execution:** Self-opened tabs run in the background by default via lease `resource_id`, without switching user tabs or focusing Caroline. Site compatibility varies; if a flow requires foreground visibility or system dialogs, report the obstacle and hand over to the user instead of grabbing focus or bypassing approval.
- **Screenshots:** Run `app-control inspect screenshot` (`--input '{"full_page":true}'` for full page, `--input '{"clip":{"x":0,"y":0,"width":800,"height":600}}'` for a region). Isolated self-opened tabs take screenshots without per-call confirmation; `--with-identity` and claimed tabs still require confirmation each time. Password and token fields are masked in all screenshots. To show a screenshot inline in chat, embed `![caption](/workbench/view?raw=1&path=<URL-encoded receipt path>)` (only this local endpoint renders inline). Keep structured inspection as the default.

## Network troubleshooting and wait conditions

- **Filter preview (experimental):** Only use when `app-control probe` or MCP `browser_status` reports `host.observe_after=filter_summary_v1`. For single-value `select`, supply the lease, latest document version, idempotency key and `node_id`. Set `input.wait_for` to a unique, previously invisible result region, e.g. `{"selector":"#results","state":"visible"}`. Pass `--observe-after '{"scope":"#results"}'` outside `input` (`observe_after` in MCP). Button names and disabled states do not prove business success. If missing, expired, changed or before further interaction, verify with `inspect document`; never replay the action.

- **Navigation:** `open` only confirms tab creation. On `navigation_pending`, retry only `inspect document` on the same tab within the original deadline and a bounded read budget. Stop and diagnose `navigation_failed`. On `navigation_reinspect_required`, inspect the document again and verify the target; do not replay earlier actions. `settled=true` does not prove that business data has refreshed.

- **Resource timing:** Run `app-control inspect network --input '{"limit":200}'` for same-origin timing, type, transfer size, and protocol; URLs keep only `origin + path`, omitting query strings, headers, and bodies.
- **Selection and waits:** Multi-select uses `select --input '{"selector":"#team","values":["A","B"]}'`, single select uses `value`. `wait` supports `text`, `selector`, `locator`, `url` (`url_mode`: `equals`/`contains`/`prefix`), and `network_idle` with `timeout_ms`. With `selector`/`locator`, you may assert `attached`, `detached`, `visible`, `hidden`, `enabled`, `disabled`, `checked`, `unchecked`, `mixed`, and `value`/`values`. `network_idle` waits for DOM stability plus zero in-flight same-origin Fetch/XHR (excluding cross-origin iframes, WebSockets, images, and fonts).
- **Unconfirmed writes:** After a disconnect, runtime restart, or timeout, check `receipt` with the original operation ID. `execution_uncertain:true` or `next_step:verify_outcome_do_not_replay` means the effect is unknown, even if the operation status is `failed`. Verify the page and business record read-only; do not replay, change the idempotency key, reload, or close the page. Re-inspection restores eligibility, not proof of non-execution. Stop and inform the user if verification is inconclusive.
- **Postconditions (`wait_for`):** For async flows like publishing or multi-step confirms, add `wait_for` (same fields as `wait`) to the action input, e.g. `{"selector":"#publish","wait_for":{"selector":"[role=dialog]","state":"visible","timeout_ms":10000}}`. The action executes after approval and the condition is probed read-only; `action_executed:true` does not imply `condition_met:true`. Pointer receipts without postconditions report `outcome:delivery_only` and `effect_verified:false` and do not prove business completion. On `postcondition_timeout`, check the receipt and re-inspect rather than retrying with a new idempotency key.
- **Long waits:** Run `app-control act wait --timeout 0 --input '<condition>'` to get an `operation_id` immediately, then poll briefly with `app-control status <operation_id>`. `timeout_ms` supports up to `1800000` (30 minutes), probing roughly every second; restarts keep the original deadline and resume read-only probing without replaying writes. Use `state:enabled` for buttons unlocking, `abort_if` with a CSS selector for failure banners (`wait_aborted`), and `guard_url` bound to the full URL including query and hash (`resource_changed`; omit only when navigation is expected). Closing the tab, user intervention, or lease loss ends the wait.

## When to hand over to the user

- **System dialogs and cross-origin frames:** System dialogs (`alert`/`confirm`/`prompt`), file pickers, and download prompts pause the lease with `needs_user`. After the user hands the lease back, old queued actions do not resume; re-run `inspect document` and verify the URL or target before continuing (`human_intervention_reinspect_required` flags an unverified return). Check `capabilities` and `opaque_frames` for unreadable cross-origin iframes and stop to inform the user instead of working around them.
- **User intervention and invalid leases:** Real clicks, typing, navigation, or revocation by the user pause or invalidate the lease (merely viewing a self-opened tab and switching away leaves background execution active, whereas a user-intervened paused tab waits for the user to return). Stop immediately on `lease_revoked`, `stale_or_missing_node`, `locator_ambiguous`, target wait timeout, or version conflicts without bypassing or resubmitting. Operability errors explicitly report hidden, disabled, unstable, or obscured elements. On `browser_tab_unavailable`, reopen or ask the user to delegate again.
- **Sensitive fields:** Hand over to the user on `sensitive_field_needs_user`. Never request or output passwords, cookies, tokens, request headers, LocalStorage, or credential values.

## Native application windows (read only)

Apps marked `native_application` in `app-control list` (such as `shadowrocket`) support L1 read-only observation only. After the user enables the toggle under Debug in Caroline settings and selects the window, run `app-control --app <app> claim` followed by `app-control --app <app> inspect window`.

Output follows `desk.native-window/v1`, exposing only `ref`, `parent`, `role`, `semantic`, `enabled`, `selected`, and manifest-registered value tokens (such as `on`, `status_connected`), with no window titles, raw text, node names, subscriptions, or credentials. Do not attempt screenshots, OCR, AppleScript, or coordinate clicks for unexposed fields. The lease pauses while the user interacts with the window and revokes if the window closes, restarts, or changes identity. Native applications expose no write actions.

## Exporting reusable sequences

Once a flow succeeds, you can capture, replay, or save it as a local skill:

- `app-control sequence capture > seq.json`: exports portable successful actions from this session (`selector`/`locator` targets only, omitting one-time `node_id` and form values).
- `app-control sequence run seq.json --run-id <stable-id>`: replays under the same approval and receipt rules.
- `app-control sequence skill <name> seq.json`: saves the sequence as a local skill.
