# UI-15 — Contextual collapsible Workspace Home

## Scope

The existing launcher directory, Welcome, host tools and workspace deep links remain. No new workspace catalog, scientific application runtime, or host-global activation is introduced. The directory and Home share one application catalog projection: installed enabled manifests are shown as application cards, missing enabled selections remain visible warnings, PAH_Shared is infrastructure, and installed but disabled modules are not promoted into Home cards. Manifest presence is the existing installation-catalog signal, not a live readiness guarantee. Missing runtime adapters remain visible warnings. Detailed project-specific module health is still checked in the existing host tools, not by probing another active context. Unavailable project and resource bindings are visible even with disclosure panels closed.

The primary Home content is the application inventory; supporting projects, registered-instance activity, published artifacts, session history and legacy resources use native collapsible sections. Counts summarize registered/published records rather than claiming current process health or handoff compatibility. An empty legacy resource section is omitted. The project, activity, artifact and history disclosures remain available even when empty, because they allow adding a project or discovering future records. Disclosure state is stored only in sessionStorage, keyed by workspace and PAH host identity; storage denial leaves normal native disclosure behavior intact. This is per-tab presentation state, not persistent scientific or workspace configuration.

## Navigation and isolation

- Home reads the requested workspace snapshot, the installed manifest registry, the exact registered child routes and the published artifact inventory. It does not activate that workspace or launch processes.
- Existing instance open actions use `/workspaces/<workspace_id>/instances/<instance_id>/open`. The server resolves the exact registered child again, verifies the workspace and owning PAH host, rejects infrastructure, and allows only a currently registered managed-running loopback HTTP(S) target with the recorded port. It rejects stale, foreign, unmanaged and nonlocal targets rather than falling back to a module type. These checks establish registered routing, not an authentication boundary or HTTP health guarantee. The new window leaves the Home session intact.
- New instance launches still use the existing explicit host tools context. No workspace-scoped new-launch action is fabricated. Old instance controls, shutdown and logs remain available in their existing owner surfaces. No path match is used to infer a first-class project association.
- Project association uses the existing scoped POST and replaces the displayed project list from the confirmed workspace response. It does not reload the document and create another interactive session. Concurrent submit in one form is blocked; this is not server idempotency. The initial catalog readiness summary remains a page-load snapshot.
- Instance activity and artifact refresh validate the workspace and host returned by the server. Published artifact refresh can discover new records without a page reload. No artifact data is copied, and no producer/consumer compatibility is guessed; verified handoff/transfer remains in the existing workflow. Historical and unresolved jobs stay separate from reported active jobs. The explicit session-close workflow is preserved.

## Acceptance

Run `python -m pytest tests/test_ui15_workspace_home.py tests/test_ui10_integrated_acceptance.py tests/test_launcher.py tests/test_ui09_launcher_progressive_disclosure.py tests/test_ui05_workspace_projects.py tests/test_ui06_workspace_published_artifacts.py tests/test_ui07_workspace_instance_activity.py tests/test_ui08b_workspace_sessions.py tests/test_ui11_shared_infrastructure.py`.

New pure contract tests cover installed/enabled inventory, disabled registrations remaining observable, missing selections, infrastructure exclusion, local target validation, and exact host/workspace scope. The new browser fixture renders the shipped Jinja template and runs the production JS against controlled local responses. The HTTP acceptance test requires Flask. Native live host and actual child-window acceptance remain pending. Browser fixtures do not establish live deployment health.

## Roadmap / ledger delta

UI-15 contextual Home and disclosure implementation delivered; live acceptance pending. UI-16 Tools → Environment information architecture and UI-17 scope/ownership acceptance follow. P1 installation/source lifecycle and P2 handoff assembly remain pending. UI-12 live acceptance and remaining consumer parity remain open. HSQA_DBN UI redesign remains deferred to its dedicated conversation. LT-01 full ecosystem module/submodule synchronization remains a deferred long-term TODO. No canonical Universal Roadmap or ledger is overwritten by this patch.
