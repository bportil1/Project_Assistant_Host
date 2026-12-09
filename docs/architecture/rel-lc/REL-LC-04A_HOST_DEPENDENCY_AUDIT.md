# REL-LC-04A — Host dependency audit (stage 1, incomplete owner acceptance)

## Scope and evidence

Read-only review of the host reconstructed through REL-LC-03D. This stage records the host-owned contracts, historical owner declarations and requirements for fresh owner evidence. It is not a dependency lock, installation plan, package resolver, or approval to install, update, fetch or run any component. No runtime behavior or manifest declarations change. HSQA_DBN scientific and interface redesign remains separate.

Companion evidence: `REL-LC-04A_HOST_DEPENDENCY_EVIDENCE.json` records source hashes and anchors and the previously recorded owner package metadata from `REL-LC-01A_SOURCE_EVIDENCE.json`. Historical owner declarations are not promoted to current contracts; independent repository development can invalidate them. Current owner source snapshots are required before finalizing REL-LC-04A or migrating their environment/launch contracts. Do not silently retrieve or reuse old owner archives from other conversations as current sources.

## 1. Verified host dependency classification

| Scope | Declaration / observed behavior | Interpretation |
| --- | --- | --- |
| Supported Python | `>=3.10` | Check actual interpreter version/platform; source classifier needs tomli on 3.10 (not in host metadata). |
| Host runtime | `Flask>=3.0,<4` | Required package dependency. Transitive packages not pinned here. |
| Shared infrastructure | `pah-shared>=0.4,<0.5` in `graph` extra and manifest required policy | Required supported installation; setup gates readiness. Package metadata still optional and older INSTALL.md prose conflicts. |
| Host build backend | `setuptools>=68`, `setuptools.build_meta` | Separate build requirement. |
| Installer toolchain | pip, setuptools>=68, wheel | Actual installer probes these and may upgrade all three on failure; not equivalent to host runtime requirements. |
| Host development | `pytest>=8` (`dev` extra, requirements-dev.txt) | Explicit test workflow, not universal runtime dependency. |
| Static source inspection | Git CLI and TOML parser | Git is listed optional for repository lifecycle but classifier invokes it for ownership even for extracted sources; absent Git blocks source eligibility. Python >=3.11 has tomllib; 3.10 needs tomli before preflight. |
| Local browser editor | Ace 1.44.0 | Optional capability; script version, not installed asset observation. |
| Local terminal | xterm.js 6.0.0, fit addon 0.11.0 | Optional capability; script versions, not observed assets. |
| Host system tools | Git, Graphviz (`dot`), Quarto, LaTeX (`pdflatex`) | Capability-specific, not universal application requirements. Graphviz and Quarto have opt-in provisioning paths. |
| Workbench browser assets | Ace and Reveal.js | Host registry declares owner scripts/markers; current owner versions and dependency contracts unknown. |
| Shared browser components | graph pair and table module/style files | Required shared contract; UI-12 acceptance runner already checks six fingerprints. Bootstrap and Environment use narrower graph checks. |
| Scientific and hardware | No NumPy/Torch/CUDA in host runtime declaration | Do not promote application-specific scientific requirements into the host. |

The host uses requirements.txt for Flask and requirements-dev.txt for test dependencies; project metadata remains the package authority. Neither constitutes a platform-specific resolved dependency lock. The `vendor` script versions are declarations, not evidence of available files. Runtime shell/browser acceptance tools are test tooling, not host base requirements.

## 2. Historical owner observations — not current verification

The following are recorded in REL-LC-01A evidence. Exact requirement strings, archive hashes and entry points remain available there and in the companion JSON. No owner source was reopened or represented as current for this stage.

