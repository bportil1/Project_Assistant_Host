# REL-LC-01A — Installation architecture audit and manifest design

**Status:** source audit and design proposal delivered; no runtime implementation or installation acceptance. 2026-12-08.

Baseline: `Project_Assistant_Host-main(9).zip` with UI-12B, UI-12F-08, UI-13–16 and UI-17A/B applied in order in an isolated local reconstruction. See `REL-LC-01A_SOURCE_EVIDENCE.json` for source anchors, archive/patch hashes and observed owner metadata. Reconstructed sources are not proof of the user's live checkout or installed environments. The source inventory is historical audit evidence, not an executable manifest or a version lock.

## 1. Existing architecture: retain what works

| Authority / consumer | Existing implementation | Keep / change |
|---|---|---|
| Component declaration | `pah/components.py`: PythonComponent, GitComponent, BrowserAsset, SystemTool | Consolidate static identity and selection facts; preserve compatibility projections during migration. |
| Location authority | `pah/source_locations.py`: source_path, configure_source, validate_source_path | Extend existing authority, do not invent another registry; keep explicit location precedence and no scans of user files. |
| Setup/update/doctor | `scripts/{setup,update,doctor}.sh` delegate to `pah.lifecycle` | Retain CLI entry points and unify lifecycle operations behind a planned execution contract. |
| Shared library bootstrap | `pah/shared_bootstrap.py` | Retain target-interpreter verification, reconcile selected dependency constraints and source/wheel policy. |
| Shared readiness | `pah/shared_infrastructure.py` and UI-12F-08 runner | Integrate public asset probes and fingerprint verification into doctor/setup; preserve read-only diagnostics. |
| Component Versions | `pah/component_versions.py` and `/api/components/*` in `pah/app.py` | Reuse existing local Git status and source configuration; retire gitlink lifecycle assumptions only with migration tests. |
| Application metadata | `pah/module_catalog.py`, `pah/labs/registry.py` and `pah/runtime.py` | Keep semantic module manifests and runtime adapters owner-defined; installation declarations are not module capability manifests. |
| Editor environment | `pah/core/environments.py` | Keep editor project environment separate from installer/host/adapter runtimes. |
| Hosted legacy/companion surfaces | `pah/full_tools.py`, `pah/hosted_compat.py` | Identify legacy in-process dependencies before environment isolation; preserve owner responsibility. |
| Browser/system assets | `pah.lifecycle`, `scripts/vendor_*.py`, owner scripts | Explicit optional provisioning; no network or system package installation during a read-only action. |

## 2. Findings and migration targets

