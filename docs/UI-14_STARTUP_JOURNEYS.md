# UI-14 — Distinct startup journeys

## Scope and decisions

Follow UI-13 rather than introduce an additional shell or a second workspace catalog. The approved three Welcome choices remain verbatim. The normal launch and explicit deep-link semantics remain unchanged. PAH is an optional orchestrator of standalone applications. PAH_Shared is required infrastructure, not an application. No HSQA_DBN interface work is included.

### Create New Workspace

The existing blank workflow retains `POST /api/research-workspaces` with `activate:false` and an empty application profile. The optional **Choose projects and applications** control reads `GET /api/research-workspaces/initialization`. It lists only available registered roots and installed application manifests (excluding shared infrastructure), with nothing selected automatically. Register new local roots using the existing Environment tools, then return to Welcome; this flow does not introduce another root-registration mechanism. Empty workspaces remain valid.

Configured creation uses the existing `POST /api/research-workspaces/initialize` with `{name, activate:false, enabled_modules, resources:{}, projects:[{name,root_id,relative_path}]}`. The existing host initialization callers and optional legacy resource mappings remain supported. The core `WorkspaceManager.create_workspace` validates every supplied project before a single catalog write: valid name/id, existing registered root, relative subpath, resolved containment, directory availability and distinct normalized project IDs and resolved paths. It neither copies source data nor initializes Git. All projects remain first-class; no implicit repository/primary role is assigned. Availability is a snapshot, not a filesystem lease. Existing portable workspaces and post-creation project association behavior are unchanged.

Initialization metadata fetches are generation-guarded, and creation keeps the UI-13 single-submit/ambiguous-response recovery. No server-side request idempotency is added.

### Load Existing Workspace

The catalog is read-only; links open explicit workspace routes. The list summarizes unavailable and unknown project/resource bindings and saved application selection counts. Saved selections are not proof of installation or process health. No global activation, automatic process restoration, or automatic repair occurs. Inspect live instances on the scoped workspace page; stopped instances require explicit launch through existing controls. Detailed resource diagnostics and any restoration of saved display preferences remain separate acceptance/future work.

### Create PAH Handoff Package

Administrative planning is entirely browser-local. The two lab profiles each have exactly four component inputs:

- Software Quality Lab: Project_Assistant_Host, PAH_Shared, pyPIQUE, HSQA_DBN.
- Code & Data Lab: Project_Assistant_Host, PAH_Shared, Code_Repository_Cataloguer, ML_Lab.

A copyable `pah-handoff-plan@1` JSON preview records profile, destination, and per-component source_path, requested_revision and attribution. `verification` and `assembly` are explicitly `not_performed`. Input edits invalidate the preview; switching profiles clears component inputs. No network calls, filesystem inspection, Git invocation, workspace mutation, or package creation. The plan is not a revision lock or validated builder input; P2 must independently validate the source paths, resolve immutable revisions, verify provenance/licenses, reject unsafe destinations, provide a dry-run, and only then assemble on explicit request. Plans are not persisted automatically. This is not a real dry-run.

## Acceptance

- Atomic multi-project creation; invalid/duplicate/escaping roots leave the catalog unchanged and do not activate a workspace.
- Configured startup only sends explicit module and project choices; blank startup remains backward compatible.
- Read-only load readiness, stale response isolation, and no automatic restoration.
- Both handoff profiles have four components and an unverified, non-mutating preview.
- Native browser fixture tests use shipped HTML/JS and mocked HTTP responses, not live module processes.
- Actual HTTP and live workspace acceptance are still required on a configured PAH installation.

## Roadmap / ledger delta

UI-14: implementation delivered for startup configuration, read-only load summary and administrative planning; live acceptance pending. P2 verification and assembly remain pending. UI-15 (contextual collapsible launcher) follows. UI-16–17, P1 and P2 remain pending. UI-12 live acceptance and remaining consumer visual parity remain open. HSQA_DBN interface redesign is deferred to its dedicated conversation. LT-01 full ecosystem module/submodule synchronization remains a deferred long-term TODO. No canonical Universal Roadmap or ledger is overwritten by this patch.
