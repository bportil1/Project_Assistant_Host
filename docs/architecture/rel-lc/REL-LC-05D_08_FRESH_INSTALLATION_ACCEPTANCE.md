# REL-LC-05D-08 — Fresh-installation acceptance gate

## Scope and evidence boundaries

05D implementation (01–07) supplies the canonical catalog, source configuration,
reviewed acquisition, selected host-environment installation, Shared bootstrap,
resumable wizard and Application Manager. This milestone adds a read-only live
checkpoint runner and a regression joining the real local Git acquisition path
to controlled installation failure/retry and subsequent metadata observation.
The runner is not an installer, remote downloader, project creator, or launch
script. It uses the existing loopback-only, no-proxy, no-redirect HTTP transport.
It emits check names and pass/fail outcomes rather than paths, source URLs,
logs, credentials, or instance details. It never reports release acceptance.

The integrated regression uses temporary synthetic owner repositories, actual
local Git clones and mocked package/Doctor boundaries. A new job manager models
restart in the retry fixture; it is not evidence of an actual host restart.
Existing Chromium tests exercise the UI via controlled HTTP fixtures. The
runner's transport tests use a real loopback HTTP server with fixture responses.
Neither this evidence nor validated source metadata proves that Flask, ML_Lab,
its scientific dependencies, or actual application runtime are installed.

## Laptop acceptance protocol

1. Preserve the existing laptop checkout, `.venv`, workspace state and projects.
   Start with a separate test parent containing only a fresh PAH Core checkout
   **including the entire patch chain through 05D-08**. Do not copy `.pah`,
   `.venv`, or embedded module directories from another installation. Use the
   operator's actual authorized Core remote or a local committed checkout.
2. Run `./scripts/setup.sh`. At the required Shared prompt choose Git clone,
   provide the real PAH_Shared remote and branch (if needed), review the
   destination and authorize the exact acquisition. Alternatively use the local
   ZIP or existing-source option for an offline test. No inferred remote is
   supplied. Check setup exit status; a nonzero result may leave a diagnostic
   Core host but is not successful infrastructure setup. Ordinary setup's pip
   policy is unchanged; offline mode requires prepared local dependencies.
3. Start `.venv/bin/python run.py --host 127.0.0.1 --port 8765 --state-dir "$PWD/.pah/acceptance-state" --no-browser`.
   Use the actual printed port, which may differ if the requested port is busy.
   From a second terminal in the same checkout run the `initial` checkpoint.
   It expects all six managed application packages absent, ML_Lab source
   missing, and required Shared status explicit (Shared may already be ready).
   Check `./scripts/doctor.sh` separately. Open the printed URL in a browser.
4. On Welcome choose **First-time setup / manage installation**. Save Custom
   applications with only ML_Lab selected. If Shared is missing, acquire it
   using the wizard. Use **Manage source for ML Lab**, select Git, supply its
   real remote/branch, review and authorize if needed, and acquire. No manual
   application cloning. Reopen the wizard to verify saved selection and source
   reuse. Run the `acquired` checkpoint before starting package installation.
5. Choose dependency mode deliberately: offline if all dependencies/build tools
   are available locally; otherwise approved online dependency download. Review
   Shared/Core/ML_Lab scope and the host interpreter. Apply the reviewed
   installation. Observe progress and terminal result. Do not continue if
   failed; inspect `.pah/installation-jobs/<job-id>/installation.log` and repair
   the indicated blocker. Restart PAH after any package-changing attempt.
   A failed install may leave partial package changes; rollback is deferred.
6. After successful installation and full host restart with the same isolated
   state directory, reopen the wizard. Run the `installed` checkpoint and
   `.venv/bin/python -m pip check` and `./scripts/doctor.sh`. Verify `ml-lab`
   and `pah-shared` metadata and the public shared graph assets. Missing
   optional browser/system assets must be recorded, not treated as proof of
   ML_Lab success or automatically downloaded.
7. Create a disposable workspace and project with copied/synthetic data, enable
   ML_Lab, and launch it from that project's workspace overview. Run the
   `launched` checkpoint with the exact workspace and project IDs (obtain them
   from the workspace UI or the local `/api/research-workspaces` response).
   Open the application, exercise Tabular Data and XML Data ingestion, feature
   profiling and Structural Uncertainty, graph rendering, export/reload and
   job/session closure where relevant. Record actual errors/results separately.
   A project-bound, managed running registration is not a scientific result.
8. For existing-installation regression, use a separate disposable copy or
   backed-up test environment, with no active application processes. Revisit
   the wizard and reconcile the selected profile; verify no duplicate source
   clone, unchanged existing repository revisions and local edits, unchanged
   workspace selections, project data and artifacts. Exercise a controlled
   recoverable failure only in the disposable installation. Inspect diagnostics,
   restart, retry after correcting the blocker, and recheck. Do not deliberately
   break a working scientific installation or expose real credentials.

## Local checkpoint commands

Use the actual printed PAH origin (example 8765). Commands only inspect the
running host and print JSON; redirect to a local report if desired. An exit code
of zero denotes that checkpoint only. `release_accepted` is always false.

```bash
python scripts/rel_lc05d_acceptance.py --base-url http://127.0.0.1:8765 --phase initial
python scripts/rel_lc05d_acceptance.py --base-url http://127.0.0.1:8765 --phase acquired
python scripts/rel_lc05d_acceptance.py --base-url http://127.0.0.1:8765 --phase installed
python scripts/rel_lc05d_acceptance.py --base-url http://127.0.0.1:8765 --phase launched --workspace WORKSPACE_ID --project PROJECT_ID
```

Use the checkpoints at their respective stages, not all at once. A later
checkpoint is not evidence that earlier UI operations occurred. A missing,
malformed, stale or inconsistent observation fails the relevant check. No
requests are made to application or Git remote URLs. The scope is the normal
legacy host environment installation and project-bound launch, not independent
staged environment acceptance.

## Gate disposition

The acceptance tooling and regression are deliverable independently of the
operator's live evidence. Actual laptop installation, restart, scientific
execution, failure recovery and preservation must be confirmed before marking
05D operationally accepted. REL-LC-06A remains the next planned implementation
milestone after this gate; do not conflate this test patch with completed live
acceptance or alter the separate Universal Roadmap or ledgers.
