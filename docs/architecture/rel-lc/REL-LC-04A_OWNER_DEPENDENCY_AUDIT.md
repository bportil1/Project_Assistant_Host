# REL-LC-04A — Owner dependency audit (stage 2)

## Scope and baseline

Completes the static dependency classification gate started in `REL-LC-04A_HOST_DEPENDENCY_AUDIT.md`. This companion supersedes that document's pending-owner-evidence status, not its host findings. Five new owner snapshots were supplied December 9, 2026. The other three exact December 4 archives were recovered from the user's file library with the user's explicit confirmation that those repositories had not changed. No old patch was reapplied to these owner archives and no assumption is made about uncommitted changes outside them.

| Owner | Archive | Evidence basis |
| --- | --- | --- |
| PAH_Shared | `PAH_Shared-main(5).zip` | New upload |
| pyPIQUE | `pyPIQUE-main(9).zip` | New upload |
| HSQA_DBN | `HSQA_DBN-refactor(13).zip` | New upload |
| ML_Lab | `ML_Lab-main(10).zip` | New upload |
| Code Analyzer | `Code_Repository_Cataloguer-main(6).zip` | New upload |
| Document Workbench | `Research_Document_Workbench-main(4).zip` | December 4; user confirms unchanged |
| Reference Manager | `Research_Paper_Repository_Manager-main(2).zip` | December 4; user confirms unchanged |
| Literature Review Collector | `Literature_Review_Collector-main(1).zip` | December 4; user confirms unchanged |

`REL-LC-04A_OWNER_DEPENDENCY_EVIDENCE.json` records SHA-256 archive and source-file fingerprints, unverified ZIP comment revision strings, exact requirement declarations, entry points, package-data declarations, source anchors and static import observations. Archive comment strings are not independently authenticated Git commits. Host reconstructed from the supplied PAH archive and delivered patch chain through the host audit; not a live checkout observation. All eight archives passed ZIP integrity checks. The eight metadata documents, 52 hashed evidence files and 55 anchors were verified against original ZIP bytes. Static AST scan parsed 715 non-test, non-doc, non-script Python files without syntax errors on the available interpreter; its import observations are not a complete dependency graph or runtime proof. No owner code, build hooks, provider operations, asset scripts, hardware checks or package installation ran.

## 1. Exact owner declarations and activation

All eight declare Python >=3.10. Exact requirement strings and extras are in the evidence JSON; the following table summarizes the active profile intent rather than inventing a resolved transitive environment.

| Component / distribution | Version | Base requirements | Host-selected extra and requirements | Build backend requirements |
| --- | --- | --- | --- | --- |
| PAH_Shared / `pah-shared` | 0.4.0 | Explicit empty list | None | setuptools>=68 |
| pyPIQUE / `pyPIQUE` | 0.4.0 | Explicit empty list | `full`: bandit>=1.7.3, Flask>=3.0, pah-shared>=0.4,<0.5 | setuptools |
| HSQA_DBN / `hsqa-dbn` | 0.1.0 | numpy, pandas, scipy, scikit-learn, torch, geomloss | `visual`: dash>=2.16, plotly, pah-shared>=0.4,<0.5 | setuptools>=68, wheel |
| ML_Lab / `ml-lab` | 0.32.0 | numpy>=1.24, pandas>=2.0, scikit-learn>=1.3, joblib>=1.3 | `ui`: Flask>=3.0, pah-shared>=0.4,<0.5 | setuptools>=68, wheel |
| Code Analyzer / `code-repository-cataloguer` | 0.1.0 | numpy>=1.24,<3.0 | `web`: Flask>=3.0,<4.0, pah-shared>=0.4,<0.5 | setuptools>=68 |
| Workbench / `research-document-workbench` | 0.6.14 | Field absent; no base requirements declared | `web`: Flask>=3.0,<4, nbformat>=5.10,<6, jupyter_client>=8.6,<9, ipykernel>=6.29,<8, nbconvert>=7.16,<8 | setuptools>=68 |
| Reference Manager / `research-paper-repository-manager` | 0.4.0 | PyMuPDF>=1.24 | `web`: Flask>=3.0,<4 | setuptools>=68 |
| Literature Review Collector / `research-paper-searcher` | 0.11.0 | Flask>=3.0,<4 | None declared | setuptools>=68, wheel |

All four currently declared owner shared dependency edges match the inspected default extra. No direct shared dependency is declared by Workbench, Reference Manager or Collector. Do not add one merely because a component belongs to PAH. Global host requiredness remains the separate policy from REL-LC-01B. PAH_Shared's present empty base requirement list does not justify bypassing dependency checks on future wheels.

Other owner extras:

