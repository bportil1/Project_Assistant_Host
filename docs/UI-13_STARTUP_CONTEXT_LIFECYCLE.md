# UI-13 — Startup context dialog and lifecycle hardening

Status: implementation delivered; live Flask/application acceptance remains open.

## Scope and baseline

The December 7 UI-first roadmap requires the dimmed inactive shell and three
exact actions: Create New Workspace, Load Existing Workspace, Create PAH Handoff
Package. UI-09B already delivered the root chooser. UI-13 hardens the existing
implementation; it does not create another startup UI or duplicate the catalog.
Baseline: Project_Assistant_Host-main(9).zip plus UI-12B and UI-12F-08.

## Startup and navigation policy (D-09 implementation boundary)

- A direct `run.py` launch with a browser opens `/`, including when a prior
  workspace exists. Opening or refreshing `/` shows the chooser; it does not
  fetch the workspace catalog until Load is chosen.
- `/workspaces/<id>`, `/host`, and `/launcher` remain explicit addressable
  routes. Reloading a workspace page or visiting an explicit deep link does
  not require choosing a workspace again. No global cookie or storage gate is
  introduced. This is the existing UI-09B policy, retained rather than imposing
  a new host-wide authentication or selection gate.
- Existing explicit CLI project/workspace arguments, `pah open`, launcher
  host-process operations and `--no-browser` behavior remain unchanged. The
  chooser itself makes no automatic process-start, activation, restoration,
  repository initialization or scientific execution requests. Host boot and
  explicitly requested CLI operations are separate from chooser behavior.
- The launcher and Tools > Environment > Workspaces expose Welcome / Startup.
  Workspace pages retain their existing explicit session-close / return to
  launcher path; they are not given a new link that bypasses that prompt.
- The handoff choice is still administrative planning only. UI-14 and P2
  own actual creation/load/assembly journeys, project associations, and
  verified process restoration. UI-13 does not silently enable any of these.

## Interaction contract

The inert placeholder has no working editor or application controls. Initial
focus is placed on the dialog heading; native modal focus containment and
Escape prevention keep the chooser open. Selecting Load or Handoff focuses
its heading; Create focuses the name field. Back returns focus to the original
choice. Buttons remain disabled until the script finishes initializing, with
an asset/reload message rather than dead startup actions.

Workspace list requests are read-only and generation-bound. Responses that
arrive after Back or a subsequent load are ignored. Refresh is disabled while
its current request is active, failures are visible and retryable, malformed
catalogs cannot masquerade as empty catalogs, and invalid/duplicate workspace
IDs are not used as links. The UI reports malformed entries rather than
silently claiming the catalog is complete.

Create retains the existing API payload (`name`, `activate:false`,
`enabled_modules:[]`). It does not add projects or start processes. While its
request is pending the form is busy, the name is read-only, and duplicate submit
and Back actions are blocked. A confirmed success navigates to the returned
validated workspace ID. A lost or otherwise unconfirmed response is not retried
automatically: the user must refresh the saved workspace catalog and decide
whether the intended workspace already exists before another submission is
allowed. A successful catalog refresh does not prove that the original request
failed or make POST idempotent. Cross-tab/reload deduplication is not guaranteed;
server-side idempotency is outside this patch. A successful create followed by
browser Back from a cached document restores the chooser without auto-resume.

## Validation

Run from the standalone PAH checkout:

```bash
node --test tests/test_ui13_welcome_lifecycle.cjs
python -m pytest -q tests/test_ui13_welcome_lifecycle.py tests/test_ui09b_welcome_entry.py tests/test_ui10_integrated_acceptance.py tests/test_ui09c_environment_toolbar.py
```

The Node fixtures exercise native API call contracts, asynchronous stale results,
retry/reconciliation, duplicate submission and navigation, not actual HTTP.
The optional Chromium fixture uses real DOM focus/modal behavior with controlled
responses; the live server and its process behavior still need acceptance.

Live acceptance: direct normal host launch, refresh root, navigate all three
choices with keyboard, switch between workspace pages independently, confirm no
implicit activation/start, and close a workspace session through the launcher
before returning to Welcome. Exercise a failed catalog request and an ambiguous
create response in an isolated disposable test state. No automatic background
process shutdown or restore is expected.

## Roadmap / ledger delta

- UI-13: source hardening delivered, automated targeted acceptance; live pending.
- UI-14: next, separate creation/load/handoff journey contracts, including explicit
  first-class project association and installed-enabled application selection.
  Administrative handoff assembly remains P2 unless separately implemented.
- UI-15–17: remaining host UI requirements and acceptance.
- UI-12 live acceptance remains open. HSQA_DBN redesign remains deferred to its
  independent conversation. LT-01 full ecosystem synchronization remains deferred.
- No canonical Universal Roadmap or completed ledger overwritten by this patch.
