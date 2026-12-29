# App Control contract

The App Control Runtime manages app discovery, observation, actions, leases, authorization, and receipts in one place. The CLI, MCP, and the browser bridge are access channels; none may implement its own permission checks that bypass the Runtime.

## App declarations

Every new or updated app must declare `agent_operability: none|L1|L2|L3|L4`. none needs an `agent_operability_reason`; other levels need a matching `agent_control`. A level describes the scope of capability; it does not prove that an adapter implements all of it.

| Level | Capability |
| --- | --- |
| L1 | Open and observe |
| L2 | Adds reversible local changes |
| L3 | Adds external writes that need authorization |
| L4 | Adds background execution, waiting on events, and recovery |

The structure is defined by the [app-definition schema](../../../schemas/app-definition.schema.json) and the [agent-control schema](../../../schemas/agent-control.schema.json). A control declaration contains identity, resources, observations, actions, permissions, events, and receipts; do not infer default permissions from historical examples.

## Identity and execution

[capability.py](../../../caroline/lib/app_control/capability.py) verifies a per-session random capability token and the process identity. A public session id does not constitute authorization; Unix socket requests also check process ownership. Tokens must never enter source code, log text, or permanent session history.

The [Runtime](../../../caroline/lib/app_control/runtime.py) persists leases, operations, approvals, and receipts. Actions check resource scope, current state, the expected observation version, and idempotency conditions. After navigation, old nodes or observations may be invalid; callers should observe again rather than blindly replaying clicks.

Pages the Agent opens itself and user pages it takes over are handled separately; settings and authorization screens are protected. The native browser bridge handles observation and actions, while background execution and waiting are recovered from the corresponding operation state; a foreground DOM lease must not pose as long-term authorization.

## Running several steps in a row

[plan_run.py](../../../caroline/lib/app_control/plan_run.py) submits 2-8 steps as one `plan` operation. After a single confirmation it is `executing` and is never dispatched itself; each step becomes an ordinary operation under the existing dispatch, timeout, pause, and receipt rules, with `plan_id` pointing back to the group. Steps covered by the group confirmation are recorded as `approved:plan`.

- Before each step the page is read again, the unique element is matched by role and name, and the action is bound to that node and version. Covered steps skip the whole-page comparison, so a short gap remains between check and click; separately confirmed steps keep it.
- [plan.py](../../../caroline/lib/app_control/plan.py) decides which steps need their own confirmation. Only a short list of explicit button names is covered; all others ask again. Names come from the website and do not prove the real effect.
- The run stops at the first step that does not succeed, without redoing it or picking another target. After a runtime restart the group is marked failed with an unknown outcome and does not resume.

## Reading browser documents

A successful `open` means only that the tab was created. `inspect document` reads after the main document commits; it waits 3 seconds by default, and `settle_ms=0` skips only the stability wait without skipping navigation checks. `settled=true` means only that loading has finished and two consecutive samples in the same navigation epoch matched on URL, document identity, and node count; it does not prove that business results have updated. A real page may legitimately have zero operable nodes. A committed page may return `settled=false` when the wait budget expires.

- `navigation_pending`: initial blank page, not yet committed, or a navigation occurred during sampling. Retry only `inspect document` on the original tab a bounded number of times within the original deadline; do not reopen the tab or replay actions.
- `navigation_failed`: the host reported a load failure; stop and verify the cause. Neither status returns nodes; unsent control actions and approvals against the old page are invalidated, while actions already dispatched keep their receipts and read-only postcondition probes. Only a fresh valid document observation clears `navigation_reinspect_required`.
- In `timing` from `app-control trace <operation_id>`, `queued_ms` is creation to pickup and `run_ms` is pickup to receipt arrival. Hosts with segmented timing also report `settle_ms` (actual wait, not the budget), `adapter_ms` (read execution), and `return_ms` (estimated time from host return preparation to runtime receipt). Those three sub-phases fall inside `run_ms` and must not be added to it; missing fields on older hosts or skewed clocks are omitted rather than treated as zero.

## Verification

At minimum, check unauthorized access, out-of-scope resources, page updates, duplicate requests, human takeover, recovery after disconnection, and handling of sensitive evidence. Screenshots and body text still need to be judged by their actual content; structured fields being redacted does not guarantee that the whole material can be made public.

The entry point for development verification is `docs/agent-operable-app.md` in the source repository.
