# REL-LC-02A — Read-only source classification

Delivered: source-observation contract and CLI, built on REL-LC-01C.
This does not authorize installation, extraction, registration or acquisition.

## Authority and behavior

`source_locations._source_candidate` is the existing precedence expressed once:
environment, saved mapping, existing default sibling, editable-install metadata,
then expected default. `source_path` retains the legacy path-only interface;
`inspect_resolved_source` classifies the selected candidate and its origin. An
invalid explicitly selected candidate is not silently replaced by another source.
The host and unresolved companion are separately handled for inspection.

`pah.source_classification.inspect_source` produces `pah-source-observation@1`:
component ID, candidate origin and path, resolved path, source kind, status,
diagnostic, expected/observed distribution, Git root, standalone eligibility,
installation_verified=false, execution_authorized=false. Static identity matching
uses parsed project.name and normalized distribution names, never directory name
alone. A valid observation is not proof of provenance, version compatibility,
trustworthiness, dependency resolution or installation readiness.

| Source | Classification / status |
| --- | --- |
| Independent Git checkout with matching package name | git / valid |
| Non-Git installable directory with matching package name | extracted / valid |
| Proposed bundle subtree with matching package name | bundled / unverified |
| ZIP candidate | archive / pending_extraction |
| Missing path | missing / missing |
| Wrong distribution or invalid path | invalid status |
| Path in modules/ or unapproved nested host tree | prohibited / invalid |
| Path owned by an unrelated Git parent | nested / invalid |
| Unreadable/damaged Git or unverified static identity | unverified |
| Companion without declared package identity | unresolved / unverified |

The extracted classification describes non-Git source, not verified ZIP origin.
ZIP contents are not inspected or extracted here. Explicit proposed bundle context
never grants standalone eligibility; P2 must verify bundle ownership and provenance.
Both lexical and resolved modules/ paths are refused; Git inspection uses local
rev-parse with inherited Git overrides removed. No owner code is executed. On
Python 3.10, locally available tomli is needed for static TOML identity parsing;
without it the result is unverified. Python 3.11+ uses tomllib. No new dependency
is installed automatically. setup.py-only sources likewise remain unverified.

## Local inspection

```sh
python -m pah.source_locations list
python -m pah.source_locations inspect pypique
python -m pah.source_locations inspect ml_lab --path ~/cluster/ML_Lab
```

The inspect command returns JSON. Exit zero means an observation was produced,
not that the candidate is eligible. Check status and standalone_eligible.
The list command displays source kind/status and diagnostics. Neither writes
configuration nor starts a process other than the local Git metadata probe.

## Acceptance and boundaries

17 new regression tests cover source types, identity, nested paths, symlinks,
Git inspection failure, inherited Git overrides, precedence and read-only CLI.
Targeted run: 116 passed, zero failures/skips on Python 3.13 using local fixtures
and file-only Git transport. The live machine and Python 3.10 were not exercised.
Legacy registration, setup, updater and runtime consumers still use their current
validation; migration is REL-LC-02B/03A and subsequent consumer patches. This
patch does not claim to enforce the new policy across installation operations.

Roadmap delta: REL-LC-01A–C delivered; REL-LC-02A delivered (4/24). Next:
REL-LC-02B safe local source registration and ZIP acquisition. Actual bundle
assembly remains P2; remote acquisition remains 02C and explicitly authorized.