| ID | Finding | Consequence / required follow-up | Target |
|---|---|---|---|
| A01 | Python and Git declarations repeat six identities and paths; source_locations additionally owns distribution-name mappings. PAH_Shared is a special case, absent from both tuples. | Introduce a canonical component definition with compatibility projections; retain key/label/extras/import/entry-point mappings. | 01B |
| A02 | Host pyproject declares `pah-shared>=0.4,<0.5` only under graph extra; setup catches SharedBootstrapError and doctor uses `required=False`. Environment reports `required=True`, `enforced_by_setup=False`. | Required infrastructure must be enforced for a successful supported installation. Allow explicit degraded diagnostics without mislabeling Core-only success as full readiness. | 01B, 04D |
| A03 | `source_path` uses environment override, saved mapping, existing sibling, local editable metadata, then missing sibling default. `validate_source_path` checks identity on explicit registration; `preflight_standalone_sources` checks nesting/installability but not the same distribution identity rule for every resolved path. | One classification/validation result for all origins; never install from a wrong package selected through a bypass. Distinguish absent/invalid/ambiguous sources. | 02A, 03A |
| A04 | Config stores absolute paths; environment overrides can resolve relative paths using process cwd. Standalone validation rejects children of PAH, paths with a `modules` segment and nested Git roots. | Keep standalone safeguards. Specify portable path references and reject ambiguous relative overrides; separately validate P2 bundle-owned trees instead of relaxing standalone validation. | 02B, 03D |
| A05 | `source_clone._clone_url` falls back to inferred same-account URLs; `clone_missing_sources` visits shared plus all Git components, not a selected installation plan. | Retain existing-destination protection; remove inferred remote authority and require explicit approved identity, source and destination for selected missing components. | 02C |
| A06 | Normal setup uses one PAH `.venv` for all present Python components; optional install failures are caught; no independent selected installation profile. | Inventory selected components and distinguish successful required setup from optional failure. Independent environments are a proposed direction, not yet a safe replacement for in-process adapters. | 01C, 04B |
| A07 | Generic editable install uses `--no-build-isolation` but does not itself force `--no-index`; missing build tooling invokes pip upgrade. Shared bootstrap uses `--no-index --no-deps --no-build-isolation`. | Explicit offline execution policy and controlled local dependencies; no hidden build/index access or version upgrades. | 04C |
| A08 | Shared constraints are regex-collected across available sources, including optional extras not selected; bootstrap rejects wheel-only even though Environment can accept installed compatible assets. | Resolve selected dependency declarations with an appropriate packaging parser; verify local wheel provenance and bytes, distinguish source parity from installed-only readiness. | 04A, 04D |
| A09 | Doctor checks imports and entry points in host .venv only when source is present; shared checks version and asset presence, not public accessor/byte parity. | Independent source, interpreter, installed package, imports, entry points, asset and runtime observations, including wheel-only packages. | 04D |
| A10 | UI-12F-08 checks six graph/table asset hashes against source for specified interpreters; not currently a setup/doctor gate. | Reuse the probe and explicit source-only vs installed acceptance distinction; version 0.4.0 alone is insufficient. | 04D, 08A |
| A11 | Shell update normally runs host `git pull --ff-only`; `--latest-modules` and UI component update share `advance_latest_modules` (current tracked branch). UI local status can fall back to declared default-branch remote ref when upstream missing. Shared update is a separate path. | One inspection/update-plan policy, current upstream required for update, distinguish cached refs from fetched results, separate fetch/advance/install and verify state immediately before mutation. | 05A–C |
| A12 | `--no-pull` skips the host pull, not necessarily all network activity: `--latest-modules` still fetches; pip calls follow caller settings. | Separate offline policy from no-pull option; block all unapproved network-capable subprocesses and assets/tool downloads. | 02C, 04C, 05B |
| A13 | ComponentVersionManager still exposes legacy record/restore methods but refuses standalone sources without parent gitlinks. No complete install revision lock exists here. | Preserve legacy rejection; introduce explicit lock/history and non-destructive installed-environment rollback, never checkout-reset active work. | 06A–C |
| A14 | `full_tools._research_search_module_root` derives `modules/paper_searcher` from Reference Manager's imported package. Companion absent from location registry. | Declare companion identity and owner relationship without claiming a verified standalone package name or URL. Runtime repair remains P3 unless required to satisfy selected installation contract. | 01B, 03C / P3 |
| A15 | RuntimeRegistry and ModuleRegistry discover entry points in PAH interpreter; FullTools uses hosted compatibility imports. ModuleProcessLauncher executes adapter-supplied argv. | A separate environment cannot be assumed discoverable from host entry points. Plan explicit metadata/adapter discovery and process launch interpreter contract; keep legacy hosted mode until proven compatible. | 03C, 04B |
| A16 | setup defaults to skip asset/system provisioning; explicit asset scripts use network, and system-tool path may invoke package manager and release API. Doctor examines optional asset markers. | Keep defaults; selected optional capability readiness, separate explicit permissions for package/network/system changes. Never equate skipped provisioning with verified feature availability. | 04A/C, 07A |
| A17 | Host wrapper scripts choose a target interpreter with different precedence (doctor prefers existing .venv before PYTHON; setup/update honor PYTHON first). | Specify bootstrap interpreter vs target environment consistently; do not alter editor environment selection. | 03B, 04B |

Priority: A01–02 are manifest prerequisites; A03–05, A12 are source safety; A06–10/A15–17 are installation/readiness; A11/A13 are update/recovery; A14 spans declaration and deferred runtime integration.

