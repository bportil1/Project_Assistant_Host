# REL-LC-04C-01 — Explicit offline wheel provisioning

Delivered as the first part of REL-LC-04C. This is a host-only change based on the
REL-LC-04B-04 baseline; the owner audit and telemetry patches remain the owner
contracts. No application source changes. Production independent runtime
activation remains gated by REL-LC-04D. Do not mark 04C complete on this patch.

## Workflow

Supply a trusted, stable, local wheelhouse (one or more existing directories,
not recursive) containing the intended owner wheels, applicable updated shared
wheel, and complete compatible dependency closure. No wheel acquisition or
source wheel building occurs in this command. Use a new destination with an
existing parent. Run from the PAH host checkout using its trusted Python.

```sh
python -m pah.offline_provisioning plan ml_lab --wheelhouse ~/wheelhouse --destination ~/cluster/ML_Lab/.venv-isolated --stage
python -m pah.offline_provisioning provision ml_lab --wheelhouse ~/wheelhouse --destination ~/cluster/ML_Lab/.venv-isolated --stage
python -m pah.component_environments inspect ml_lab
```

`plan` performs static wheel metadata and destination validation, not a pip
resolution or compatibility test. The `provision` command creates a new venv
at its final location (venv scripts embed absolute paths). It invokes only
bundled ensurepip and local wheel installation, then pip check and the existing
metadata probe. `--stage` is optional; no activation. A pre-existing binding
must be explicitly cleared before registering a replacement. A concurrent
binding is also protected at write time. Failure leaves the new directory and
local log for inspection; use a different absent destination for a retry.
Never reuse or delete an existing venv automatically. The pip JSON install
report is diagnostic, not an installation lock or attestation; its local URLs
refer to the temporary wheel pool and are not durable acquisition sources.

The host now declares `packaging>=23` for PEP 508/440 wheel metadata validation
and `tomli>=2` on Python <3.11 for existing source classification. Existing
hosts without packaging must provision it from a trusted local wheel first.
The target Python must provide venv/ensurepip and a seeded pip supporting
`--report` (pip >=22.2). Older seeded pip is not automatically upgraded in
this stage; failure remains visible. `--with-build-tools` optionally includes
local setuptools>=68 and wheel in the new candidate, not a source build.

## Dependency policy

Default extra comes from the canonical manifest. `--extra` adds declared owner
extras; every owner wheel in the selected inventory must expose them. pip
resolves actual dependencies and markers for the new interpreter, not the host
text-scanning heuristic. Shared constraints come from the selected manifest
edges and required host shared policy; the five telemetry publishers (including
Workbench) also require a compatible shared wheel as an integration policy.
Reference Manager does not acquire shared solely by being a PAH application.

HSQA_DBN always requires `--torch-version`; ML_Lab requires it when selecting
neural, energy or experimental-neural. The exact PEP 440 version including any
local CPU/CUDA suffix is required; other Torch versions are excluded from the
resolver pool. PAH Core wheels are excluded. Ordinary ML_Lab excludes Torch;
an unexpected transitive dependency on it fails instead of choosing hardware.
The user selects platform-specific wheelhouses. No hardware discovery, driver
probe, GPU tests or automatic accelerator selection. A matching version is not
proof of accelerator support.

## Offline boundary and limitations

Static wheel filename/name/version checks and parsing every Requires-Dist reject
invalid requirements and all direct references, including inactive extras.
Only validated wheel files are exposed in a private wheel-only pool (hardlink
or local copy); HTML indexes and source archives are not exposed. Inherited
pip settings are removed; pip config is disabled and no-index, no-cache,
no-input, no-version-check and only-binary flags are explicit. The interpreter,
wheelhouses and destination parent must be trusted and not concurrently modified.
This is not an OS-level network sandbox; wheel-installed .pth code may execute
on interpreter startup. No wheel signature, runtime import, asset fingerprint,
source revision or provenance verification is claimed. The `pip check` result
is not comprehensive runtime readiness or proof of extras after later changes.

Legacy `setup.sh` editable installs and shared bootstrap retain their old
behavior. Their offline policy and source-build handling require a follow-up
04C stage; this new command does not silently redirect or replace them. System
and browser provisioning and research companion installation remain separate.
Actual owner wheel provisioning, Python 3.10/Windows, hardware-specific packages
and live application activation require acceptance. No external network access
or dependency downloads were performed in development.
