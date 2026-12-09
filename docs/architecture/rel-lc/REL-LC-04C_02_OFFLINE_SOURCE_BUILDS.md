# REL-LC-04C-02 — Offline source builds and legacy setup enforcement

## Scope and status

Host-only continuation of REL-LC-04C-01. New wheel provisioning remains the
recommended independent environment path. No owner dependency declaration,
scientific operation, live environment binding or runtime activation changes.

## Explicit build pipeline

- `pah.offline_source_builds prepare-builder COMPONENT --wheelhouse DIR
  --destination NEW_DIR` creates a new build-only venv outside the selected
  source. Local binary packages only; inherited pip configuration scrubbed;
  owner wheels excluded from the builder pool. Install selected PEP 518 build
  requirements and pip>=23; verify dependency metadata and `pip check`.
  Failure retains the new directory and log, never registers the builder.
- `pah.offline_source_builds build COMPONENT --build-interpreter PYTHON
  --wheelhouse OUTPUT_DIR` requires a validated canonical source, static
  project name/version and an explicit build backend. Preflight installed
  backend requirements in the selected interpreter. Build using an isolated
  Python invocation of pip wheel with no index, no deps, no build isolation,
  and build dependency checking. No acquisition from source distributions.
- Git staging uses tracked and nonignored current working files; extracted
  staging uses regular files outside known cache/runtime/build directories.
  No Git metadata, symlinks or nested Git submodule directories. Locally
  deleted tracked files are not restored. Sources and parent paths must be
  trusted and stable during the operation; this is not a transactional snapshot.
  Extracted trees may contain other user data; use curated source-only archives.
- Recheck canonical source identity; validate the output wheel's distribution,
  version, metadata and dependencies; publish using a same-filesystem hard link
  without replacement. Output includes SHA-256. No provenance assertion.
  An existing filename is retained even if the new build has different bytes.

## Legacy setup

Offline means PAH_LOCAL_ONLY or PIP_NO_INDEX enabled. The lifecycle pip runner
accepts only its existing local editable install recipes, validates static
project/build metadata, rejects direct references, and checks the selected
runtime and build dependency closure in the actual target interpreter. It
then executes pip with no index, no dependencies, no build isolation and a
sanitized environment. Verify installed metadata/extra closure afterwards.
PAH_Shared bootstrap uses the same lifecycle runner. Missing build tools or
runtime dependencies fail rather than being acquired implicitly. Existing
editable packages can still be replaced by local editable installs; these
are intentionally not transactional. No package dependency is upgraded by
this offline legacy path. Use independently provisioned environments for
new installations. Online legacy setup retains its previous behavior.

Selected setup shared constraints now use PEP 508 metadata and selected
default extras, excluding inactive markers and unrelated extras. This planning
step uses the lifecycle interpreter's markers, normally the existing host
venv or base interpreter for its creation. Actual offline preflight checks
use the destination interpreter. Unscoped legacy diagnostic text scans and
stable-numeric shared compatibility evaluation remain for later reconciliation.

Offline lifecycle update refuses pull/latest operations; direct asset and
system tool provisioning refuse automatic execution. Git clone authorization
uses the same recognized offline flag values. Separate component updater and
repair scripts remain subject to their existing contracts and future REL-LC-05
migration. These guards constrain managed package acquisition, not arbitrary
trusted build hooks, Python startup, owner code or subprocess network access.

## Acceptance and follow-up

New tests exercise real local wheel building and builder provisioning, source
preservation, wheel nonreplacement, identity and dependency preflight, marker
handling, source snapshot policy, pip sanitization, offline lifecycle guards,
and selected shared constraints. Actual PAH_Shared source (snapshot 5 plus
04B-03A) also built offline; editable installation and shared telemetry import
were exercised in a temporary locally prepared builder. No scientific wheels
or actual user environments were installed. Python 3.10 and Windows remain
unverified. Older environments without packaging/tomli must be bootstrapped
locally before running this CLI. Build logs are returned on pip wheel failure;
new failed builder environments retain their log. No automatic rollback.

Roadmap delta: 04C-01 and 04C-02 implementation delivered; 04D must implement
installed revision/fingerprint and required shared verification, before enabling
production independent launches. Lock manifests, rollback and full clean-machine
acceptance remain REL-LC-06–08. No changes to canonical external ledgers.