## 3. Proposed manifest boundary (REL-LC-01B)

One versioned, declarative installation catalog owned by PAH Core. Proposed encoding: JSON with standard-library reading, to preserve current Python >=3.10 without adding a bootstrap parser dependency; no final format chosen by this audit. Do not make `pah.components` a second hand-edited catalog after migration. Prefer loading validated declarations and projecting existing PythonComponent/GitComponent/etc. interfaces until consumers are migrated. Packaging tests must prove the catalog is present in an installed wheel, not only a source checkout.

Keep four different records separate:

| Record | Owner | Contents |
|---|---|---|
| Ecosystem declaration | PAH source | Stable component IDs, display names, roles, owner repo names, known distribution identifiers, declared entry points, capability-specific extras, dependency relationships, declared source/revision hints and provenance. |
| Local source configuration | Existing source_locations state | Machine-local paths, explicit overrides, classification, separately approved remote identity; do not commit absolute local paths or secrets. |
| Installation plan/profile | Local user selection | Selected components/extras, dependency closure, target environment, approved acquisition and execution policy. No workspace enablement mutations. |
| Observed state / lock | Lifecycle probes / REL-LC-06 | Actual source and installed fingerprints, interpreter identity, revision and test results, observation time, status, unknowns. Never derive observed readiness from declaration. |

Manifest fields proposed (not yet a runtime schema):

- `schema_version`, `components` keyed by stable component ID; explicit alias migration rules for `research_search`/`paper_searcher` and existing shared aliases.
- `role`: host, required infrastructure, application, companion; `required_for` installation/profile relationship rather than assuming all six apps required.
- `source`: declared repository label, allowed source kinds, optional declared remote with provenance, revision hints with provenance. Unknown values stay null; branch names in an archive are not immutable revisions. No inferred account or URL.
- `package`: distribution name where verified/declared, owner metadata reference, selected extras, import/entry-point probes. Owner pyproject remains dependency authority; avoid copying every transitive version into PAH.
- `dependencies`: component dependency edges and applicable capability/extra predicates, range as declared, evidence/verification status. Unknown relationship is not satisfied by default.
- `verification`: capabilities/probe identifiers, expected artifact kinds; no executable shell expressions or untrusted commands supplied by manifest data.
- Distinguish required-for-host, required-for-selected-application and optional-feature dependencies. Do not confuse package extras with workspace profiles or scientific configuration.

Validation gates: unknown schema versions fail explicitly; duplicate IDs and ambiguous aliases rejected; dependency references must exist; dependency cycles rejected or explicitly modeled before scheduling; no silent defaults for missing required fields; deterministic projections preserve the current keys and install extras. No path resolution, network call, package import or installation as a side effect of parsing a declaration.

## 4. Proposed initial component identities

The companion is distinct from the six primary applications. Observed package metadata and declared PAH hints are recorded separately in the evidence JSON. The current host package metadata provides `project-assistant-host`; five owner pyprojects (PAH_Shared, ML_Lab, pyPIQUE, Code Analyzer, HSQA_DBN) were inspected from available local sources. Document Workbench, Reference Manager and the companion were not supplied in this conversation as current standalone snapshots; only PAH declarations are used for them. Request current snapshots before verifying their owner-specific behavior or patching their repositories.

| Key | Role | Owner repository / source label | Current host extra | Proposed requiredness |
|---|---|---|---|---|
| pah | host | Project_Assistant_Host | base | all profiles |
| pah_shared | infrastructure | PAH_Shared | host graph extra today | all supported profiles |
| code_analyzer | app | Code_Repository_Cataloguer | web | selected |
| pypique | app | pyPIQUE | full | selected |
| hsqa_dbn | app | HSQA_DBN | visual | selected |
| ml_lab | app | ML_Lab | ui | selected |
| tech_documents | app | Research_Document_Workbench | web | selected |
| reference_manager | app | Research_Paper_Repository_Manager | web | selected |
| research_search (proposed canonical mapping pending) | companion | Literature Review Collector / paper_searcher (roadmap label) | unknown | selected companion capability; owner contract pending |

