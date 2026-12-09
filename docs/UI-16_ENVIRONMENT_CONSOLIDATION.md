# UI-16 — Environment information architecture

## Scope and ownership

Builds on UI-09C, UI-11 and UI-15. One Environment dialog in `/host`, five focused panels with accessible keyboard navigation. The selected panel is presentation-only, retained in this page's memory. No new persistent settings store or duplicate editing form.

| Panel | Canonical owner and existing actions | Scope |
| --- | --- | --- |
| Workspaces & projects | WorkspaceManager, existing workspace selection, initializer, directory open, recent roots, Resources & Modules | Host editor selection; independent workspace Home remains separate |
| Applications | Existing `/api/orchestration/modules` catalog, existing workspace resources/module editor | Host editor workspace and repository, not all projects or child health |
| Required infrastructure | Existing `/api/infrastructure/shared`, component source registry | Configured PAH virtual environment and independently reported standalone source |
| Sources & compatibility | Existing Component Versions & Sources manager, local status and explicit compatibility checks | Host installation; source revision does not prove installed package version |
| Runtime & instances | Existing editor environment manager, instance manager and Job Monitor | Editor interpreter versus host-wide process records; no new per-instance settings |

All former toolbar controls remain accessible under their original unique IDs; links to canonical dialogs close Environment before opening the existing surface. Explicit Back to Environment links return to the last selected panel. The source-location prompt refreshes infrastructure in place. Job Monitor opens through its existing canonical Tools action; it is not relabeled as workspace-scoped.

## Observation integrity

Application status separates catalog version/presence, workspace enablement and adapter-reported availability/message; it does not mark installed+enabled alone as ready. A local read-only refresh uses the existing endpoint without modifying the cached profile used by launch handlers. Discard superseded refresh responses, reject host workspace/repository mismatches, and invalidate observation state when the host editor selection changes. This is not a new server-side concurrency guarantee for legacy mutation routes.

Infrastructure status shows missing public assets and source location explicitly. Readiness remains the existing configured-venv probe, not installed-byte parity or per-child verification. UI-12F-08 remains the separate installed parity acceptance runner. P1 dependency/setup enforcement remains pending.

Editor Python status uses one GET when opening its manager and includes `workspace_id`, `host_project_id` and `selected_available`; the GET checks the context token before and after inspection. If a saved interpreter is missing, the effective Python fallback is shown without rewriting the saved selection. Existing creation/selection and terminal-restart behavior is retained. The status does not assert terminal PATH correctness for a missing saved venv; that lifecycle issue is outside UI-16.

Opening/selecting a panel performs only applicable read-only local status requests. No remote fetch, update, install, compatibility test, child launch, or scientific computation is requested by panel navigation. Existing explicit remote actions are retained in the original component manager; do not use them during private/offline validation.

## Validation and acceptance

- Targeted Python regression and native Chromium fixture (the shipped Environment markup and extracted production handlers with controlled local responses; not the entire live host). Tests cover single control ownership, panel visibility and keyboard focus, out-of-order observations, context mismatch, unavailable adapter and missing-interpreter fallback.
- Flask-dependent live routes remain unverified in the isolated validation environment. Native live host interaction and child-dialog return flows require local acceptance.
- Four pre-existing failures in `tests/test_frontend_contract.py` reproduce on the UI-15 baseline: old workspace mode assertions (PAH06 and PAH082) and references to missing embedded `modules/` source trees (PAH071 and PAH084). Do not restore embedded repositories just to satisfy these tests. Reconcile with current standalone architecture separately.

## Ledger / roadmap delta

- UI-16 source implementation delivered; native controlled browser fixture passed; live acceptance pending.
- UI-17 scope and ownership acceptance is next. Verify explicit host/workspace/project/instance identity, especially new launch binding and mutable host-context controls; reconcile obsolete tests and document remaining scope boundaries. Do not claim completed first-class project-bound launches yet.
- UI-12 live acceptance, P1 install lifecycle, P2 handoff assembly remain pending. HSQA_DBN interface redesign deferred to the separate conversation. LT-01 full ecosystem synchronization stays long-term. Canonical roadmap and ledger not overwritten by this repository-local delta.