- pyPIQUE `bandit`, `semgrep`, `semgrep-java`, `visual`; `full` does not include Semgrep, external scanners or rules.
- HSQA_DBN `full` includes pytest as well as visual requirements; `dev` contains pytest. Training packages including torch are base requirements, even for a selected CPU-only environment.
- ML_Lab `flask` is distinct from `ui`; `neural`, `energy`, `experimental-neural` each require torch>=2.0; `test` requires pytest>=7. Default UI is not evidence of working neural features. `neural/backend.py` lazy-loads torch. Its comparison workbench directly imports scipy for Spearman diagnostics and hosted adapter imports werkzeug; these are not separately declared direct requirements (currently expected through sklearn/Flask). Owner review and proper resolver verification are required; do not invent version constraints.
- Code Analyzer `dev` uses pytest>=8. Inspected ATLAS provider imports the in-repository parser; no Java/JDK or external parser dependency established by that code. Other language/provider capabilities must be checked independently.
- Workbench `notebook` has the four notebook packages but not Flask, `dev` uses pytest>=8. `requirements.txt` pins Flask==3.1.0 while `web` declares a range; treat the requirements file as a distinct install recipe, not a second automatically combined package authority. Owner must clarify pin policy before locking.
- Reference Manager `dev` lists pytest>=8 and Flask>=3.0,<4. Collector `requirements-dev.txt` includes base requirements and pytest>=8,<9, not a project extra.

## 2. Runtime adapters and environment isolation

All six primary applications provide `pah.runtimes` entry points. pyPIQUE, HSQA_DBN and ML_Lab additionally declare `pah.modules`. The exact targets are captured in the evidence record. The six independent process recipes use the interpreter in which the adapter executes (`sys.executable`):

| Owner | Process module | Context to preserve |
| --- | --- | --- |
| Code Analyzer | `code_analyzer.process_ui` | Selected repository root |
| pyPIQUE | `pique_py.process_ui` | Analysis target, owner runtime/handoff context |
| HSQA_DBN | `hsqa_dbn.process_ui` | Project, working/results roots, handoff JSON and instance-specific results |
| ML_Lab | `ml_lab.process_ui` | Project and results roots, instance-specific environment |
| Workbench | `tech_documents.process_ui` | Optional linked document resource; owner project registry |
| Reference Manager | `reference_manager.process_ui` | Optional library resource; explicit clearing of inherited library selection |

Changing only argv[0] is insufficient: host entry-point discovery, adapter status, artifact handling and context resolution still execute owner code in the current host interpreter. Workbench's status even returns available/launchable without testing Flask, demonstrating why presence of an adapter cannot establish runtime readiness. Existing host direct imports for hosted tools, code navigation and quality-model evidence remain migration obligations, not reasons to force scientific packages into every host environment.

`pah_jobs` imports are optional in pyPIQUE, HSQA_DBN, ML_Lab, Code Analyzer and Workbench, with no-op or unavailable fallbacks observed in the sources. Removing the host distribution from owner environments may therefore silently remove PAH telemetry even if applications still launch. Before activating isolated runtimes, provide a versioned, standalone-compatible producer-side telemetry contract (evaluate whether generic infrastructure belongs in PAH_Shared; do not migrate it implicitly), or maintain explicit verified compatibility mode until that contract exists. Avoid installing the full host just to recover monitoring. Test job identity and session/project scope through a real child process; preserve archived observations and avoid false success when telemetry is unavailable.

## 3. Capability-dependent requirements and offline behavior

| Owner/capability | Evidence and required verification |
| --- | --- |
| Shared presentation | Twelve .mjs/.css source assets present and packaged by wildcard. Verify installed bytes against selected source in each consuming environment, not just 0.4.0. Node is documented as JS test tooling, not Python runtime. |
| pyPIQUE scanners | Cppcheck and ShellCheck are optional local binaries, Semgrep needs selected extra and suitable local rules, SonarQube needs configured scanner/server. CWE catalog acquisition and other external operations need explicit permission. Offline model workflow must supply compatible saved catalog/rules/findings. |
| HSQA_DBN training | Torch is required, but accelerator selection is separate. CPU support, CUDA wheel architecture/driver and actual kernel execution must be verified only with explicit consent; no hardware probes here. Dash/Plotly visual capability must not be inferred from installed Torch. |
| ML_Lab neural/energy | Opt-in torch extras, CPU path where supported; no universal GPU dependency. Verify non-neural import/UI without torch and separately selected neural operation with the intended build. |
| Workbench notebooks/presentations | Jupyter packages activated by notebook/web extras. Local Quarto and TeX engines for relevant export paths, latexmk or Tectonic compilation, pdflatex and pdftoppm for native preview. `system_requirements.sh` invokes sudo apt and TeX/biber provisioning; do not run automatically. |
| Workbench browser assets | Actual template references CDN marked, DOMPurify, highlight.js, KaTeX, Mermaid and jsPDF, plus local Ace and Reveal.js. Source contains vendor scripts for Ace 1.44.0 and Reveal.js 5.2.1 but archive lacks their vendor files. Some CDN declarations are not exact patch pins. Offline rendering must be verified per capability; provisioning scripts fetch and replace asset directories, so are not read-only. |
| Reference Manager | PyMuPDF distribution imported as `fitz`; Flask required for web. No API-key values or library contents needed by installer. |
| Collector | Flask and owner web assets for local startup. Provider APIs and keys are capability-specific external retrieval, not installation prerequisites. Do not contact provider endpoints or read credentials during setup/doctor. |

