# REL-LC-03D — Environment source configuration and portable mappings

Status: implementation delivered; live HTTP and installed/runtime acceptance pending.
Baseline: supplied Project_Assistant_Host-main(9).zip and preceding delivered patches through REL-LC-03C (reconstructed from the prior verified tree). No owner repositories changed.

## Ownership and interface

Tools → Environment → Sources, versions & compatibility now has a local source configuration view. It uses the existing ComponentVersionManager lock and source_locations registry, not another persistent store. The nine manifest identities are represented, including host and unresolved companion (read-only). Saved mapping, effective candidate, origin, resolved path, classification, eligibility and diagnostic are separate observations. Explicit environment overrides make corresponding mappings read-only. Invalid or malformed registry data is surfaced, not silently replaced. The existing Component Versions & Sources dialog and legacy API response are preserved. The new source-only GET/POST `/api/components/source-configuration` does not depend on a successful Git version snapshot or run package imports, network operations or compatibility tests. POST requires an explicit key and path (or null to clear). Successful saves invalidate the manager's cached compatibility observation. Clearing a mapping resumes normal discovery, not necessarily the sibling default.

The UI refreshes when its Sources panel is selected, rejects obsolete GET responses, serializes mutations within that page, and requires refresh after an ambiguous save response. This is a controlled local observation, not evidence of an installed package or a running application. Relocation changes configuration only; reconcile editable installs explicitly and restart PAH when needed. Existing process registrations are unchanged. Legacy Git updater controls remain separate (REL-LC-05).

## Portable mappings

`python -m pah.source_locations configuration` prints saved/effective observations. Use the host's intended interpreter and checkout; the existing `--root` global option permits an explicit host root.

```bash
python -m pah.source_locations export-portable --base ~/cluster > sources.json
python -m pah.source_locations import-portable sources.json --base ~/cluster
python -m pah.source_locations import-portable sources.json --base ~/cluster --apply
```

The `pah-portable-sources@1` document contains only explicit saved component mappings under a common absolute directory chosen by the user. Absolute machine paths, environment overrides, automatically discovered sources, package versions, repository contents and credentials are not included. Export rejects invalid saved sources and mappings outside that base. Choose a common ancestor that covers every saved mapping, or register the desired sources separately. A portable file is a path mapping, not a source archive or a revision lock. Different machines can use different absolute bases. Directory layout beneath the selected base must match, or the document must be explicitly adjusted and previewed.

Import is read-only by default. It validates the schema, rejects duplicate JSON keys, absolute and traversal paths, escapes via symlinks, invalid component IDs, active environment overrides, and source identity/ownership mismatches. `--apply` validates all entries before publishing one atomic replacement of the existing version-one registry. It merges listed mappings, preserving unlisted mappings; it does not create/move repositories, install software, change workspace profiles or delete files. Re-running apply explicitly replaces listed mappings. The config remains `.pah/source_locations.json` with absolute validated paths; no schema migration is required. Apply is not a signed or revision-locked plan; it revalidates on each invocation. Use only trusted local base/state directories. Cross-process concurrent registry writes are not serialized; avoid simultaneous CLI imports and UI source edits. A source observation is not a filesystem transaction and cannot prevent subsequent filesystem changes.

## Validation and outstanding work

Local P1/UI/source regression: 284 passed, 3 skipped. New test module includes a native Chromium fixture using the shipped Environment markup and source handlers with controlled local responses. Actual Flask route test is skipped when Flask is missing; the two other skips depend on unavailable runtime/HTTP prerequisites. The known legacy Git updater failures remain outside this targeted suite. No dependency downloads, remote repository access or actual scientific launches. No Windows portability acceptance performed.

Roadmap delta: REL-LC-03D delivered (source management and portable mappings); REL-LC-03 implementation queue delivered. P1 10/24 planned patches delivered, not live-accepted. Next REL-LC-04A — dependency audit/classification, with current owner snapshots required for source-level verification where missing. Existing owner environment separation, installed revision/asset parity, dependency resolution, safe updater/rollback and clean-machine acceptance remain pending. HSQA_DBN interface renovation remains independent. Universal Roadmap and ledgers not overwritten.
