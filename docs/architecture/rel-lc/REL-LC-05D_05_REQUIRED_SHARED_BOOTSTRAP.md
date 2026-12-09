# REL-LC-05D-05 — Required PAH_Shared bootstrap

## Scope and behavior

Fresh Core-only setup now uses the same reviewed source acquisition service as
Environment, before installation preflight completes. Default setup reuses an
eligible Shared source, or offers acquisition from a configured Git remote,
explicit Git remote, ZIP, or existing standalone source. A TTY is required for
interactive choices; noninteractive setup uses only explicit inputs or saved /
environment remote configuration. No URL is inferred, and no network permission
is persisted. Local transport is supported under offline policy. Network clones
require `--allow-network` or affirmative terminal confirmation for the reviewed
remote/destination; offline policy and inherited Git transport restrictions win.

The CLI options `--shared-remote`, `--shared-zip`, `--shared-source`, and
`--no-shared-acquisition` are mutually exclusive. Explicit source choices are
not combined with legacy bulk cloning. Existing valid sources are preserved even
if an acquisition option is supplied; relocation remains a separate operation.
No optional application is automatically cloned by ordinary setup. An invalid
selected source blocks rather than being silently substituted. Explicit profiles
remain strict about missing selected applications. `PAH_CLONE_DRY_RUN=1` does
not mutate a fresh setup.

Ordinary setup with a missing default Shared source after a failed or deferred
acquisition may install Core for repair and returns nonzero. The guidance is
conditional on Core installation succeeding; it does not imply missing Python
build/runtime dependencies have been installed. An explicit profile fails if
required Shared acquisition fails. Saved invalid or missing authoritative source
bindings still require explicit repair rather than implicit fallback.

Required Shared install and graph verification still use `bootstrap_pah_shared`
and Doctor. The bootstrap changes acquisition only; it never claims a cloned
source is installed. The existing installation worker and `update --no-pull`
explicitly disable acquisition, so neither can unexpectedly clone a source.

## Fresh interpreter dependency ordering

The host build-tool probe now includes `packaging>=23`; the selected constraint
calculation occurs after build-tool preparation. If the invoking Python lacks
packaging, the calculation uses the prepared host interpreter, with explicit
source paths, and runs only static metadata analysis. Scoped Doctor uses the
same fallback. The legacy offline editable installer still needs its previously
required local dependencies; neither source acquisition nor this change is a
network sandbox. Python 3.10 without tomli in the initial interpreter remains an
explicit preflight limitation.

## Acceptance boundary

Tests exercise real local Git acquisition, ZIP import and source registration,
plus controlled package-install and readiness probes. They also check retry,
noninteractive/interactive authorization, strict profile rejection and recovery.
No external Git transport or package download is exercised. A full Core-only
fresh machine run including actual Python dependencies, Shared installation,
HTTP/UI, ML_Lab acquisition/install and launch remains the 05D-08 acceptance gate.

## Roadmap delta

05D-05 implementation delivered; 05D-06 first-time setup wizard follows. The
Universal Roadmap and completed/pending ledgers are not replaced by this note.
