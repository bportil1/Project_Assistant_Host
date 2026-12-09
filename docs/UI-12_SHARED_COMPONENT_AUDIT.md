# UI-12 — shared presentation parity audit and public asset repair

Status: **bounded first UI-12 patch; not ecosystem-wide migration acceptance.**
UI-10C/UI-11 identifies PAH_Shared as required infrastructure. UI-12 implements
part of D-08 (consumer-by-consumer parity before consolidation). The two supplied
standalone source snapshots are the evidence baseline; no external repositories
or installed scientific application sources were inspected. UI-11–17 are
cross-cutting requirements, not necessarily seven indivisible patches.

## Observed shared library inventory

All paths below are relative to the standalone PAH_Shared `src/pah_shared/static/`
folder. Package version in both `pyproject.toml` and `__init__.py` is 0.4.0.

| Shared component | Files / public interface | Evidence and boundary |
| --- | --- | --- |
| Read-only table | `table_view.mjs`, `table_component.mjs`, `table_exports.mjs`, `table.css`; Python `table_view.py` | Validated snapshots, sort/search/filter/page, cell activation, CSV/TeX/SVG/PNG. Partial server windows cannot masquerade as complete exports. |
| Editable matrix | `matrix_editor.mjs`, `matrix.css` | Consumer load/save/validation callbacks; keyboard, clipboard and draft history. Not a read-only grid replacement. |
| Read-only matrix | `readonly_matrix.css` | Styles and contrast; not a complete interactive scientific matrix viewer. |
| Plot | `plot_adapter.mjs` | Neutral validated SVG plot model; no scientific calculation. |
| Graph / hierarchy | `graph_adapter.mjs`, `hierarchy_adapter.mjs` | Neutral graph and hierarchy contracts; not equivalent to interactive graph navigation. |
| Interactive graph | `interactive_graph_view.mjs`, `interactive_graph_view.css` | Validated graph view, selection, fit/zoom, source tracing, overview/page navigation. No equivalent built-in graph export/fullscreen/window controls observed in this renderer. |
| Dialogs, selection lists, progress, workspace navigation | No dedicated generic shared components observed in this snapshot | Do not invent equivalence from styling or move host-specific controllers into the library. |

## PAH consumer crosswalk

| ID | Actual PAH surface and source anchor | Candidate / disposition | Parity gate before changing behavior |
| --- | --- | --- | --- |
| C01 | `pah/web/static/pah.js` / `qiTable` | Already shared `mountTable` | Preserve complete/partial scope, stable row identity, numeric vs display values, filtering, export and error handling. |
| C02 | `pah/web/static/pah.js` / `qiGraph`, `drawNetwork` | Candidate shared interactive graph; **retain existing renderer** | Preserve recorded graph roles, group ordering, path-edge index highlights, changed-node highlights, node inspector callback, edge tooltips, selection and read-only scientific interpretation. Need owner-defined stable edge IDs and revision, explicit trace authorization and browser parity. No inferred scientific semantics. |
| C03 | `pah/web/static/pah.js` / `renderCodeAnalysisStepDetail` representation-bundle table | Candidate future action-capable table; retain | Current/historical/invalid states, exact bundle path and fingerprint tooltip, per-row Use bundle command and refresh, permissions, selected marker. A generic cell callback alone is not equivalent to action buttons or authorization. |
| C04 | `pah/web/templates/index.html` / `component-versions-table`; `pah.js` / `renderComponentVersions` | Retain management table | Selection, local version/update actions and explicit approval; no new write paths or automatic updates. |
| C05 | `pah/web/static/pah.js` / `renderMatrixSummary`, `renderClusters`, `renderDuplicates` | Retain summary/list surfaces | Matrix summary is **not** a matrix: API requests `include_matrix: false`. Do not reconstruct or fetch full data implicitly. Cluster/duplicate owner semantics and coverage remain explicit. |
| C06 | `pah/web/static/job-monitor.js` / `renderTree`, `renderDetails`, `refreshOutput` | Future generic status/list visuals only | Preserve parent-child ordering, owner and job identity, state/reason, actual progress/output, live vs historical separation and polling. |
| C07 | `pah/web/static/module-instances.js` / `refresh`, `addButton`; `pah-workspace-overview.js` / `loadActivity`, `loadArtifacts`, `loadSessionHistory` | Future generic list/status visuals only | Explicit workspace/project/instance scope, lifecycle and artifact ownership, recorded outcomes, actions and errors; no automatic reconnect or writes. |
| C08 | `pah/web/static/source-evidence.js` / `loadPage` | Retain owner-verified paginated finding selection | Exact producer/project identity, source fingerprints, stale request guard and explicit verification; no all-data claim from a page. |
| C09 | `pah/web/templates/index.html` / `pahEnvironmentDialog`, `componentVersionsDialog`, `moduleInstancesDialog`; `workspace_overview.html` / `workspaceCloseDialog`; `welcome.html` / `pahWelcome` | Audit reusable dialog styling only | Retain focus, keyboard dismissal policy, unsaved/session close prompts, lifecycle behavior and accessible labels; native dialogs are not domain-neutral commands. |
| C10 | `pah/web/static/uca-layout.mjs`, `uca-editor-dock.mjs`, `uca-window-navigation.mjs` | Future shared presentation audit | Preserve editor pane docking, navigation, detached windows, scope and source revision checks. Do not transfer the code-analysis protocol into PAH_Shared. |

