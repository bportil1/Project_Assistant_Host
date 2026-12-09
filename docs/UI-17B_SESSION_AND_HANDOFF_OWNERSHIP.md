# UI-17B — Session launch ownership and handoff identity preflight

## Scope and compatibility

Builds on UI-17A. Standalone PAH Host changes only; no module science,
HSQA_DBN redesign, installed module tree, or external acquisition. The
first-class workspace project association and legacy canonical project path
remain distinct. The existing `pah.workspace-interactive-session@1` receipt
format gains additive observation fields; older records remain readable.

- New Home launches submit `{ "session_id": "<open session id>" }` to the
  existing project-addressed endpoint. PAH validates the exact session ledger
  record, workspace and host before launching; closed/unknown/foreign session
  IDs fail. The existing `{}` JSON request remains supported for explicit API
  callers and creates an unassigned instance. All launch requests must be
  JSON; cross-origin browser mutations are rejected by the existing guard.
- The new `launch_session_id` is copied from the validated request into the
  immutable ModuleContext, child registration, route, and reserved
  `PAH_LAUNCH_SESSION_ID` environment variable. Adapter or parent environment
  values cannot override it. It is not a producer's scientific session ID.
- One host's ledger lock serializes session-associated launch registration and
  closure observation. It is not a distributed transaction or authentication
  boundary, and does not provide launch idempotency after a lost response.
- Home defaults to the current launch session. A deliberate scope selector
  provides all registered workspace/host instances (including older or
  unassigned instances). This does not change the host-wide Job Monitor.
  `GET /api/research-workspaces/<workspace_id>/instance-activity?launch_session_id=<id>`
  verifies the open session before reading exact instance-addressed readers.
  The response identifies the scope; the UI rejects mismatches. Unknown
  reported job states remain outside reported-active counts.
- Closing a session retains the previous labeled workspace observation and
  adds `launch_session_activity_observed_at_close`, derived from that same
  observation without rereading producers. History lists both counts.
  Closing is idempotent; the supported policy remains `keep_background`.
  No process is stopped, detached or marked as successfully completed.

## Artifact handoff identity preflight

`POST /api/research-workspaces/<workspace_id>/projects/<project_id>/handoff-scope/inspect`

Body: `{ "artifact_id": "<published reference>", "receiver_instance_id": "<exact registered instance>" }`.

The host checks the publication metadata, active producer-reported reference
status, valid producer-reported validation state, exact current producer and
receiver registration, workspace, host, first-class project ID and recorded
project path, and distinct enabled receiving instance. It rejects aliases,
missing/stale references and ambiguous or legacy project associations. Only
same-project candidates are currently supported. It returns identity evidence,
not an authorization to access files or a guarantee of compatibility. No file
is dereferenced, producer database queried, or transfer performed. It does not
change the selected host context. An exited producer cannot be resolved by this
preflight. The existing publication API remains selected-context-scoped; a
separate instance-addressed publication/consumer authorization contract is
required for asynchronous producers. This new preflight is an API, not a new
handoff UI or dispatch mechanism.

## Validation and limits

Targeted source regression: 74 passed, 8 skipped on the reconstructed UI-17A
baseline with this patch. Includes native Chromium controlled-response fixture,
actual local Python child processes (not scientific processes), ledger lock
serialization, exact reader filtering, same-path/foreign-association rejection,
legacy API compatibility and prior UI tests. Flask is not installed in the
isolated environment, so HTTP integration remains unverified. No dependency
downloads. Live scientific application acceptance and installed shared-package
parity remain pending.

Session association proves the original instance launch, not the origin of an
individual scientific job or the current content of a module's internal
project. Observations only cover instances still registered at collection time;
this is not a durable per-job event journal for already exited children. Producer
states are not certified final outcomes or PID liveness. Explicit session-owned
job cancellation, durable final job telemetry, process exit capture, authenticated
instance-addressed publication, verified artifact dispatch, and cross-project
handoffs require separate contracts. Browser session tracking is not authentication.

## Roadmap and ledger delta

- UI-17A: project-bound launch delivered.
- UI-17B: launch-session ownership, scoped activity, closure observation, and
  identity-only handoff preflight delivered; native live HTTP/application
  acceptance and the above scope limitations remain open.
- UI-first implementation queue may proceed to P1 / REL-LC installation and
  source lifecycle work without pretending all live acceptance is complete.
  Actual artifact transfer/producer integrations remain open under the existing
  cross-module integration queue; distribution assembly remains P2.
- HSQA_DBN interface migration remains deferred to its own conversation.
- LT-01 full module/submodule synchronization remains deferred long-term.
- Canonical Universal Roadmap and ledger files were not overwritten.
