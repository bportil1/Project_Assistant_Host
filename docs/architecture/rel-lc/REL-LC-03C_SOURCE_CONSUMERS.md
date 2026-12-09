# REL-LC-03C — Runtime and infrastructure source consumers

Status: delivered implementation for host-side source consumers; installed and live
acceptance pending. Builds on REL-LC-03B. No application owner source modified.

## Ownership and changes

- Doctor observes each canonical source via `resolve_source`, reports the complete
  observation, and does not run application import or entry-point probes for an
  ineligible source. Invalid configured/present application sources fail overall
  readiness; implicitly absent optional sources remain nonfatal. Revision rows
  for ineligible sources carry the observation without invoking legacy Git status
  inspection. Setup-scoped Doctor still respects its selected sources.
- Workbench browser assets resolve against `require_source` (or setup's pinned
  selection). All declared asset/script paths must resolve inside their owner.
  Invalid sources or escaping paths result in explicit failures rather than
  invoking scripts. Direct lifecycle asset provisioning refuses to run scripts
  when `PAH_LOCAL_ONLY=1` or `PIP_NO_INDEX=1` (already present assets may be checked).
  This does not sandbox an authorized owner script or replace its own network policy.
- Shared constraint collection reads eligible standalone owner sources only; a
  supplied selection is revalidated. Invalid sources are visible through Doctor,
  not treated as authoritative requirements. Shared bootstrap requires the
  canonical eligible local source, including explicitly supplied source arguments.
  The infrastructure snapshot exposes source status independently of installed
  package status. `enforced_by_setup` now reflects 03B's selected readiness gate;
  full package/asset parity and standalone Doctor requiredness remain 04D work.
- Lifecycle compatibility runs use canonical source observations, report blocked
  invalid or explicitly unavailable sources, and refuse declared targets escaping
  the owner. Explicit selected-component compatibility runs and reinstall operations
  use `require_source`; optional implicit absence is not an explicit success.
- Host application catalog and runtime entry-point discovery call the same
  editable-source check before loading known owner distributions. PEP 610 editable
  metadata must point to an eligible local source matching the selected source.
  An installed wheel or other non-editable install does not require a checkout.
  Third-party distributions and entry points without owner metadata retain the
  existing extension contract. Discovery errors are reported through existing
  registry error records. This is not an import sandbox, a provenance check,
  runtime environment isolation, or an installed-byte verification gate.

## Deferred consumers and scope boundaries

The legacy direct-import/hosted compatibility adapters and legacy nested Research
Search companion have not been rewritten. The unresolved Research Search owner
contract requires current source evidence (P3). A rejected entry point does not
prove every other import route is disabled. Independent application interpreter
selection and actual imported-package verification remain REL-LC-04B/04D. Existing
Git mutation paths and direct Component Versions revision status are still
scheduled for REL-LC-05; Doctor's revision inspection is now source-gated. Source
checks are observations, not locks against concurrent modification. Compatibility
tests and asset provisioning still execute explicitly selected trusted owner code;
this is not a sandbox for untrusted ZIP or Git content. Full offline dependency
installation enforcement is 04C. No changes to scientific projects, workspaces,
HSQA_DBN redesign or bundled distribution ownership.

## Local acceptance

New tests cover invalid component identity, selected-source constraint validation,
shared status and bootstrap, configured Workbench paths, escaping assets and test
targets, offline provisioning, selected compatibility/reinstall, editable source
mismatch/malformed metadata, entry-point rejection before load, and wheel-only
manifest discovery. Existing fixtures now declare actual component identities;
old embedded Demo compatibility test uses standalone pyPIQUE and its declared test
path. Tests remain local with pip disabled for network and Git file transport only.
No live owner package or web server launched. Python 3.13 Linux tested.

The three legacy updater assertions about detached HEAD, predetermined branch and
canonical remote URL reproduce on the unchanged 03B baseline and remain pending
REL-LC-05/07. HTTP tests requiring Flask and a real installed Code Analyzer adapter
cannot run in the isolated environment. No claim of live acceptance.

Roadmap delta: REL-LC-03C host implementation delivered; 9/24 planned P1 patches.
REL-LC-03D next (Environment integration and portable source configuration).
Canonical Universal Roadmap and ledgers not edited.