## Actual defect and repair

The interactive graph pair is in PAH_Shared's packaged static directory, but the
public `pah_shared.static_asset()` allowlist rejects both filenames. PAH's route
`GET /pah-shared/<asset>` previously serves only the four table assets; the UI-11
readiness probe checks graph file presence, not public accessibility. This can
report ready when the intended public accessor still rejects the graph assets.

Apply companion patch `UI-12A-PAH-Shared-public-graph-assets.patch` to PAH_Shared
first, then `UI-12B-PAH-shared-component-audit.patch` to standalone PAH. The shared
public accessor now explicitly allows both graph files; PAH's route serves just
its prior table assets plus the graph pair from the installed package. Unknown
names remain 404; known unavailable/empty assets return 503, not a vendored
fallback. For versions that require the graph pair, Environment readiness checks
both physical presence and public readability in the intended venv. No setup or
Doctor enforcement change, no downloads, no auto-install and no version bump.
Existing 0.4.0 installations must actually contain the repaired accessor; version
metadata alone is not evidence of the repair. An editable install reads the
updated checkout; a wheel install must be rebuilt/reinstalled explicitly offline.

## Migration decision gates and remaining scope

- pyPIQUE, HSQA_DBN, ML_Lab and Code Analyzer: **not audited at source level** in
  this patch. Obtain their current standalone snapshots before claiming parity.
- No scientific graph or table renderer is replaced. The existing shared QI table
  is retained. The graph public asset path is a prerequisite, not a mounted viewer.
- Confirm graph fullscreen, new-window and export requirements with each consumer;
  the shared renderer does not provide those interfaces in this snapshot.
- The supplied graph source has no hard total node/edge count validation cap;
  viewport/overview/page budgets remain. It still has a 16-metric-per-overlay
  validation ceiling; audit removal separately, with large-overlay tests and no
  silent loss. Older SU-02 docs describing 5,000/15,000 total limits are historical,
  not accurate for the supplied current graph validator.
- Do not introduce arbitrary operation limits, silent truncation, shared scientific
  state, duplicate write endpoints, or automatic cross-workspace navigation.
- Parity acceptance requires real consumer fixtures, source and revision identity,
  interaction and export comparisons, keyboard/focus checks, large-data coverage,
  and actual browser/host validation. Keep existing views until gates pass.

## Validation and roadmap

Run in the corresponding standalone checkout (with the repaired package available
in the PAH environment for the integration test):

```bash
python -m pytest -q tests/test_public_static_assets.py tests/test_readonly_matrix.py
node --test tests/test_interactive_graph_view.mjs
```

```bash
python -m pytest -q tests/test_ui12_shared_assets.py tests/test_ui11_shared_infrastructure.py tests/test_pah_shared_quality_tables.py tests/test_pah_shared_bootstrap.py
```

Completed-work delta: UI-12 initial PAH/PAH_Shared inventory and public asset repair
implemented; delivery/source test status does not establish live acceptance.
Pending TODO delta: UI-12 consumer-level parity and migration of approved reusable
components; UI-13–17 residual integrated acceptance; P1 permanent setup and Doctor
enforcement; P2 standalone handoff packaging. Preserve the existing Universal
Roadmap sequence; do not elevate deferred scientific tooling migration. The
canonical roadmap/ledger files are not in these two source archives, so this
record is a mergeable delta rather than an overwrite of those files.

### Source validation for this delivery

- PAH_Shared: 35 targeted Python tests and 38 Node tests passed against the
  patched standalone source (including public asset and graph/table regressions).
- PAH: 57 targeted Python tests passed, 9 HTTP route cases skipped because Flask
  is unavailable in the isolated test environment. No dependency downloads or
  live server/browser execution were attempted. The target-interpreter probe
  regression exercises actual local Python subprocesses with synthetic packages.
- PAH Python syntax and existing main JavaScript syntax checks passed.
- Re-run HTTP tests with Flask and the repaired PAH_Shared package present in
  the user's PAH environment. Skipped checks are not acceptance evidence.
