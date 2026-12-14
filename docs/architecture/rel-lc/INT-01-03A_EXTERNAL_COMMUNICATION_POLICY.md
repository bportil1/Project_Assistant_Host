# INT-01-03A — Canonical external communication policy

## Scope and status

INT-01-03 is replaced by the 03A–03D sequence. This patch defines one
host-installation policy; it deliberately does **not** switch legacy executors
or add the graphical toggle. This avoids a partially enforced switch that
appears to protect operations it does not yet control. Existing operation
permissions and offline controls remain unchanged until 03B/03D. The prior
narrow credential-helper workaround is not included in this patch.

## Storage and contract

`pah.external_policy` owns `.pah/external_communication.json` relative to the
canonical PAH checkout, independent of the workspace, project, browser session
or runtime state directory. Separate installations have separate policies.
The file is ignored by Git, contains only a schema, boolean policy and revision,
and defaults to deny when absent. Invalid/unreadable metadata fails closed in
the new decision service; it is preserved rather than silently repaired. To
recover from an invalid file, stop managed hosts, inspect/retain the invalid
file separately, remove it from the policy path, then re-observe the default
local-only policy before making an explicit new selection.

`policy_snapshot(root)` reports the configured setting, current-process hard
overrides, per-operation decisions and revision. It neither creates files nor
contacts services. `configure_policy(root, allow_external=..., expected_revision=...,
acknowledge_risk=...)` validates a literal boolean choice, requires explicit risk
acknowledgement for enabling, and performs a locked compare-and-swap atomic
write. It never initiates a network operation. Concurrent callers must refresh
stale revisions. A newly saved policy is observed by other callers on their
next read; no process environment or application is mutated by a policy write.

`external_decision(root, operation, transport=...)` and `require_external(...)`
are the shared decision/gate contract for **external** operations. Callers must
identify the operation and, for Git, its actual supported transport. Unknown
operations or transports are denied; a caller cannot use an unknown operation
to imply that an external action is local. Local operations (file transport,
local archives, offline packages, localhost APIs, local processing) are not
external decisions and remain independent of this gate. Transport validation
and operation review still belong to the existing executor.

Precedence:

1. Missing/invalid policy or a disabled setting denies external communication.
2. `PAH_LOCAL_ONLY` and the legacy blanket `PIP_NO_INDEX` offline signal cannot
   be overridden by the saved setting. Unrecognized nonempty values are treated
   conservatively. This preserves the existing broad offline convention, not a
   claim that pip's environment variable is a system-wide firewall.
3. `GIT_ALLOW_PROTOCOL` further limits Git transports; it does not independently
   block non-Git services. Only SSH/HTTPS external Git transports are declared.
4. An enabled policy without a relevant override permits the *policy decision*
   only. Existing identity, review, credentials, transport, and lifecycle
   safeguards must still succeed. Permission is not execution authorization.

Decisions must be refreshed immediately before network operations; do not
cache them across requests. A policy change is not a guarantee of cancellation
of already-running operations. The future refresh interface must distinguish
configured policy from effective restrictions, active work, and processes that
need restart. This is cooperative application enforcement, not an OS network
sandbox and not a guarantee about arbitrary third-party code.

## Local diagnostic commands (foundation only)

From the standalone PAH checkout with its environment active:

```sh
python -m pah.external_policy status
python -m pah.external_policy allow --expected-revision REVISION --acknowledge-risk
python -m pah.external_policy deny --expected-revision REVISION
```

Substitute the revision from the most recent status; a missing policy reports
`unconfigured`. The `allow` command means that external services may receive
local information once the corresponding executors are integrated. No command
contacts any external service. In this patch the snapshot explicitly reports
`enforcement_phase: foundation_only`; **the setting does not yet control the
existing Git, installer, asset or application network paths.** Keep existing
offline restrictions if needed.

## Remaining corrective sequence

- 03B: migrate repository refresh, acquisition, setup, dependency and asset
  acquisition paths to the common decision gate; audit other managed network
  operations, preserve local paths and existing non-network safeguards. Do not
  change authentication mechanisms merely to bypass an authorization failure.
- 03C: expose host-wide status and explicit confirmation/update/refresh in
  Environment, retire redundant migrated per-operation network permissions;
  show hard overrides and distinguish unsupported integrations.
- 03D: propagate policy to managed runtimes, audit research/application services,
  verify restriction refresh/restart behavior and document remaining boundaries.
- 04: persistent workspace navigation and visible policy indicator.

Live main-machine acceptance and REL-LC-06A remain pending. No scientific
application source changes or canonical roadmap replacement are included.
