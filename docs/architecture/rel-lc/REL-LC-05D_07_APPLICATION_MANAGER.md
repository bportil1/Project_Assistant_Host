# REL-LC-05D-07 — Application Manager consolidation

Baseline: REL-LC-05D-06. Host-only changes. No source acquisition, package installation or workspace mutation occurs on catalog refresh.

- Existing canonical application catalog includes a read-only required Shared source observation. HTTP projection includes current installation job and restart state. With no active workspace, the default module list is not reported as an enabled workspace selection.
- Application Manager provides contextual source, installation, Git updater and workspace actions. Unresolved contracts remain informational. The required Shared readiness panel and existing setup wizard remain separate owners; no duplicate storage or installer. An installed wheel without source can still be observed and selected in a workspace. Source availability is not installed Shared readiness.
- Git update shortcut loads fresh local status and preselects only the chosen repository. Existing review, permission and exact-commit safeguards are unchanged. No network request or Git mutation on selection.
- Installation diagnostics exposes the latest host-session job and existing local log path. Source and install panels share a mutually exclusive review surface; changing actions invalidates the other review. Restart is enforced by the installation worker as well as the UI. Managed source/update/test requests are refused while this host is installing.
- Workspace selection calls the existing workspace mutation operation for registered owners with valid metadata. Disable asks for confirmation. Installation never enables a workspace automatically. No new launch contract or runtime verification is asserted.

Limitations: single-host process coordination is not a cross-session transaction or OS lock across all tools. Other PAH sessions and external installers must be stopped. Current job diagnostics are not durable history browsing; existing logs remain local. Staged environments are not checked by this manager. Actual package installation, external Git authentication, live HTTP and scientific workflows require acceptance evidence. No repository URLs are inferred. No new scientific owner code.

Roadmap delta: 05D-07 implementation; next 05D-08 fresh-installation and existing-installation acceptance. 06A remains gated by corrective sprint acceptance. Canonical Universal Roadmap and ledgers are not overwritten.
