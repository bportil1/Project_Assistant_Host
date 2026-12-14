# INT-01-03D — Managed runtime external policy: PAH Core boundary

Baseline: `Project_Assistant_Host-main(12).zip`, including corrected 03C.
This delivery implements the host-owned portion only. Do not declare owner-side
network enforcement complete until the standalone owner integrations are audited.

## Canonical policy and launch propagation

The existing installation-wide `.pah/external_communication.json` is still the
only persisted policy. The host supervisor re-reads it at each child launch and
binds these reserved values after adapter-provided environment settings:

| Environment key | Contract |
| --- | --- |
| `PAH_EXTERNAL_POLICY_FILE` | Absolute path of the canonical host policy file, not a copy |
| `PAH_EXTERNAL_POLICY_REVISION` | Revision at launch, `unconfigured` for default deny, or `invalid` |
| `PAH_EXTERNAL_POLICY_ALLOW` | Effective launch-time permission cap (`1` or `0`), not live authorization |
| `PAH_LOCAL_ONLY`, `PIP_NO_INDEX`, `GIT_ALLOW_PROTOCOL` | Existing conservative offline/transport restrictions |

Unconfigured, corrupt, or inaccessible policy denies at launch. Parent and
adapter hard restrictions can only narrow the launch permission. Git transport
allowlists intersect rather than overwrite existing restrictions. The existing
verified isolated runtime recipe remains deliberately offline, even when the
host policy allows external operations. Metadata/adapter/telemetry probes also
remain offline. No environment changes are made to PAH itself or other hosts.

The environment cannot be modified inside an already-running process by PAH.
The canonical path remains live across atomic policy changes; cooperative owners
can re-read it immediately before network operations. The policy API reports
current host state alongside launch state for each live child owned by this host
process. Refresh and policy saves observe those records, flag changed revisions,
and never stop or restart a job. Other PAH processes share the file but observe
their own supervised children. No claim is made that a child reads or honors it.

## Host-owned operation enforcement

Workspace Git (including Overleaf actions that use this service) now restricts
transport immediately before each Git command. Local commands use file-only
transport and disable lazy fetching; explicit remote commands may add only SSH
and HTTPS permitted by the host policy. Recursive Git commands inherit that
allowlist. The existing manual-remote mode is retained as an additional operation
safety gate, not authority to override denial. Local repositories and cached
operations continue to work under the relevant hard Git restrictions. Custom
Git filters, hooks, terminal commands and other trusted executable code are not
an operating-system network sandbox.

Research Search: PAH checks the central research permission before starting the
companion dispatch, and again immediately before POSTing to the existing owner
launch endpoint. The hosted Reference Manager compatibility WSGI boundary also
gates that specific launch path. The dispatch accepts only a literal loopback
HTTP endpoint, does not use environment proxies, and refuses redirects. It does
not intercept requests inside the separate Research Search application, other
Reference Manager routes, or an independently launched Reference Manager.

## Owner integration still required

PAH cannot safely assume that independently installed applications use any of
these variables. A future owner implementation should use a shared, dependency-
neutral reader (candidate owner: PAH_Shared) and check the canonical file with
strict schema, duplicate-key, regular-file, revision and boolean validation at
actual external operation dispatch. Missing, invalid or unreadable host binding
must fail closed for PAH-managed operations; do not treat an environment string
or cached permission as authorization. The live choice must be intersected with
launch permission and applicable hard restrictions. Local IPC and offline work
remain distinct from external operations. Do not import PAH Core into an isolated
owner environment. Standalone behavior is a separate explicit owner contract.

Audit current snapshots of PAH_Shared and Research_Paper_Repository_Manager
(including its nested paper_searcher source) first. Other owner repositories
(pyPIQUE, HSQA_DBN, ML_Lab, Code_Repository_Cataloguer and
Research_Document_Workbench) require an operation audit before changes; whether
an owner needs a patch depends on its actual external execution paths. Browser-
initiated external requests, in-process legacy adapters, and already-running
owner requests need explicit coverage assessment. No silent process kills or
firewall changes. A policy change cannot undo previously transmitted information.

## Sprint status

- INT-01-03A/B/C: prior deliveries preserved.
- INT-01-03D host boundary: delivered with local fixtures; owner integration and
  installed-host verification remain outstanding.
- INT-01-04 and REL-LC-06A: unchanged; do not mark the corrective sprint closed.

## Local validation

```sh
PIP_NO_INDEX=1 PAH_LOCAL_ONLY=1 GIT_ALLOW_PROTOCOL=file python -m pytest -o addopts='' -q tests/test_int01_runtime_policy.py tests/test_int01_external_policy.py tests/test_int01_external_lifecycle.py tests/test_int01_external_policy_ui.py tests/test_mi03_module_process_launcher.py tests/test_mi04_instance_routing.py tests/test_mi08_multi_instance_boundaries.py tests/test_git.py tests/test_rel_lc04b_isolated_adapters.py tests/test_mi05_hosted_boundaries.py -ra
node --check pah/web/static/pah-external-policy.js
```

Test fixtures remove hard environment overrides only where needed to exercise
both permission branches; all enabled operations use local or substituted
transports. No external services or repository downloads are required.

Preparation regression: 162 passed, 24 skipped, zero failures. Skips include
missing Flask/Werkzeug and unavailable standalone owner/PAH_Shared sources.
Actual isolated and generic local child fixtures, Git transport denial,
loopback dispatch, and Chromium panel diagnostics passed. The full integrated
host and the real owner service requests were not exercised.
