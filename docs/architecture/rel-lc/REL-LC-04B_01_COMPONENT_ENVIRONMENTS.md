# REL-LC-04B-01 — Staged component environment registry and interpreter observations

## Scope and status

First implementation delivery for REL-LC-04B. Baseline: supplied PAH archive plus preceding patches through both REL-LC-04A audits. The owner audit established six primary application runtime entry points and five optional `pah_jobs` integrations. No owner source was changed. HSQA_DBN scientific/interface renovation remains deferred. This stage is intentionally not activation of independent runtimes. Installing owner packages, remote discovery, running owner adapter entry points and moving job telemetry are not authorized by staging a path.

## Ownership and persistent contract

`pah.component_environments` is PAH's installation-scoped **candidate interpreter** registry, not a workspace setting, editor environment selection, module source registry, or scientific configuration. It persists `pah-component-environments@1` at `.pah/component_environments.json` under the PAH repository root (already ignored). Each canonical primary application ID maps to the absolute interpreter path and observed canonical environment prefix. A lock and temporary-file replacement protect cooperating CLI writers. Duplicate entries, malformed schemas and shared environment prefixes are rejected. Existing configuration is preserved on rejection; clearing removes only a mapping. Do not resolve the Python executable symlink before executing it: standard Linux venv interpreters may be symlinks to the base interpreter. Prefix identity, not the underlying executable inode, distinguishes environments. All paths are machine-specific. No second source registry is introduced.

The host interpreter, host `.venv`, base Python and environments with system site-packages enabled are rejected as independent candidates. Supported candidates are conventional venvs with Python >=3.10 and `bin` or `Scripts` interpreter placement. Conda or unconventional environment layouts are not assumed compatible. Distinct prefixes are required across staged applications. An empty venv can be staged for future installation, but its owner metadata is reported missing. The companion, shared infrastructure and host are not independent primary application bindings in this stage.

## Commands

From the standalone PAH checkout, using an available host Python:

```bash
python -m pah.component_environments list
python -m pah.component_environments inspect ml_lab --interpreter ~/cluster/ML_Lab/.venv/bin/python
python -m pah.component_environments stage ml_lab ~/cluster/ML_Lab/.venv/bin/python
python -m pah.component_environments inspect ml_lab
python -m pah.component_environments clear ml_lab
python -m pah.lifecycle doctor --json
```

`--root PATH` precedes the subcommand when a different PAH installation root is needed. The candidate interpreter must already exist; no venv creation, pip operation or owner code installation is performed. `inspect` never writes the registry. `stage` explicitly executes a trusted selected interpreter and publishes only its binding. `clear` never removes the venv or packages. `list` and Doctor's new staged-binding section do not execute candidate interpreters. An unavailable staged interpreter fails inspection without choosing a different interpreter. Existing runtime discovery, setup, compatibility tests, job handling and hosted compatibility still use their previous interpreters. Doctor's legacy readiness remains separate from staged configuration; a staged binding does not raise readiness or alter an existing application's process identity.

## Interpreter observation

The explicit probe uses `python -I -c` with PYTHON* overrides removed, local-only environment flags, a 30-second subprocess timeout, and only standard library metadata queries. No package imports, adapter calls, Git operations, installers, hardware probes or providers are requested. Python startup can execute installed `.pth` files: select only a trusted environment; this is not an OS sandbox and local-only flags cannot constrain arbitrary untrusted startup code. The probe reports the exact executable and Python version, environment prefix, and matching owner/shared/host distribution metadata. Missing and ambiguous distributions are distinct. The six owner runtime entry-point names audited in 04A are required observations; existing manifest `pah.modules` declarations are also checked. Entry-point targets are shown as metadata but not loaded or authenticated. Owner and shared editable metadata reuse the canonical selected-source validation boundary; mismatch or malformed editable metadata is reported unverified. A wheel does not require its source checkout. Installed metadata alone is not import, package contents, dependency resolution, extra activation, asset parity or telemetry evidence. The host distribution observation is not proof of a working `pah_jobs` contract. Sensitive raw direct URL metadata and child error output are not included in the report.

`pah-component-environment-observation@1` includes `metadata_status` (`observed` or `incomplete`), diagnostics, Python version, selected interpreter, prefix, distribution/entry point observations and explicit false fields for activation, dependency compatibility, installation verification and telemetry. The `observed` state means only the required metadata names were observed; it does not evaluate version constraints or verify the package entry-point target. The `owner_contract` field reflects the existing executable manifest. No installed readiness flags are inferred from the static audit.

## Next stages / activation boundary

- 04B-02: reconcile executable owner declarations and design/test adapter execution in the selected interpreter, including exact context serialization, independent process recipe preparation, manifest discovery, legacy hosted/direct-import boundaries, telemetry compatibility, and explicit activation. Do not activate with a missing/unverified binding or silently fall back. Review whether more than one activation delivery is needed before modifying host discovery.
- 04C: standards-based dependency and extra/marker resolution, offline wheelhouse, build prerequisites and selected environment installation.
- 04D: actual installed distribution compatibility, shared package/asset fingerprint parity, runtime readiness and required-infrastructure enforcement.
- Research Search remains an optional companion. The verified owner identity is recorded in the 04A evidence; its executable manifest and standalone launch/installation projection are not changed by this patch. Reference Manager's nested companion integration remains P3.

## Validation and roadmap delta

Real local venvs created with `venv.EnvBuilder(with_pip=False)` in test-owned temporary directories. Synthetic dist-info metadata tests deliberately declare non-importable entry-point targets to demonstrate metadata-only inspection; no actual owner package was installed. Tested separate prefixes, concurrent CLI writes, system-site/base/host rejection, incorrect entry-point names and ambiguous distributions, editable source disagreement, stale paths, malformed registry preservation, explicit CLI commands and Doctor's non-activating projection. Test suite: 267 passed, 3 skipped (existing HTTP/adapter-dependent tests). Linux Python 3.13.5; Windows and Python 3.10 execution unverified. Existing updater debt not part of this targeted suite. No actual owner runtime launch or live application acceptance. REL-LC-04B partially delivered; original progress remains 11/24 fully delivered, with 04B-01 delivered as a substage. Canonical roadmap and ledgers unchanged.