| Owner | Previously recorded base requirements | Host-selected extra / historical contents | Outstanding evidence |
| --- | --- | --- | --- |
| PAH_Shared | No Python runtime dependencies declared | None | Current packaging, public assets, dependencies, version and fingerprints. |
| pyPIQUE | No base requirements declared | `full`: bandit, Flask, pah-shared; semgrep extras are separate | Current actual imports, requirements files, analyzer binaries, optional extras, runtime adapter. Empty declaration is not proof that imports need no packages. |
| HSQA_DBN | numpy, pandas, scipy, scikit-learn, torch, geomloss | `visual`: dash, plotly, pah-shared; `full` also lists pytest | Current metadata and runtime/visual dependency contract after parallel development. Torch is historically a base requirement here, CUDA is not established by that declaration. No redesign. |
| ML_Lab | numpy, pandas, scikit-learn, joblib | `ui`: Flask, pah-shared; neural/energy extras list torch | Fresh owner metadata, optional scientific feature dependencies, launcher. Do not make Torch required for all ML_Lab installations solely on the basis of its optional extras. |
| Code Analyzer | numpy | `web`: Flask, pah-shared | Current package requirements, language providers and toolchain, runtime and public API. |
| Document Workbench | Unknown owner declaration | Host assumes `web` | Owner pyproject, browser assets, notebook/export dependencies, external tools, launch contract. |
| Reference Manager | Unknown owner declaration | Host assumes `web` | Owner metadata, reference workflows, Research Search integration. |
| Research Search / paper_searcher | Unknown identity and requirements | No verified package/extra | Actual standalone source identity and owner contract; do not infer a repository URL or dependency edge. |

No dependency compatibility is inferred from an archive's version number, an empty requirements list, a directory name, or a component's presence in a profile. Historical versions and extras must be compared to fresh owner evidence before migration. Full and Research Workbench profile blockers remain unresolved.

## 3. Remaining migration findings after REL-LC-03D

| ID | Verified host-side issue | Target |
| --- | --- | --- |
| D01 | Setup and all selected editable installations target the host `.venv`; process identity is not environment identity. | 04B |
| D02 | Module and runtime entry-point registries call entry_point.load() in the host process. Moving the owner package to another venv would remove host discovery or load old adapters. | 04B |
| D03 | Analyzer, documents and references integration objects directly import owner packages; app.py also imports pyPIQUE evidence and Code Analyzer navigation helpers. | 04B / P3 owner integration |
| D04 | Existing independent process supervisor accepts adapter-owned argv; no separate verified interpreter authority is enforced there. Preserve ownership, do not replace argv with browser-supplied commands. | 04B |
| D05 | EnvironmentManager is editor/workspace-scoped, falls back to sys.executable and may still build PATH from missing selected venv. It is not an installation environment registry. | 04B |
| D06 | Setup uses `--no-build-isolation`; build prerequisites must be prepared in the selected interpreter. Build tool probe is host-specific, not owner-specific. | 04B/04C |
| D07 | Shared constraints scan raw dependency text (and Code Analyzer requirements.txt), not PEP 508 marker/extra activation. Stable numeric comparison implements only a subset of version specifiers. | 04A completion/04C |
| D08 | Shared bootstrap pip uses `--no-index --no-deps`; current shared package historically has no runtime dependencies, but this cannot certify future owner dependencies. | 04C/04D |
| D09 | PAH_LOCAL_ONLY is checked for provisioning/acquisition, but editable pip command does not itself enforce offline index or direct-reference restrictions. PIP_NO_INDEX alone does not prohibit arbitrary build hooks or direct URL dependencies. | 04C |
| D10 | Python 3.10 preflight needs undeclared tomli; Git absence produces unknown ownership. Bootstrap prerequisites must be checked before source operations, not after environment creation. | 04B/04C |
| D11 | Doctor uses import find_spec plus selected API/entry-point probes; installation completion is not dependency graph consistency or live launch proof. | 04D |
| D12 | Shared version and graph existence/public-access checks do not establish current six-asset byte parity or actual consumer interpreter parity. Reuse UI-12F-08 evidence machinery. | 04D |
| D13 | Compatibility test execution uses the passed host interpreter and may install `.[dev]` on demand; owner development extras, isolated test environments and explicit dependency acquisition must be distinguished. | 04B/04C |
| D14 | Host package `graph` remains optional and INSTALL.md still describes shared as optional, conflicting with manifest requiredness and profile setup gate. Degraded diagnostics can remain accessible but cannot imply supported readiness. | 04D |
| D15 | Browser and system tool declarations are capability-specific; actual provisioning may access network or privileged package managers. Keep explicit opt-in and independently verify local availability, provenance and compatibility. | 04C/07A |

