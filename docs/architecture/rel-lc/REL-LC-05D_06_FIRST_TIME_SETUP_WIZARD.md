# REL-LC-05D-06 — First-time setup wizard and profile integration

## Scope

PAH-only incremental patch following 05D-05. Preserve standalone repositories, the canonical source resolver, acquisition configuration, reviewed acquisition and installation services, existing workspace startup and direct deep links. No source clone or installer is initiated by visiting the wizard. No scientific or owner changes.

## Contracts

- `/setup`: workspace-independent local setup page linked from Welcome and Environment / Applications. No forced redirect, no active workspace changes.
- `GET /api/setup/status`: `pah-setup-wizard@1`; saved selection, declaration-driven profile/app choices, source observations, required Shared readiness, host package metadata/registration observations, existing installation job and restart gate. Current step is derived from observations; no persisted completion marker. The running host is not a full runtime audit.
- `POST /api/setup/selection`: exact `{profile, components}`; validate through the canonical installation profile planner, restrict custom picks to declared managed applications, save atomically under `.pah/setup_selection.json` (`pah-setup-selection@1`). Invalid saved selection is reported, not silently overwritten. Explicit save can repair malformed regular files. No credentials, remote addresses, permission flags or review tokens in selection data.
- Existing acquisition review/execute endpoints are reused for Git, local ZIP and registration. Existing valid sources are not cloned again; remote configuration remains separate. UI requires a review for each source action and an independent network decision. Offline server restrictions still apply.
- Existing installation review/start endpoints accept a new `{profile, components, mode}` shape in addition to the existing `{key, mode}` shape. The canonical planner expands the selected dependency closure, and the existing worker executes one setup invocation plus dependency consistency checks. A profile job uses `profile:<id>` as its job key. All source and environment checks, stale review protection and existing installation locks remain in force. No separate package installer.
- Reload/reopen after acquisition shows updated source status. Reopening during a managed installation displays/polls the existing job rather than resubmitting it. After restart, package metadata and registrations are reobserved. Returning to Welcome does not enable applications or imply scientific acceptance.

## Validation and limitations

Local tests use real Git acquisition, source registration, profile review and controlled installation-worker state. Native Chromium uses an intercepted fetch fixture backed by the actual local source and profile services, with simulated installation state and no external contacts. HTTP test requires Flask. Actual scientific package installation, external Git auth, live runtime launch and clean-machine acceptance remain open. The wizard requires the diagnostic or ordinary host to have installed successfully. No automatic discovery of external package addresses, browser file upload, one-click unattended acquisition, OS-level installer sandbox, rollback or persistent in-progress worker recovery across a terminated host. Existing installed components are preserved at the source/selection level; explicitly requested profile reconciliation may reinstall existing selected packages and alter shared dependencies. Partial package installs require inspection and a fresh review. Prior successful source acquisition need not repeat. The selection file is not a reproducibility lock manifest.

## Roadmap delta

05D-01 through 05D-06 implementation delivered. 05D-07: consolidate application lifecycle controls and status presentation, remove redundant entry points where appropriate, preserve diagnostic and workspace contexts. 05D-08: fresh and existing installation acceptance. REL-LC-06A remains deferred until the corrective sprint gate. Canonical Universal Roadmap and ledgers are not changed by this patch.