Do not assert a verified remote, tracked branch, commit, package install or runtime readiness from archive filenames or host hints. The available owner metadata shows `pah-shared>=0.4,<0.5` in the relevant web/visual/full/ui extras for four apps; host graph extra has the same range. Other owner declarations must be checked separately. HSQA_DBN installation contract audit does not reopen its interface redesign.

## 5. Decisions carried forward to implementation

1. Format and placement: JSON proposal; choose final schema and packaged resource location in 01B. No second persistent settings store.
2. Required shared infrastructure: full supported installation must fail readiness when shared dependency missing/incompatible; diagnostic host access may remain available. Enforce in 04D with tests, not an unannounced startup break in 01B.
3. Environments: independent scientific environments preferred, but host discovery and legacy in-process integration need explicit compatibility bridging. Resolve per-component in 04B; no silent migration of existing venvs.
4. Local/offline policy: local acquisition by default. Remote fetch/clone, index access, system package actions require separate explicit approval. Development remains private/local-only.
5. Profiles: installation profiles are distinct from workspace enablement, and must include transitive required infrastructure. P2 lab bundle assembly remains separate; do not allow arbitrary nested source trees in standalone mode.
6. Updates/rollback: explicit review of revision and dependency consequences before execution, preserve worktree and untracked data, no automatic stash/reset/branch switching; recover installed environment separately from development source.

## 6. REL-LC implementation sequence and acceptance

- 01B canonical declaration and compatibility projections; 01C profile closure and selection.
- 02A source classification; 02B local registration/archive extraction; 02C explicitly authorized acquisition.
- 03A resolver consolidation; 03B setup/discovery migration; 03C runtime/assets/doctor/test consumers; 03D Environment and portable configuration.
- 04A owner dependency audit; 04B target environments; 04C local dependency installation; 04D actual shared/installed verification.
- 05A state inspection; 05B reviewed update execution; 05C Environment integration and reinstall/verification.
- 06A lock; 06B reconstruction; 06C non-destructive recovery/history.
- 07A failure paths; 07B integrated lifecycle acceptance; 08A clean-machine runner; 08B final acceptance/documentation and P2 gate.

Existing regression anchors: `test_source_location_configuration.py`, `test_src07_standalone_component_versions.py`, `test_setup_force_download.py`, `test_offline_editable_install.py`, `test_pah_shared_bootstrap.py`, `test_ui11_shared_infrastructure.py`, `test_ui12_shared_assets.py`, `test_ui12f08_cross_consumer_acceptance.py`. Some tests encode the current optional-shared/inferred-URL legacy behavior; update them intentionally when replacing that behavior, not to mask regressions.

Acceptance must include both source-level tests and actual installation/readiness on the user's demo and independent clean/offline-capable machines. No installation, package downloads, external remotes, application launch or destructive cleanup is performed by this audit. Missing current owner snapshots and unverified live state are open evidence gaps.

## 7. Roadmap / completed-work delta

- P0 UI implementation delivered; live integrated acceptance remains pending.
- REL-LC-01A: source audit and design delivered; no runtime changes.
- REL-LC-01B: next, canonical ecosystem manifest and compatibility projections.
- REL-LC-01C through 08B: pending; 24-patch plan unchanged.
- P2 distribution assembly and P3 runtime integration remain pending; HSQA_DBN redesign separate; LT-01 full ecosystem synchronization deferred.
- Canonical Universal Roadmap and ledger files were not supplied as current source for this patch; this document is a delta only.

Validation of this audit: 37 existing local regression tests passed (`test_source_location_configuration.py`, `test_src07_standalone_component_versions.py`, `test_offline_editable_install.py`, `test_ui11_shared_infrastructure.py`, `test_ui12f08_cross_consumer_acceptance.py`) with `PIP_NO_INDEX=1`, `PAH_LOCAL_ONLY=1`, `GIT_ALLOW_PROTOCOL=file`. Local fixture repositories only. These baseline tests do not prove the proposed manifest is implemented. No application or HTTP acceptance was attempted.
