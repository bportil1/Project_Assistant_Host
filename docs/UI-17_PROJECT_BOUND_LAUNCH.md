# UI-17 — project-bound launch and scope acceptance (part 1)

## Scope and owner decisions

The UI-15 workspace Home can now launch a fresh independent instance for an explicitly selected first-class project. The host validates the workspace, current module enablement, installed manifest, independent launch recipe, and available registered project binding. The identity-only POST route accepts no browser-supplied argv, env, ports, source paths, or artifact inputs. It reloads the catalog before reading the named workspace and does not activate that workspace. The route uses the existing RuntimeRegistry and ModuleProcessLauncher, rather than creating a second process manager.

`workspace_project_id` is a new optional association field on ModuleContext and process metadata. `host_project_id` retains the established canonical path meaning for existing artifact contracts. Both identities are exposed in the exact instance route and workspace activity; old records are not inferred to have a first-class association. The association records initial launch context, not proof that a module's own UI can never switch local targets. Jobs are not automatically attributed to the current interactive session.

The audited source adapters are ML_Lab (`pah_integration.py`, `_roots`, `process_launch_spec`), pyPIQUE (`integrations/pah.py`, `resolve_analysis_target`, `process_launch_spec`) and Code Analyzer (`integrations/pah.py`, `_selected_repository`, `process_launch_spec`). The audit uses supplied local snapshots reconstructed through UI-12. These three module IDs are an intentionally bounded host policy until a versioned adapter capability contract exists. Other modules use existing routes; HSQA_DBN remains deferred. Installed adapter versions and live readiness still require local acceptance.

For explicit project launches, set project/working root and repository resource to the selected project. Do not inherit workspace-wide output, repository or artifact bindings, because those may refer to a different project. Module defaults own result locations. This is an initial launch binding, not filesystem sandboxing: two instances of the same writable project can share its files. No files are copied, Git is not invoked, and no dependency installation occurs.

The Home requires an explicit selection, prevents simultaneous submissions from one card, validates the returned instance scope, and offers the existing scope-checked open route. It reports registration, not HTTP readiness. An ambiguous response requires checking registered activity before retrying. Cross-tab server idempotency and session ownership remain open.

## Regression reconciliation

PAH06 and PAH082 host tests now assert the existing UCA mode rather than obsolete workspace-mode names. PAH071 and PAH084 inspect sibling standalone repositories when present; missing sources are explicit skips, not successes. `PAH_TEST_CLUSTER` can designate the parent directory. Do not restore embedded module sources to satisfy tests. The source layout of the absent repositories still needs verification; the sibling test paths are expected paths, not certified installed layouts.

## Acceptance

Run `python -m pytest -o addopts='' -q tests/test_ui17_project_launch.py tests/test_ui15_workspace_home.py tests/test_ui14_startup_journeys.py tests/test_runtime_registry.py tests/test_mi03_module_process_launcher.py tests/test_frontend_contract.py tests/test_ui07_workspace_instance_activity.py tests/test_ui16_environment_panels.py` and `node --check pah/web/static/pah-workspace-overview.js`.

The new local subprocess regression verifies two independent same-module instances bound to two distinct projects, their environment/metadata/contexts, exact activity routing and targeted shutdown. It does not launch scientific software. HTTP tests require Flask; production launch/browser tests are still required. No new arbitrary graph limits or changes to scientific code.

## Roadmap delta

- UI-17A: initial project-bound launch and regression reconciliation delivered; report actual test outcome separately.
- UI-17B: integrated live acceptance, project-bound artifact handoff and remaining session/job ownership checks pending. Existing host-global compatibility routes remain explicitly global. Do not mark all P0 accepted solely from source tests.
- P1 installation and repository lifecycle remains next after the remaining UI-17 work; P2 handoff assembly unchanged.
- HSQA_DBN redesign deferred to its own conversation; LT-01 ecosystem-wide shared-object synchronization remains long-term.