Workbench and Collector pyprojects have no explicit package-data table despite web template/static files, and Collector uses root `run.py` without a declared console or PAH entry point. A source/editable install does not prove wheel completeness. Treat those as packaging acceptance gaps rather than proven missing wheel files until local builds and resource checks are performed. Reference Manager declares static package data; other owners also have relevant explicit data declarations. Asset paths in evidence identify archive presence, not browser readiness.

## 4. Research Search companion resolution

The actual standalone repository is Literature_Review_Collector, distribution `research-paper-searcher` version 0.11.0, import `paper_searcher`, base Flask>=3.0,<4, standalone `run.py` binding 127.0.0.1:8770 with `/research-search`. Its README explicitly says it does not import Paper Manager internals; no package-level dependency edge to or from Reference Manager is declared. Reference Manager's `research_search_routes.py` nevertheless expects its own `modules/paper_searcher/run.py`, starts it with the same interpreter and a fixed port, and suggests submodule initialization on failure. This is an observed optional runtime companion relationship, not a base pip dependency or proof of compatible independent launches. P3 REL-INT-01 must replace nested discovery with an explicitly configured owner service/interpreter and exact process identity; no auto-acquisition, no new embedded checkout and no global port-only readiness claim. Keep core Reference Manager usable when the companion is absent. No external remote URL inferred.

## 5. Canonical manifest reconciliation and next patch constraints

The manifest's existing known package IDs and selected extras match inspected metadata. Owner evidence for Workbench and Reference Manager is no longer missing; their `host_declaration_unverified` status is now historical. Collector identity is resolved by this audit. The executable manifest is intentionally unchanged in this documentation-only stage: changing flags or adding a companion installation projection would change profile execution and legacy setup behavior before its launch/package contract is ready. Reconcile owner identity evidence explicitly in REL-LC-04B/04C; do not mark Full or Research Workbench profiles runtime-ready on the strength of this static audit. Keep optional companion separate from primary application count and no required dependency edge for it unless policy is explicitly selected. Code Analyzer, Workbench and Reference Manager runtime entry-point declarations must also be reconciled with their actual owner entry points without breaking compatibility projections.

Implementation sequence for REL-LC-04B:

1. Introduce a host-owned component environment binding registry separate from editor environment selection, with an explicit interpreter identity and provenance; validate interpreter and metadata through a local read-only probe. Do not silently select an unrelated interpreter or inherit arbitrary PYTHONPATH. Existing installations stay in compatibility mode unless explicitly migrated.
2. Design owner-context serialization and trusted adapter discovery/launch in the bound interpreter. Preserve exact owner-generated commands and context validation, source consistency, instance identity and targeted supervision. Avoid importing incompatible scientific dependencies into the host. Keep a deliberate boundary for legacy hosted/direct-import features and stateful adapters; don't replace them with fake availability or stateless emulation.
3. Reconcile the newly verified manifest declarations, and distinguish declaration resolution from installed readiness. Test candidate interpreter changes, mismatched package/entry points, optional features, telemetry fallback and old shared-environment preservation before enabling isolated launches.
4. REL-LC-04C handles standards-based extras/marker evaluation, local wheelhouse and build prerequisites; REL-LC-04D handles package/asset parity, dependencies and readiness. Actual migration must use locally available verified packages and explicit permission. No new scientific code or HSQA_DBN redesign.

## 6. Roadmap delta

REL-LC-04A static host + all eight owner dependency audits delivered (11 of the original 24 planned patches); two deliveries for this one planned patch. Installed/runtime verification and owner packaging remediation remain pending, not accepted. REL-LC-04B next. Canonical Universal Roadmap, completed ledger, executable manifest and individual repositories unchanged. LT-01, HSQA_DBN redesign and P3 implementation remain separate/deferred as previously agreed.
