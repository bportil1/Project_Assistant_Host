# REL-LC-04D-02 — Shared infrastructure enforcement and staged runtime activation

## Scope and design

This host-only patch connects the 04D-01 installation verifier to the 04B-04
supervisor. It does not change owner source, scientific functions, installed
packages, project ownership, or the default legacy runtime. Staging remains
non-activating. No new persistent approval registry is introduced.

The conventional `.pah/installation-build-reports/<component_id>.json` paths
are local operator-supplied build records, not browser-selected paths. For the
three project-launch owners, both the application and PAH_Shared build report
must match the selected installed wheel and the current standalone source.
Legacy installations can continue to run without a managed receipt; they are
not eligible for the new isolated launch route without managed evidence.

## Verification sequence

1. Read the existing staged binding and re-observe the interpreter.
2. Validate managed provisioning evidence, RECORD hashes, selected dependency
   closure and current source/build digest relationship.
3. Probe host PAH_Shared in its actual interpreter with inherited Python paths
   removed; require current manifest version policy, unique distribution,
   public graph assets and the producer protocol capability. Match current
   canonical source graph-asset bytes when the source is available.
4. Probe the staged interpreter, also requiring imported shared package and
   exchange module files plus graph assets to match recorded installed files.
5. Reobserve the exact staged binding. The supervisor then runs the existing
   isolated adapter status, telemetry protocol exchange and recipe checks.
6. Launch through the existing instance supervisor, with existing explicit
   project/session context and exact instance monitor routing. No fallback.

The preflight CLI stops after step 5's metadata recheck; the actual recipe and
synthetic job exchange are launch-time checks. The legacy graph readiness probe
also now uses the public accessor and current source asset hashes rather than
only checking file presence, and setup/Doctor inherit that check. Only the
required interactive graph pair is compared by the host graph probe; full host
package attestation and unrelated browser/system capabilities are not claimed.
The independent environment's RECORD evidence covers all recorded package files.

## Browser integration

Workspace Home exposes a separate, explicit staged project launch form for
already-enabled ML_Lab, pyPIQUE and Code Analyzer, the existing audited project
context set. Page rendering reads only configuration; it does not probe or
execute candidates. The launch handler validates the same workspace project and
session, rejects unknown request fields, selects `legacy` by default, and never
accepts an interpreter or file path from the client. A positive launch response
is process registration, not server health. The existing session guard and
instance routing are retained. The remaining three primary owners have isolated
adapter contracts but not this audited project-launch UI integration.

## Validation and remaining acceptance

Tests build a local fixture application and a wheel using the patched real
PAH_Shared package contents; provision real isolated host and app interpreters;
verify matching source and installed evidence; launch a real fixture process
using the production verifier and inspect the exact job reader. Negative checks
cover missing reports, owner source drift, same-version shared asset drift,
installed-record drift and lack of public capability. Browser/API integration
requires local Flask for full HTTP acceptance. Neither owner scientific workloads
nor complete live package installations, hardware checks, Windows or Python
3.10 acceptance are claimed. Trusted local sources, receipts and environments
must remain stable during verification and launch; this is not an OS sandbox or
a cryptographic attestation. Source fingerprints and installed hashing can be
expensive, especially for Torch. No cached authorization is used.

Roadmap delta: deliver 04D-02 implementation; retain live isolated owner
acceptance, isolated-only catalog enablement, artifact-bearing launches, other
owner project-context contracts and legacy direct-import migrations as open
integration/acceptance work. Proceed to REL-LC-05A repository state inspection.
