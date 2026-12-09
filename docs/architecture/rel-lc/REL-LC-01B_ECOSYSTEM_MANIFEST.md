# REL-LC-01B — Canonical ecosystem declaration

Status: implementation delivered; source regression and isolated wheel resource verification performed; live installation acceptance pending. Builds on REL-LC-01A and UI-17B, not a new audit of live checkouts.

## Canonical static declaration

`pah/ecosystem_manifest.json` is the package-owned schema-v1 catalog. `pah/ecosystem_manifest.py` reads it using Python 3.10-compatible standard-library APIs and produces frozen component/package/dependency records and read-only component/alias maps. No commands, installed module imports, local path lookups or network requests are performed in parsing. Invalid/missing resources fail visibly instead of falling back to a parallel catalog.

The nine identities cover `pah`, `pah_shared`, the six primary applications, and `research_search` (alias `paper_searcher`). The companion's owner package and repository identity are unresolved: no source mapping, acquisition or install projection is invented. Document Workbench and Reference Manager metadata remains host-declared/unverified until current owner snapshots are supplied. Four owner application extra dependencies on PAH_Shared are based on the archive metadata recorded in 01A, not live package probes. Host -> shared is a required-infrastructure policy edge with the range observed in the existing graph extra. All supported installation profiles must include host and shared. Unknown owner dependencies are not evidence of dependency completeness.

Schema v1 stores declared repository labels, not absolute paths, and stores only existing legacy Git hints with unverified provenance. Neither branch hints nor the previously declared URLs establish actual repository identity, remote approval or a locked revision. Source kinds are declarations for future lifecycle support, not claims of current archive/bundle installation support. Schema v1 dependency constraints support the stable numeric comparison forms needed by the current declarations; general package dependency resolution remains 04A/04C. Extra-conditioned edges describe the default selected extra only, not a complete inventory of all owner extras.

Validation rejects missing or unknown fields, duplicate JSON keys, colliding aliases, duplicate package/source identities, malformed declarations, missing dependencies, dependency cycles, missing required host/shared identities or shared edge, and mismatched default-extra edges. Source-relative compatibility test paths are validated; no executable probe commands are accepted as schema fields. The trusted packaged manifest is not a user-editable configuration or a remote acquisition authorization.

## Compatibility migration

- `pah.components.ECOSYSTEM` is the canonical static catalog for consumers. The existing `PythonComponent` and `GitComponent` classes and tuples are derived from it with preserved order, values and install extras. The seven Python entries and six Git application entries intentionally remain unchanged; shared bootstrap is separate and the unresolved companion is excluded. BrowserAsset and SystemTool declarations are left in place for the dependency/asset audit.
- `source_locations` derives `KNOWN_KEYS`, `SOURCE_NAMES`, `DISTRIBUTIONS` from the application/infrastructure declarations. Saved `.pah/source_locations.json`, environment variable precedence, and source resolution/validation behavior are unchanged. The companion remains excluded from source registration.
- Shared infrastructure diagnostics derive their identity, label and requiredness from the declaration. `enforced_by_setup` remains false; 04D must reconcile actual setup/doctor readiness and owner constraints. Host pyproject dependencies and legacy setup behavior remain unchanged in this migration.
- The manifest is explicitly included as setuptools package data. No new dependency or new persistent settings store is introduced.

## Validation and known gaps

99 targeted tests passed under `PIP_NO_INDEX=1 PAH_LOCAL_ONLY=1 GIT_ALLOW_PROTOCOL=file`, including the new schema and projection parity tests and the existing source registry, bootstrap, source owner and shared diagnostics tests. All seven acquisition fixture tests passed in a separate run with offline-mode flags unset and `GIT_ALLOW_PROTOCOL=file` (local fixture repository transport only). A broad 134-test run under offline-mode flags had 128 passes and six failures; all six reproduced unchanged against the 01A baseline. Two acquisition tests require the separate invocation noted above. Four legacy Git lifecycle tests still expect detached checkout switching, canonical branch/remote behavior or nested update semantics superseded by standalone lifecycle rules; retain as known regression debt for 05/07 rather than change their assertions here.

A PAH wheel was built from an isolated source copy with `pip wheel --no-index --no-deps --no-build-isolation`, installed into an isolated target with `--no-index --no-deps`, and imported outside the source tree. The packaged manifest bytes matched source and all nine declarations, seven Python projections, six Git projections and seven configurable source IDs were readable. This verifies packaging, not Flask availability, full dependencies or runtime readiness. No live application installation, external repository access or dependency download took place.

## Roadmap delta

REL-LC-01A/B delivered, 2/24 patches. REL-LC-01C next: profile selection, required dependency closure and explicit unresolved-owner diagnostics. Actual profile-driven installation remains later, as do source classification, verified acquisition, environment migration, safe updates, revision locking and clean-machine acceptance. Existing inferred legacy acquisition behavior is not removed until 02C; local-only restrictions still apply. HSQA_DBN interface redesign, P2 and LT-01 remain outside this patch. Canonical universal roadmap and ledgers not overwritten.
