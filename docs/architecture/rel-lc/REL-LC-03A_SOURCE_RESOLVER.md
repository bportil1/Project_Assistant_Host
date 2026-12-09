# REL-LC-03A — Canonical validated source resolver

## Scope and decisions

The existing `pah.source_locations` remains the only local source registry.
No new configuration store, installer, dependency resolver or repository updater
is introduced. The canonical manifest owns component identities and defaults;
`pah.source_classification.inspect_source` owns static source classification.

`resolve_source(root, key)` selects exactly one manifest-owned candidate and
returns the existing immutable `SourceObservation`. Selection order is an
explicit environment override, a saved location, an existing default candidate,
local editable-install metadata, then the expected default location. An existing
file or dangling symbolic link at the default location is a candidate, not
absence. An editable metadata record is not validated in a separate discovery
implementation: its path is retained, including a stale or invalid path, and
classified by the same inspector used for explicit source registration.
Malformed saved configuration (including duplicate JSON keys) is reported as
an unverified resolution error; the registry is neither rewritten nor bypassed.
Explicit environment overrides retain their precedence over saved configuration.
Unknown identities raise an error; the unresolved companion remains unresolved.

`require_source(root, key, git_only=False)` obtains a fresh observation and
returns an absolute path only when standalone eligibility is established. Git-only
operations can additionally require an independent Git root. A prior observation
is not a transaction or authorization; executing consumers must recheck their
own prerequisites at the mutation boundary. Neither static identity nor Git
ownership establishes provenance, dependency readiness or runtime compatibility.

`source_snapshot(root)` returns `pah-source-snapshot@1`, including host,
required infrastructure, applications and unresolved companion. Each record is
an independent read-only observation, not an atomic filesystem/configuration
snapshot. Both installation verification and execution authorization are false.

The classifier rejects a source lexically inside the host even when a symlink
resolves outside it. Editable metadata is not authority for a clone destination;
explicit `--destination` is required in that case. Acquisition still uses staged
cloning and no-replace publication from 02B/02C.

## CLI

```sh
python -m pah.source_locations inspect pypique
python -m pah.source_locations snapshot
python -m pah.source_locations require pypique
python -m pah.source_locations require pypique --git-only
```

`inspect` and `snapshot` report observations even when unavailable; `require`
exits 2 and reports the reason when eligibility cannot be established. The
existing list, set/reset and acquisition commands remain available.

## Compatibility boundary

`inspect_resolved_source` delegates to `resolve_source`. `source_path`,
`resolved_python_component` and `resolved_git_component` are legacy path
projections, not install/update gates. They retain explicit fallback arguments
for existing consumers. Newly retained invalid editable metadata cannot be
returned as a legacy install path. The older lifecycle preflight and remaining
consumer-specific path checks are not removed yet: 03B migrates installer/setup,
03C migrates runtime/doctor/assets/compatibility, 03D integrates Environment,
and 05 migrates updater execution. Required PAH_Shared enforcement is still 04D.

## Acceptance and roadmap delta

03A delivered; 03B next. Source observation and strict path selection are
implemented. Existing installer and updater behavior is not fully migrated,
and live acceptance is pending. No remote access, package install, owner-code
execution or changes to scientific repositories are required by the new resolver.
Tests exercise invalid defaults, editable metadata, stale saved mappings, identity
revalidation, malformed configuration, Git-only eligibility and read-only CLI.
