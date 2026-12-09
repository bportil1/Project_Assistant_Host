# REL-LC-04B-04 — Independent runtime supervisor integration

## Scope and activation boundary

The staged environment registry, isolated adapter execution and shared producer
protocol now connect to the existing `RuntimeRegistry` / `ModuleProcessLauncher`.
The new `RuntimeRegistry.launch_staged_instance(root, module_id, context=...)`
entry point is for trusted host code only. It is NOT wired into HTTP, legacy
launch, or Environment controls. No production installation verifier exists yet;
the default registry rejects before executing a staged interpreter. No registry
flag, environment variable, adapter response or browser payload can grant approval.
A test-only injected verifier exercises the end-to-end supervisor path.

Preparation requires explicit workspace/project/session identity, an available
project directory, a fresh instance identity, observed staged metadata, absence
of PAH Core in the staged environment, affirmative installed-package verification,
launchable owner status, a successful producer protocol probe for instrumented
owners, and a matching audited process recipe. Re-observe metadata before spawn;
this is not an atomic filesystem snapshot or an installed-byte fingerprint.
Artifact-bearing launch contexts remain rejected. No fallback to the host
interpreter. Reference Manager has no audited producer; do not claim telemetry.

## Launch and reader ownership

The existing supervisor allocates private runtime paths, a best-effort loopback
port and the opaque instance ID. It invokes the verified interpreter with `-I -m`
and uses the owner recipe's project environment. Inherited Python/host/module
bindings and dynamic loader overrides are filtered. PATH starts at the selected
interpreter directory followed by the OS default path; custom system-tool paths
will require explicit capability validation. Offline policy flags are set, not
an OS network sandbox. The owner package and environment must be trusted.

Instrumented children receive a unique `PAH_JOB_MONITOR_DIR` under the allocated
runtime directory; legacy launches are not changed. The existing reader contract
projects observations to the exact instance ID. Host Workflow Monitor attaches
only supervisor-owned live registered instances, before legacy adapter hooks;
isolated routes cannot be claimed by adapter reader hooks. Refresh on output
requests as well as snapshot requests. Detach exited/stopped children on the next
refresh; keep snapshots and logs for later history/recovery. This does not add a
new history store, nor change existing producer retention limits. Process liveness
is not server health or successful scientific job completion.

## Validation

`tests/test_rel_lc04b_runtime_supervisor.py` uses synthetic owner metadata and
adapter code, actual local venvs, and the patched PAH_Shared producer implementation.
Tests exercise two concurrent children with different workspace-project/session
bindings, exact interpreter isolation, sibling output routing, stop/detach and
retained snapshots; deny missing verifier, failed approval, invalid contexts,
artifact-bearing context, failed telemetry, unlaunchable status, changed metadata,
and reserved environment recipe settings. No scientific apps installed or run.

## Roadmap delta

04B-01 through 04B-04 delivered foundations (registry, isolated adapter bridge,
telemetry migration and gated supervisor integration). 04C must implement
controlled offline dependency provisioning for staged environments; 04D must
provide the real installed-package/dependency/shared-assets verifier and connect
explicit activation, discovery and readiness without breaking legacy functionality.
Full owner runtime acceptance, artifact handoff parity, application-specific
system-tool configuration, Windows/Python 3.10 and durable session history remain
pending. No changes to canonical roadmap/ledgers or owner repositories here.
