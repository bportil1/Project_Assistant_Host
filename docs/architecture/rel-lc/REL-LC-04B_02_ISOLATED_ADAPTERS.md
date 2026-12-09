# REL-LC-04B-02 — Explicit isolated adapter execution and declaration reconciliation

## Scope

Build on 04B-01 staged environment bindings. This delivery is an executable adapter bridge for explicit checks, not automatic activation, independent installation, an RPC service or a replacement runtime registry. Existing launches, hosted tools, job aggregation and instance/session ownership remain unchanged. No owner repository changes. Do not turn a positive observation into a runtime-ready or installed claim.

## Reconciled owner declarations

The current Code Analyzer ZIP (6), and the December 4 Document Workbench ZIP (4) and Reference Manager ZIP (2) confirmed unchanged by the user, declare `pah.runtimes` entry points. Their three missing declaration pairs are now present. The latter two package identities and owner contracts are changed from host hints to archive metadata. The `full` and `research_workbench` plans therefore no longer have the previous primary-owner declaration blockers. All normal source, dependency and runtime gates still apply. Historical evidence files remain immutable; regression tests account explicitly for the three additions. No dependency edges were inferred.

Research Search's verified package identity (`research-paper-searcher`, repo `Literature_Review_Collector`) remains in 04A audit evidence. The executable schema v1 companion projection still blocks installation; companion support and standalone Reference Manager interoperability require their own deliberate migration. There is no new required Research Search dependency.

## Bridge and commands

Stage a trusted conventional virtual environment using the existing registry, then explicitly run checks from PAH:

```bash
python -m pah.component_environments stage ml_lab ~/cluster/ML_Lab/.venv/bin/python
python -m pah.isolated_adapters status ml_lab
python -m pah.isolated_adapters manifest ml_lab
python -m pah.isolated_adapters check-recipe ml_lab --project-root ~/cluster/ML_Lab
```

`--root PATH` before the operation selects a different host root. These commands require an existing staged environment containing the relevant package and declared metadata. There is no automatic installation or environment activation. `manifest` is supported only for owners declaring `pah.modules` (pyPIQUE, HSQA_DBN, ML_Lab); the six primary owners support `status` and `check-recipe` when their adapter and required dependencies can be loaded. The CLI uses the existing ModuleContext for an explicit project directory. Host-internal functions `inspect_adapter`, `inspect_manifest`, `prepare_process_spec` also support a typed ModuleContext where applicable. Context is serialized without silently coercing arbitrary objects or dropping the project, workspace and launch-session identities.

The bridge first re-probes the staged environment with 04B-01. It rejects missing/incomplete metadata and mismatched editable source identities; no host-interpreter fallback. It then invokes that exact interpreter with `-I`, a disposable working directory, JSON on stdin/stdout, inherited Python and host instance context overrides removed, and local-only flags. The worker rechecks prefix, executable, owner distribution uniqueness/version and exact selected entry-point pair/value before loading. It normalizes class, factory and mapping adapters. Only the selected manifest/status/recipe method runs; no launch/shutdown. Status is an observation of a fresh adapter, never of a live PAH-managed instance. The manifest is normalized through the existing host contract but not registered. Owner print output is not part of the protocol, and raw child exceptions/output are not returned. Timeout 30 seconds per subprocess. Trusted code and trusted environment are prerequisites: local-only flags and `-I` are not a network/OS sandbox, imports and adapter execution can have side effects, and concurrent mutation of the environment between observations is not an atomic attestation.

Recipe execution may have domain side effects. In particular, pyPIQUE can materialize feature datasets from input artifacts. This stage rejects contexts containing `input_artifacts` or `artifact_history` before invoking the interpreter. The six audited recipes use `[selected interpreter, '-m', owner process_ui]`, host-assigned port 0 and UI path `/`. Only this reviewed shape is accepted. Arbitrary commands, other interpreters, reserved Python/host context overrides, invalid env mappings or invalid working directories are rejected. `check-recipe` reports the argv and environment key names, never the env values. The internal function returns the recipe but does not start it. Changes to owner recipe shapes require contract review. No browser API or automatic probe is added.

## Activation and telemetry boundary

Do not switch existing applications to a staged interpreter yet. Five owners optionally use `pah_jobs` producer helpers; missing these helpers can silently degrade observation. A metadata/adapter check does not verify helper import, exchange compatibility, job ownership or stream behavior. Before activation, establish one reusable producer-side telemetry contract, keep PAH aggregation/ownership separate, verify actual owner environments and retain legacy hosted/direct-import capability access. Do not force-copy host source into each venv or silently install the full host. Keep artifact-bearing preparation and live process routing behind their existing authority. 04B-03 will address telemetry compatibility and activation gates. 04C manages installation; 04D verifies dependency and asset parity/readiness. HSQA_DBN interface renovation remains deferred.

## Acceptance and ledger

Static comparison of current audited archives: all six primary owner distribution identities, entry-point pairs and process-launch module targets match the executable declarations/recipe gate. Real local isolated venv tests use synthetic distribution metadata and executable fixture adapters, not installed scientific applications. Test scope includes class/factory entry points, manifest observation, exact interpreter recipe, context propagation, no host import, missing metadata, foreign context, reserved env overrides, wrong owner/recipe, failure handling and CLI privacy. Existing runtime and workspace session regressions are included. Linux Python 3.13.5; Windows/Python 3.10 and real application installation/adapter execution remain unverified. No public network access or dependency downloads. P1 remains 11/24 fully delivered; 04B-02 delivered as a substage, not complete 04B. Canonical roadmap and ledgers unchanged.