## 4. Proposed implementation boundaries (not a new approved schema)

- Retain component owner pyproject and declared requirement files as authorities for their own dependencies. PAH's ecosystem manifest describes component policy and selected extras; do not duplicate full third-party dependency lists in it.
- Separate declarations, activated requirements (extra and environment marker context), resolved dependency artifacts, installed observations, runtime probes and evidence of compatibility. Record source metadata hashes and interpreter/platform identity. Unavailable metadata remains unknown, not an empty requirement set.
- Use a standards-compliant requirement parser/evaluator with a locally verified bootstrap contract; do not extend ad hoc regexes to guess markers or PEP 440. Decide parser packaging only after checking fresh owner contracts and available build tooling.
- The host environment owns Flask, host services and shared assets; selected application environments own their runtime dependencies. PAH_Shared compatibility and parity are checked in every consuming interpreter. Do not assume same-version shared wheels have same bytes.
- Distinguish owner runtime discovery from adapter import. Design a versioned host-facing capability/launch contract before moving packages. Legacy direct imports must remain explicitly supported in a compatibility environment or be migrated to owner-controlled process APIs; no silent functionality loss or fallback to another project/interpreter.
- Do not reuse workspace editor environment selection as component installation state. Bind the absolute verified interpreter and environment identity to new instance launches; running instances remain bound to their original process.
- Offline wheel installation must account for Python version, ABI, platform, build backend requirements, optional extras, direct URL dependencies and transitive requirements. No hidden upgrades, network calls, global package changes or system-tool installs. Build hooks are executable owner code: no claim that pip flags alone sandbox them.
- GPU/CUDA/accelerator readiness is a separate explicit hardware-dependent probe; do not infer GPU readiness from torch import or install CUDA universally. Current HSQA_DBN and ML_Lab owner contracts must determine supported CPU/GPU choices. No hardware discovery or benchmark in this audit.
- Development tools (pytest, Node, browser fixtures) are separate from end-user runtime requirements. Missing optional feature dependencies produce scoped unavailable capabilities rather than misleading ready status or universal failure.

## 5. Owner evidence required to finish REL-LC-04A

Request fresh standalone ZIP snapshots from the user for PAH_Shared, pyPIQUE, HSQA_DBN, ML_Lab, Code_Repository_Cataloguer, Research_Document_Workbench, Research_Paper_Repository_Manager, and the actual Research Search/paper_searcher standalone repository if available. No changes to those repositories in stage 1. For each inspect current pyproject/setup metadata, requirements/locks, entry-point and adapter source, runtime and optional feature imports, asset scripts/markers, build and install instructions, and platform-dependent requirements. Do not run arbitrary owner code during static audit. Record missing owner evidence explicitly. If Research Search is unavailable retain its unresolved identity and blocked contract. If HSQA_DBN audit must wait for parallel redesign, record its installation-specific validation as deferred; do not edit scientific code.

## 6. Roadmap status delta

REL-LC-01 through REL-LC-03: ten planned patches delivered; live acceptance remains pending. REL-LC-04A: host-side stage delivered, owner evidence and final dependency classification pending. REL-LC-04B independent environment implementation remains pending, not authorized by this audit alone. No completed-work status upgrade for REL-LC-04A as a whole. Canonical universal roadmap and ledgers unchanged. HSQA_DBN redesign and LT-01 remain deferred from this workstream.

## Stage 2 follow-up (December 9, 2026)

The missing static owner evidence has now been collected; see `REL-LC-04A_OWNER_DEPENDENCY_AUDIT.md` and `REL-LC-04A_OWNER_DEPENDENCY_EVIDENCE.json`. The stage-1 pending-owner status above is historical. Static REL-LC-04A is delivered; environment migration and live verification remain pending. No executable manifest or owner repository changes are made by either audit stage.
