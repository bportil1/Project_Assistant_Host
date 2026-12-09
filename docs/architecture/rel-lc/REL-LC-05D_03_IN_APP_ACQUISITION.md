# REL-LC-05D-03 — In-app repository acquisition

## Scope and ownership

Tools → Environment → Applications → Manage source opens one acquisition panel
for each resolved managed application. Required infrastructure → Manage
PAH_Shared source opens the same panel for PAH_Shared. Research Search remains
blocked pending its executable manifest integration. PAH Core is not a source
acquisition target. The existing configuration and source acquisition services
remain the owners of remotes, clone/extraction, package identity validation and
source registration. No second source registry or package installer is created.

## User workflow

1. Open Manage source for the component. Review its canonical source candidate
   and effective remote settings. A valid or invalid existing directory defaults
   to the register-existing method; a missing source defaults to Git clone.
2. Choose Git, local ZIP, or existing source. For Git, supply an explicit
   remote or leave it blank to use the configured remote. Optionally save a
   remote and branch/tag preference using Save remote settings. This saves
   configuration only. For ZIP or registration, enter an absolute path on the
   PAH host (not a browser upload). Git/ZIP accept an explicit new destination
   or a canonical default if eligible. Registering an existing directory is
   explicit relocation; it does not move files or reinstall editable packages.
3. Select Review source action. Review the remote/branch or archive fingerprint,
   previous source and proposed destination. No source is acquired on preview.
   The archive name graph is checked at preview; extraction still validates CRC
   and static distribution identity before publication.
4. For a network clone, explicitly authorize that operation. Offline policy is
   displayed as a blocker; the server and underlying clone service enforce it.
5. Apply the reviewed action. Source acquisition/registration is performed, not
   package installation. The host refreshes application, infrastructure and
   source observations. Existing sources and environments are not replaced.

The interface clears reviewed intent and network authorization after input
changes, leaving the panel, and execution. While a request is outstanding it
prevents repeated operations from this panel. Failed or uncertain results advise
inspection before retrying; a source published before a registration failure is
retained. A new review is required before any subsequent execute request.

## API

- `POST /api/components/acquisition-review`: exactly `key`, `method` (`git`,
  `zip`, `locate`), `remote`, `branch`, `destination`, `path`. Unused values
  must be null. Returns `pah-acquisition-review@1`, canonical observations,
  network requirements/blockers, and a deterministic plan token.
- `POST /api/components/acquisition-execute`: exactly `request`, `plan_token`,
  `allow_network` (boolean). Recomputes the reviewed plan under a host-wide
  advisory execution lock and rejects stale observations. For Git the
  acquisition service checks the expected plan again before cloning. Returns
  `pah-acquisition-result@1` with registration destination and observed Git
  commit when applicable. A token is not authentication or a security boundary.
- Existing acquisition configuration, discovery, planning and source APIs
  remain available. Configuration never stores network authorization.

## Validation and limitations

Regression uses local temporary Git repositories and ZIP archives plus a native
Chromium fixture of the shipped Environment markup and handlers. Full HTTP
acceptance is pending in a Flask-enabled environment. Network authentication,
actual laptop setup and Windows publication are not exercised here. The API
executes synchronously; it displays an in-flight status but not byte-level
progress or cancellation. A long-running acquisition may outlive the browser
request. Existing canonical clone restrictions apply (no credential helpers,
no embedded credentials, no remote inference, SSH batch authentication). Local
files and parent directories must be trusted and stable during execution. The
browser execution lock does not serialize external Git clients or every legacy
CLI/source registry writer. A reviewed branch/tag may advance before a clone;
the actual acquired commit is reported, not guaranteed by the plan. The review
is not a signed provenance attestation or an OS sandbox.

## Roadmap delta

- 05D-01 catalog and readiness: delivered.
- 05D-02 acquisition configuration/discovery: delivered.
- 05D-03 in-app acquisition: implementation delivered; live acceptance pending.
- 05D-04 in-app selected installation, progress and diagnostics: next.
- 05D-05 required shared bootstrap, 05D-06 first-time wizard, 05D-07 application
  manager consolidation, 05D-08 fresh/existing installation acceptance: pending.
- REL-LC-06A remains suspended until 05D corrective sprint completion.

No canonical Universal Roadmap or completed/pending ledger is overwritten by
this delta. No individual application or PAH_Shared source changes are needed.
