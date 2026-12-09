# REL-LC-03B — Installer and setup migration

Delivered implementation; not live installation acceptance. Baseline: supplied
Project_Assistant_Host archive and sequential PAH patches through REL-LC-03A.
Only host source changes are required. Standalone repositories remain owners.

## Selection and execution

- `scripts/setup.sh --profile core` explicitly selects Core and PAH_Shared.
- `scripts/setup.sh --profile software_quality_lab` selects those two plus
  pyPIQUE and HSQA_DBN; `--profile code_data_lab` selects Code Analyzer and
  ML_Lab instead. `--profile custom --component ml_lab` selects ML_Lab.
- The default without a profile retains the available-source legacy mode.
  Missing implicit optional application directories are skipped. Invalid
  identities, prohibited paths, missing explicit overrides and unverified
  editable candidates are not silently skipped. A missing implicit shared
  source allows diagnostic Core installation, but returns incomplete and
  does not proceed with scientific application installation.
- Explicit profiles block on unresolved owner contracts (including Full and
  Research Workbench today). Legacy mode retains installation of statically
  validated available owner sources with a warning about unverified contracts.
- Explicit profiles require all selected sources before creating a venv. The
  optional clone phase is restricted to selected non-host components and
  revalidates sources after acquisition. Legacy bulk clone preview remains
  read-only. Acquisition is not an installer success condition by itself.
- Preflight records canonical source observations. Execution rechecks the
  selected path and identity, including immediately before each editable
  install. This is not a filesystem lock, provenance certification or safe
  execution of untrusted owner code.
- Shared constraints are read from selected validated source paths, with the
  manifest host constraint included. The shared bootstrap uses the validated
  shared source rather than independently searching. Its constraint parser is
  still the legacy conservative text-based scanner; extras and full package
  solving remain REL-LC-04 work.
- Actual pip calls run in dependency-first order with the legacy host venv.
  Explicit profile failures stop execution. Legacy optional install failures
  remain visible and produce a nonzero setup result. No profile selection is
  persisted or applied to a research workspace. Unselected installed packages
  are not removed; running apps are not stopped or launched.
- Setup-scoped readiness checks only selected valid source components and
  relevant browser assets; required Shared readiness and failed app checks
  prevent setup success. Unscoped doctor and independent asset/test/runtime
  consumers retain their legacy paths pending 03C/04D. Source/package byte
  parity and actual isolated interpreter readiness remain outstanding.
- The setup CLI previously forwarded default false `skip` flags regardless of
  `--with-assets` and `--with-system-tools`. Optional provisioning now requires
  opt-in; in setup it is rejected if `PAH_LOCAL_ONLY=1` or `PIP_NO_INDEX=1`.
  The update path re-entering setup also inherits its opt-in defaults. No
  standalone asset or system-tool provisioning changes are made. Full offline
  dependency enforcement (including direct references and build backends) is
  not implemented here; pip still observes caller configuration. System tools
  remain host-wide if explicitly requested.

## Verification

Tests use locally created Git fixtures and controlled pip/venv/runtime probes;
no package index, remote repository or scientific app was used. Existing tests
with placeholder package identities were corrected to reflect canonical
identities, while retaining their original installation and protection checks.
The three obsolete updater expectations for detached HEAD, fixed branches and
canonical remote URLs reproduce on the unmodified 03A baseline; defer their
reconciliation to REL-LC-05/07. Python 3.13 validation; Python 3.10 still needs
local TOML parsing support as recorded in 02A. Actual installs, existing venv
rollback, per-app environments, complete offline dependency verification, and
live acceptance are pending. A failed pip transaction may leave partially
installed packages; no source rollback or destructive reset is attempted.

Roadmap delta: REL-LC-03B delivered (8/24 planned P1 patches). Next 03C — runtime
adapters, independent asset provisioning, doctor and compatibility test
migration. Canonical universal ledgers remain unchanged. HSQA_DBN redesign
and LT-01 remain separate/deferred.
