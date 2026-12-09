# REL-LC-05D-04 — Reviewed in-app installation

## Scope

Environment → Applications → Install / reconcile appears for acquired, validated
application sources. Required Infrastructure exposes the corresponding Core
profile operation for PAH_Shared. The service invokes the existing scoped setup
in the host `.venv`; it does not clone, update Git, install browser assets,
install system tools, activate independent environments or enable workspace
applications. Those operations remain separate. Research Search remains blocked
until its executable owner contract is integrated.

The review is read-only and binds the component, mode, profile, source paths,
package declarations and metadata hashes, virtual environment configuration
and interpreter path. It is not a signed permission token or a full source
revision lock. The worker revalidates under a managed installation lock and
pins reviewed source paths for its child process. Trusted local sources and a
stable filesystem are required. No user-supplied command is executed.

## Workflow

1. Acquire or locate PAH_Shared and the selected application using 05D-03.
2. Close running application instances and other PAH processes using the same
   environment. Open Applications and select Install / reconcile.
3. Choose offline (default) or online dependency mode and review the actual
   selection. Offline editable installation needs already available build and
   runtime dependencies. Online mode needs separate authorization, and cannot
   override `PAH_LOCAL_ONLY` or `PIP_NO_INDEX`. The online worker uses ordinary
   pip defaults; inherited pip configuration, targets and index overrides are
   not forwarded. No external network operations were tested.
4. Apply the reviewed installation. Status shows queued/running/completed/failed
   and observed log growth, not an estimated percentage. The browser polls
   the live job, and closing the panel does not cancel the job.
5. Success requires selected setup readiness, `pip check`, and selected
   installed dependency closure checks. Restart PAH for refreshed runtime
   discovery, then enable the application in its workspace and launch normally.
   A successful installation is not scientific workflow acceptance.

Core and Shared are reconciled along with the selected application, as required
by the existing setup contract. Other applications are not explicitly
reinstalled or removed; shared dependencies can change. The entire host
`pip check` can expose unrelated pre-existing dependency conflicts. Online
legacy installation does not select a hardware-specific Torch build; use the
independent offline provisioning path when exact accelerator selection is needed.

## API

- POST `/api/components/installation-review`: `{key, mode}`.
- POST `/api/components/installation-start`: `{request, plan_token, allow_network}`.
- GET `/api/components/installation-status`: current host process job.

The worker records logs and a terminal `result.json` in
`.pah/installation-jobs/<id>/`. Raw logs stay on the local filesystem, not in HTTP
responses. Failures may leave partially modified packages. There is no automatic
rollback or cancellation; avoid interrupting installation. Live status is
process-local; existing logs remain after restart. Orderly process exit waits
for the worker. The managed lock coordinates browser install workers, not
external pip, CLI setup, other Git clients or all other host sessions. The
current host refuses known active application instances and suppresses known
new launch endpoints while installing or awaiting restart; this does not
constitute an ecosystem-wide process quiescence barrier. Stop other sessions
manually. Build hooks and trusted Python startup are not sandboxed.

## Acceptance and remaining work

Local tests cover review, blocked inputs, scoped execution, network policy,
worker state and diagnostics, native Chromium with controlled responses and a
real venv subprocess and metadata check using a synthetic lifecycle fixture.
Actual scientific installs, live HTTP (Flask unavailable in validation), Windows,
external package acquisition and the complete fresh laptop flow remain pending.
No source owner modifications. No web, dependency downloads or remote Git
operations during development. Next: 05D-05 required infrastructure bootstrap
from a Core-only installation; then 05D-06 wizard, 05D-07 consolidation and
05D-08 acceptance. P1 implementation 21/32 after this delivery; acceptance separate.
