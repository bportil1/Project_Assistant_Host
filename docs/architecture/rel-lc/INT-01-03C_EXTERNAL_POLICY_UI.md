# INT-01-03C — External Source Management interface

Baseline: `Project_Assistant_Host-main(11).zip` (INT-01-03A/B).

## Interface

One host-wide External Source Management section in Tools → Environment →
Workspaces & projects. The checkbox, effective policy, and Apply & Refresh
Restrictions button are the only primary controls. Detailed effective restriction
diagnostics are expandable. No duplicate launcher or setup controls, draft
policy, discard button, or new permission store is introduced.

- Selecting permission presents an explicit risk acknowledgement. Cancelling
  leaves the saved policy untouched. Confirming saves the host choice directly;
  clearing the checkbox saves denial without a second confirmation.
- The checkbox reflects the last successfully observed persisted selection.
  The effective policy separately reflects hard offline overrides. Diagnostics
  enumerate individual managed operations and Git transports.
- Apply & Refresh Restrictions re-observes the authoritative policy and local
  process restrictions. Managed lifecycle executors already read the current
  policy before dispatch; refreshing does not perform external operations,
  change permission, restart applications, or modify running processes.
- Opening the Workspaces & projects panel also re-observes the policy.
  A failed request disables the checkbox until a fresh observation. Invalid
  policy metadata remains fail-closed and requires explicit repair.
- The existing CLI remains necessary for first-time bootstrap before the host
  can run, and available from the standalone checkout at any time.

## Backend

`GET /api/external-policy` returns the existing host-scoped snapshot. `POST`
accepts only the boolean permission, expected revision, and risk acknowledgement;
it uses the existing locked compare-and-swap writer. Stale writes return HTTP
409; invalid writes return HTTP 400; cross-origin browser writes return HTTP
403. Responses are not cacheable, and the root is determined by the host, not
the client. This is not authentication; keep PAH on a trusted local interface.
Existing 03B review invalidation and pre-dispatch checks remain authoritative.

## Scope and remaining milestones

No changes to launcher, setup wizard, application source, or lifecycle executors.
Research/application service operations are explicitly marked not yet enforced.
Already-running operations are not cancelled; this is not a firewall. Runtime
propagation and enforcement testing remain 03D. Persistent workspace navigation
and the policy indicator remain INT-01-04. REL-LC-06A remains suspended.

## Local validation

```sh
PIP_NO_INDEX=1 PAH_LOCAL_ONLY=1 GIT_ALLOW_PROTOCOL=file python -m pytest -o addopts='' -q tests/test_int01_external_policy_ui.py tests/test_int01_external_policy.py tests/test_int01_external_lifecycle.py tests/test_ui16_environment_panels.py tests/test_int01_environment_close.py tests/test_rel_lc05d_setup_wizard.py -ra
node --check pah/web/static/pah-external-policy.js
node --check pah/web/static/pah.js
```

Preparation run: 58 passed, 2 skipped (Flask unavailable). The Chromium fixture
uses the actual local policy implementation with substituted local HTTP
responses. Full integrated HTTP validation remains to be run in the installed
host environment. No external repository access or dependency download occurred.
