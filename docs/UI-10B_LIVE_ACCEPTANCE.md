# UI-10B — Live PAH Integration Acceptance Gate

**Source baseline:** `Project_Assistant_Host-main(8).zip` plus UI-05, UI-06, UI-07, UI-08A, UI-08B, UI-09A, UI-09B, UI-09C and UI-10A, in that order.

**Scope:** Local live-host acceptance script and offline contract tests. No production PAH behavior, scientific-module implementation, or PAH_Shared files changed. The acceptance script must run on the machine hosting the **actual running** PAH instance; its automated tests can run independently without Flask.

## What the runner checks

1. Running host `/` responds with the welcome chooser, and `/launcher` and `/host` still serve their dedicated interfaces. The host page includes the Environment dialog, a Tools-menu Job Monitor and a read-only active-workspace label.
2. `/api/workspace`, `/api/research-workspaces`, and `/api/launcher` respond with valid payloads; the launcher workspace identities match the catalog.
3. Existing workspace pages and their detail/activity/publication/session APIs return matching workspace identity and host identity. Activity must be explicitly instance-addressed, and `unknown` jobs must **not** be in the `reported_active` group.
4. If two workspaces exist, their instance identity sets do not overlap and their reported host identities agree. This does **not** prove that results directories are separate or project-to-instance mapping is finished.
5. The active host workspace/root remains unchanged after reading the pages and APIs.
6. Optional `--include-jobs`: host-wide `/api/jobs` integrity, including number of `unknown` states. This is **not** a session-scoped job registry or proof of liveness.
7. Optional `--browser`: Chromium navigates the real live welcome, launcher and host pages using the **local** running PAH server. Requests are confined to same-origin GETs; POST and external requests are blocked. It opens the welcome dialog, Tools → Environment and Tools → Job Monitor and checks the relocated controls, but does not start modules, open interactive workspace pages, or run scientific jobs.
8. Optional `--exercise-session`: intentionally creates **one** interactive test session, explicitly closes it using `keep_background`, checks persistence in session history and leaves the durable receipt for audit. Does not request cancellation or detach/restore jobs. If archival fails, the receipt may remain *open* and must be reviewed rather than silently edited.

All operations use HTTP **loopback** (`localhost`, `127.0.0.1` or `[::1]`) with an **explicit port**. HTTPS, remote hosts, alternative local-address notations, redirects, proxies and external resources are not allowed. No external dependency downloads occur. The `--browser` option requires an already-installed Chromium/Playwright. The runner's default requests are all GET; selected PAH GET handlers may maintain their own internal observations, but the tool does not explicitly request mutations.

## How to use

From the standalone `Project_Assistant_Host` checkout with UI-10B applied:

```bash
python3 -m pytest -ra tests/test_ui10b_live_acceptance.py

# PAH must already be running locally; substitute its actual listening port.
python3 scripts/ui10_live_acceptance.py --base-url http://127.0.0.1:58477

# Inspect host-wide Job Monitor and the actual browser, both optional.
python3 scripts/ui10_live_acceptance.py --base-url http://127.0.0.1:58477 --include-jobs --browser

# Deliberately leave ONE new closed-session receipt, and save a local, private report.
python3 scripts/ui10_live_acceptance.py --base-url http://127.0.0.1:58477 --workspace-id YOUR_WORKSPACE_ID --exercise-session --report ~/PAH-UI10B-acceptance.json
```

If `--workspace-id` is omitted, the script chooses the first cataloged workspace for scoped GET checks; if a second exists it checks its scope as well. No workspace is automatically selected, activated or created. An empty workspace catalog means the host-level checks run without creating a workspace. The report is created with mode `0600` and never overwrites an existing file. Reports contain check names, brief counts and failures, not copies of full API payloads or source files. The command exits `0` on all-pass, `1` on reported failed checks, `2` on invocation or report I/O errors.

## Local validation completed during patch preparation

- Reconstructed source chain through UI-10A.
- Offline pytest runner tests, including loopback HTTP fixture: passed.
- UI-10A and earlier focused regressions: passed except for environment-dependent Flask tests skipped in this container.
- Python compilation and strict `git apply --check`: verified against the reconstructed chain.

**Live PAH acceptance has NOT been completed in this environment:** no access to the user's running host, installed module processes, real workspace state, or actual science workflows. This is an executable diagnostic and repeatable acceptance gate, not a fabricated live certification.

## Still pending for full P0 acceptance

- Run this gate against the user-operated PAH host and inspect any failing checks.
- Perform manual application-instance tests in pyPIQUE, HSQA_DBN, Code Analyzer and ML_Lab, and actual PAH_Shared asset checks; inspect editor, terminal, Git and detachable panels.
- Decide **project-to-instance and results-root ownership** before changing launch semantics; validate same-directory concurrent processes.
- Decide session/job ownership and cancel/reattach/recovery after crash; current closure only records the interactive view and preserves running jobs.
- Browser close and host shutdown are not equivalent to deliberate Close Session; tab-close events cannot guarantee archival.
- Finish integrated UI-11–17 acceptance criteria and P1 installation/packaging work. Avoid declaring the entire UI sprint complete solely because the gate passes.

**Roadmap:** UI-01–09C delivered; UI-10A automated mocked-browser acceptance delivered; **UI-10B local live acceptance runner delivered, user-host execution pending**; remaining integrated UI conditions and design checkpoints pending. Then P1 permanent source/install/packaging.

**Rule:** minimality without losing capability exposure. Work on standalone repositories only; no public services or external sharing.
