# REL-LC-05D-01 — Fresh-install application catalog and readiness correction

## Trigger and scope

The laptop's fresh Core checkout and `setup.sh` exposed missing standalone sources and packages, including PAH_Shared and ML_Lab. Four legacy host manifest registrations appeared in the UI despite the missing distributions. Doctor incorrectly reported Shared as optional and declared the required components ready. This corrective sprint is inserted after 05C and before 06A, by user approval. It is not a change to the application ownership model.

This patch adds a read-only management projection of the existing ecosystem manifest. It does not change workspace capability registry, launch APIs, source registry or installation execution. The new `GET /api/components/applications` lists the six declared primary applications and the unresolved Research Search companion independently of runtime registration. PAH_Shared is managed separately under Required Infrastructure. Metadata is inspected in the running host interpreter; a staged independent environment is explicitly unverified, not counted as a host installation. Duplicate, unavailable, or invalid metadata is not mistaken for a missing/healthy installation. Editable source consistency and expected entry-point metadata must pass before calling an existing registered adapter's status method. Wheel installations can be observed without a source checkout. These are observations, not dependency or activation attestations; no entry point is loaded by the catalog itself. Third-party installed modules remain in workspace discovery. The unresolved companion is visible but not installable until its executable contract is reconciled. The UI rejects stale/foreign-context replies and renders via textContent.

Standalone Doctor now uses the manifest-required Shared policy even without a setup selection. Both Doctor and the infrastructure panel enforce the host manifest compatibility floor independently of local source declarations. A Python/venv prerequisite check does not imply ecosystem readiness. Core remains usable for repair; the change does not block startup. No package installation or network operation is performed by the management inventory.

## Ordered correction (05D)

| ID | Scope | Status |
|---|---|---|
| 05D-01 | Manifest-driven catalog, independent source/package/registration/enablement/runtime observations; truthful Doctor policy | Delivered; live acceptance pending |
| 05D-02 | Explicit acquisition origin configuration, local source discovery, verified companion identity/installation declaration reconciliation; do not infer remote URLs | Pending |
| 05D-03 | In-app Git acquisition, ZIP import and existing source registration using canonical acquisition services; visible progress and failure diagnostics | Pending |
| 05D-04 | Selected application install orchestration using existing setup and offline wheel services; fresh discovery and explicit restart/reconciliation where required; avoid silent host mutations | Pending |
| 05D-05 | Bootstrap required PAH_Shared from Core-only checkout; explicit local/archive/authorized remote acquisition; ensure setup/Doctor/Environment agree and repair UI remains accessible | Pending |
| 05D-06 | First-time setup journey, installation profiles, separate acquisition/installation/enablement decisions, online authorization or offline wheelhouse selection | Pending |
| 05D-07 | Consolidated Application Manager lifecycle controls, dependency readiness, progress, restart handling and reviewed updater integration | Pending |
| 05D-08 | Actual fresh-install and existing-installation acceptance, missing/invalid sources, canceled/failed acquisition, dependency failure, offline profile, launch and instance isolation | Pending |

Fresh-install acceptance must start from only PAH Core plus explicitly supplied local inputs or approved acquisition configuration. No manual per-application Git clone should be required after Core acquisition. If credentials, source URLs, wheels or other necessary inputs are unavailable, show actionable blockers rather than claim readiness. Never acquire inferred URLs or authorize remote operations automatically. Existing standalone repositories, local edits and installed environments must remain protected. No private remote contact, external dependency download or owner application change was made in 05D-01.

## Remaining release sequence

Resume original P1 after 05D acceptance: REL-LC-06A installation lock manifests; 06B installation reconstruction; 06C rollback/recovery; 07A failure-path regression; 07B integrated lifecycle acceptance; 08A clean-machine acceptance runner; 08B final P1 acceptance. The original 24 milestones remain 17 delivered/7 remaining; 05D is an inserted eight-patch correction tracked separately (1/8 delivered here). Delivery does not establish user application or live acceptance.

Subsequent approved phase ranges: P2 HD-01–08 (two standalone forkable handoff distributions; Lab A Core + Shared + pyPIQUE + HSQA_DBN, Lab B Core + Shared + Code Analyzer + ML_Lab); P3 REL-INT-01–06 (standalone owner discovery/launch, Reference Manager companion, shared graph assets, jobs and artifact handoffs); P4 REL-ACC-01–07 (actual clean-machine and integrated application acceptance, multi-instance isolation, UI/browser and data integrity, evidence ledger); P5 REL-DIST-01–06 (final release/provenance/documentation and SQA handoff). This is a release-process delta, not a rewrite of the canonical Universal Roadmap, nor a reprioritization of separate scientific workstreams. Preserve outstanding P0 live acceptance. Do not reintroduce canceled multi-machine continuity work.

## Validation

Local regression tests: `tests/test_rel_lc05d_application_catalog.py`, `tests/test_ui16_environment_panels.py`, `tests/test_ui11_shared_infrastructure.py`, `tests/test_pah_fresh_standalone_setup.py`, `tests/test_rel_lc03b_setup_selection.py`, `tests/test_rel_lc03c_source_consumers.py`. Browser fixture uses controlled responses, not a live HTTP server. Actual fresh laptop launch and full installation are pending. A broader regression run reached 84% without a reported failure but timed out; no full-suite pass is claimed.
