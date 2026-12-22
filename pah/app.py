from __future__ import annotations

import atexit
from contextlib import nullcontext
import json
import os
import shlex
import sqlite3
from pathlib import Path
from threading import Lock

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, send_file

from .core.environments import EnvironmentError, EnvironmentManager
from .core.filesystem import FileConflictError, FileSystemError, FileSystemService
from .core.git import GitError, LocalGitService
from .core.terminal import TerminalError, TerminalManager
from .core.workspace import WorkspaceError, WorkspaceManager
from .workspace_artifacts import published_artifacts_for_workspace, inspect_project_handoff_scope
from .workspace_activity import instance_activity_for_workspace, session_activity_from_observation
from .workspace_launch import PROJECT_LAUNCH_MODULES, project_launch_context
from .code_analysis_launch import launch_code_analyzer_step, code_analyzer_readiness
from .workspace_home import workspace_home_inventory, scoped_instance, local_instance_url
from .workspace_sessions import SessionLedgerError, WorkspaceSessionLedger
from .component_versions import ComponentVersionError, ComponentVersionManager, repository_request
from .shared_infrastructure import shared_infrastructure_snapshot
from .application_catalog import application_catalog
from .acquisition_settings import acquisition_configuration, configure_remote, discover_at, preview_clone
from .acquisition_actions import review_acquisition, execute_acquisition
from .installation_actions import InstallationJobs, InstallationActionError, review_installation
from .setup_wizard import setup_snapshot, save_selection
from .external_policy import (ExternalPolicyError, ExternalPolicyConflict,
                              configure_policy, policy_snapshot)
from .installation_profiles import ProfileError
from .source_locations import SourceLocationError
from .runtime_activation import verify_for_launch, staged_project_modules
from .full_tools import FullToolManager
from .jobs import JobMonitorAggregator
from pah_jobs.exchange import WorkspaceJobReader
from pah_jobs.observation_history import ObservationHistory
from .job_instrumentation import HostWorkflowMonitor
from .instance_runtime import InstanceRuntime
from .context_scope import WorkspaceContextGuard, StaleWorkspaceContext
from .launcher import LauncherError, LauncherManager
from .contracts import ArtifactRef, ArtifactRequirement, ModuleContext, coerce_artifact_ref
from .labs import (
    ArtifactInventory,
    ArtifactReferenceIndex,
    publish_reference,
    observe_reference_status,
    CodeAnalysisLabController,
    RegistryError,
    default_lab_registry,
)
from .labs.information_network import build_information_network
from .labs.source_evidence import SourceEvidenceError, SourceEvidenceLocator, read_source_evidence
from .contracts.uca_scope import navigation_scope
from .contracts.uca_coordination import AnalysisHandoff, HandoffError, inspect_handoff
from .contracts.uca_source_revision import verified_selection
from .labs.quality_impact import QualityImpactInspector, QualityImpactError, ScenarioError, ForwardEvaluationError, ComparisonError
from .labs.quality_impact_mi import MIContractError
from .labs.runtime_artifact_refresh import reconcile_module_artifacts
from .module_catalog import MODULE_CATEGORIES, WORKSPACE_PRESETS, default_module_registry, is_shared_infrastructure_module
from .runtime import (
    HostSurfaceRuntimeAdapter, RuntimeRegistry, RuntimeRegistryError,
    register_host_surface_fallbacks,
    ModuleInstanceNotFound, ModuleInstanceConflict,
)
from .integrations import (
    AnalysisDiagramBridgeError,
    AnalyzerIntegration,
    AnalyzerIntegrationError,
    ArtifactLinkIndex,
    CodeDocumentBridgeError,
    DocumentIntegration,
    DocumentIntegrationError,
    DiagramDocumentBridgeError,
    DocumentationScaffoldError,
    OverleafImportError,
    OverleafImportService,
    ReferenceDocumentBridgeError,
    ReferenceIntegration,
    ReferenceIntegrationError,
    code_document_snippet,
    diagram_document_snippet,
    entity_dependency_diagram,
    entity_scaffold,
    file_scaffold,
    project_scaffold,
    reference_document_snippet,
    refresh_code_references,
    suggested_diagram_path,
)


def create_app(
    *,
    state_dir: str | Path | None = None,
    instance_id: str | None = None,
    preferred_ports: dict[str, int] | None = None,
    host: str = "127.0.0.1",
    workspace_id: str | None = None,
) -> Flask:
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    workspaces = WorkspaceManager(
        state_dir=state_dir,
        persist_active_workspace=False,
        initial_workspace_id=workspace_id,
    )
    requested_ports = dict(preferred_ports or {})
    for key, env_name in {
        "analysis": "PAH_ANALYSIS_PORT",
        "documents": "PAH_DOCUMENTS_PORT",
        "references": "PAH_REFERENCES_PORT",
        "ml_lab": "PAH_ML_LAB_PORT",
    }.items():
        if key not in requested_ports and os.environ.get(env_name):
            requested_ports[key] = int(os.environ[env_name])
    instance_runtime = InstanceRuntime(
        state_dir=workspaces.state_dir,
        instance_id=instance_id or os.environ.get("PAH_INSTANCE_ID"),
        workspace_id=workspaces.active_workspace_id,
        host=host,
        preferred_ports=requested_ports,
    )
    context_guard = WorkspaceContextGuard(instance_runtime.instance_id)
    app.extensions["pah_context_guard"] = context_guard

    def context_selection():
        # Only the selected workspace profile is part of this instance's
        # context version. Inactive workspace edits do not invalidate it.
        return context_guard.capture(
            workspace_id=workspaces.active_workspace_id,
            project_root=workspaces.root,
            resources=workspaces.effective_resources(),
            enabled_modules=workspaces.enabled_modules(),
        )

    environments = EnvironmentManager(workspaces)
    terminals = TerminalManager()
    overleaf = OverleafImportService()
    analyzer = AnalyzerIntegration()
    documents = DocumentIntegration(state_dir=instance_runtime.runtime_dir / "document-engine")
    references = ReferenceIntegration(state_dir=workspaces.state_dir / "references")
    component_versions = ComponentVersionManager(Path(__file__).resolve().parents[1])
    git_service = LocalGitService(workspaces.root, policy_root=component_versions.root)
    installation_jobs = InstallationJobs()
    full_tools = FullToolManager(
        state_dir=instance_runtime.runtime_dir / "full-tools",
        analyzer_port=instance_runtime.port("analysis"),
        documents_port=instance_runtime.port("documents"),
        references_port=instance_runtime.port("references"),
        policy_root=component_versions.root,
    )
    module_registry = default_module_registry(discover=True, source_root=component_versions.root)
    workspaces.configure_available_modules(item.module_id for item in module_registry.all())
    launcher = LauncherManager(
        state_dir=workspaces.state_dir,
        module_registry=module_registry,
        current_instance_id=instance_runtime.instance_id,
    )
    runtime_registry = RuntimeRegistry(instance_runtime=instance_runtime, installation_verifier=verify_for_launch,
                                       policy_root=component_versions.root)
    runtime_registry.discover_entry_points(source_root=component_versions.root)
    # Keep independently installed module runtimes authoritative. The old
    # in-host iframe surfaces are compatibility fallbacks only, not overrides.
    register_host_surface_fallbacks(runtime_registry, full_tools)
    lab_registry = default_lab_registry()
    lab_artifacts = ArtifactInventory(state_path=instance_runtime.runtime_dir / "artifact-registry.json")
    # P5-05: disposable, host-owned SQLite lookup over JSON artifact descriptors.
    # This is never a producer data store; deleting the SQLite file is safe.
    artifact_references = ArtifactReferenceIndex(instance_runtime.runtime_dir / "artifact-references.sqlite3")
    app.extensions["pah_artifact_reference_index"] = artifact_references
    code_analysis_lab = CodeAnalysisLabController(
        module_registry,
        lab=lab_registry.get("code_analysis_lab"),
        artifacts=lab_artifacts,
        runtimes=runtime_registry,
    )
    # Expose the registries to future host/lab adapters without forcing Flask
    # route code to become the orchestration boundary.
    app.extensions["pah_module_registry"] = module_registry
    app.extensions["pah_runtime_registry"] = runtime_registry
    app.extensions["pah_lab_registry"] = lab_registry
    app.extensions["pah_lab_artifacts"] = lab_artifacts
    app.extensions["pah_code_analysis_lab"] = code_analysis_lab
    quality_impact = QualityImpactInspector()
    app.extensions["pah_quality_impact"] = quality_impact
    app.extensions["pah_component_versions"] = component_versions
    app.extensions["pah_instance_runtime"] = instance_runtime
    workspace_sessions = WorkspaceSessionLedger(workspaces.state_dir, host_instance_id=instance_runtime.instance_id)
    app.extensions["pah_workspace_sessions"] = workspace_sessions
    app.extensions["pah_launcher"] = launcher
    # JM-2: read-only view; module owners attach explicit readers in JM-3.
    job_monitor = JobMonitorAggregator()
    app.extensions["pah_job_monitor"] = job_monitor
    job_observer = HostWorkflowMonitor()
    job_monitor.attach(job_observer.registry.reader())
    app.extensions["pah_job_observer"] = job_observer
    def bind_workspace_services() -> None:
        context_selection()  # invalidate previously issued context tokens
        instance_runtime.set_workspace(workspaces.active_workspace_id)
        enabled_registry = module_registry.subset(workspaces.enabled_modules())
        code_analysis_lab.bind_modules(enabled_registry)
        repository_root = workspaces.root
        document_root = workspaces.resolve_resource("documents") or repository_root

        if repository_root is None:
            analyzer.clear()
        else:
            analyzer.bind(repository_root)
        if document_root is None:
            documents.clear()
        else:
            documents.bind(document_root)

        references.bind_workspace(repository_root)
        full_tools.bind_workspace(repository_root)
        full_tools.bind_document_root(document_root)
        git_service.bind(repository_root)

    bind_workspace_services()
    ref_status = references.status()
    if ref_status.get("configured") and ref_status.get("library_root"):
        full_tools.bind_reference_library(ref_status.get("library_root"))
    # One idempotent shutdown path is shared by atexit and run.py's signal
    # handlers. Python does not run atexit handlers for an unhandled SIGTERM,
    # so launcher/CLI stops must explicitly enter this path before exiting.
    shutdown_lock = Lock()
    shutdown_state = {"done": False}

    def shutdown_instance() -> None:
        with shutdown_lock:
            if shutdown_state["done"]:
                return
            shutdown_state["done"] = True
        # Stop module-owned services before marking the parent instance stopped.
        # Runtime adapters get the first chance to clean up external children;
        # PAH-owned hosted surfaces and terminals are then closed locally.
        try:
            runtime_registry.shutdown_all()
        finally:
            try:
                full_tools.stop_all()
            finally:
                try:
                    terminals.stop_all()
                finally:
                    instance_runtime.stop()

    app.extensions["pah_shutdown"] = shutdown_instance
    atexit.register(shutdown_instance)

    def fs() -> FileSystemService:
        return FileSystemService(workspaces.require_root())

    def orchestration_context() -> ModuleContext:
        selection = context_selection()
        repository_root = workspaces.root
        output_root = workspaces.resolve_resource("outputs")
        results_root = (output_root / "ml_lab_results") if output_root is not None else (
            (Path(repository_root) / "ml_lab_results") if repository_root is not None else None
        )
        return ModuleContext(
            project_root=repository_root,
            working_root=repository_root,
            results_root=results_root,
            workspace_id=workspaces.active_workspace_id,
            workspace_name=workspaces.active_workspace_name,
            host_project_id=selection.host_project_id,
            workspace_project_id=workspaces.selected_workspace_project_id,
            context_token=selection.context_token,
            resources=workspaces.resolved_resources(),
            ports={"ml_lab": instance_runtime.port("ml_lab")},
            runtime={
                "instance_id": instance_runtime.instance_id,
                "runtime_dir": str(instance_runtime.runtime_dir),
                "state_dir": str(workspaces.state_dir),
                "temp_dir": str(instance_runtime.temp_dir),
                "cache_dir": str(instance_runtime.cache_dir),
                "log_file": str(instance_runtime.log_file),
                "pid": instance_runtime.pid,
            },
        )


    def active_module_registry():
        return module_registry.subset(workspaces.enabled_modules())

    from .application_readiness import application_readiness, native_runtime_ids, managed_application_keys

    def application_states(keys=None):
        return application_readiness(
            component_versions.root, managed_application_keys() if keys is None else keys,
            manifest_ids=(m.module_id for m in module_registry.all()),
            native_runtime_ids=native_runtime_ids(runtime_registry),
        )

    def ready_manifests():
        states = application_states()
        return {m.module_id: m for m in module_registry.all()
                if m.module_id not in states or states[m.module_id]["ready"]}

    def require_application_ready(module_id):
        if module_id in managed_application_keys():
            state = application_states([module_id])[module_id]
            if not state["ready"]:
                raise RuntimeRegistryError(f'{state["label"]}: {state["status"]}. {state["detail"]}')

    def require_enabled_module(module_id: str) -> None:
        require_application_ready(module_id)
        manifest = module_registry.get(module_id)
        if manifest is None:
            raise RuntimeRegistryError(f"Module {module_id!r} is not installed with PAH.")
        if not workspaces.is_module_enabled(module_id):
            workspace_name = workspaces.active_workspace_name or "the active workspace"
            raise RuntimeRegistryError(
                f"Module {manifest.display_name!r} is disabled for {workspace_name}. "
                "Enable it in Research Workspace Resources before launching it."
            )

    def module_state_snapshot() -> dict:
        context = orchestration_context()
        enabled_ids = {item for item in workspaces.enabled_modules() if not is_shared_infrastructure_module(item)}
        manifests = {item.module_id: item for item in module_registry.all()}
        all_ids = sorted(set(manifests) | enabled_ids | set(managed_application_keys()))
        modules = []
        lifecycle_states = application_states()
        discovery_errors = list(module_registry.snapshot()["discovery_errors"])
        from .source_locations import KNOWN_KEYS, resolve_source
        from .components import ECOSYSTEM
        for module_id in all_ids:
            manifest = manifests.get(module_id)
            lifecycle = lifecycle_states.get(module_id)
            installed = lifecycle["ready"] if lifecycle else manifest is not None
            runtime = runtime_registry.status(module_id, context.for_module(module_id)).to_dict() if installed else {
                "module_id": module_id,
                "available": False,
                "running": False,
                "launchable": False,
                "message": lifecycle["detail"] if lifecycle else "Enabled in this workspace but not installed on this PAH installation.",
            }
            payload = manifest.to_dict() if manifest is not None else {
                "module_id": module_id,
                "display_name": module_id,
                "version": None,
                "description": "",
                "collections": [],
                "capabilities": [],
                "interfaces": [],
                "metadata": {"category": "data_research_utilities", "category_label": "Data / Research Utilities"},
            }
            managed = None
            if module_id in KNOWN_KEYS:
                source = resolve_source(component_versions.root, module_id)
                owner = ECOSYSTEM.component(module_id)
                errors = [e for e in discovery_errors if e.get("entry_point") in
                          {name for _, name in owner.package.entry_points}]
                managed = {"source_available": source.standalone_eligible,
                           "source_path": source.resolved_path,
                           "discovery_errors": errors,
                           "repairable": owner.role == "application"}
                if not installed:
                    payload["display_name"] = owner.label
            payload.update({
                "lifecycle": lifecycle,
                "registered": lifecycle["registered"] if lifecycle else manifest is not None,
                "managed_installation": managed,
                "installed": installed,
                "enabled": module_id in enabled_ids,
                "running": bool(runtime.get("running", False)),
                "multi_instance_launchable": bool(
                    installed and module_id in enabled_ids and runtime_registry.can_launch_instance(module_id)
                ),
                "runtime": runtime,
            })
            modules.append(payload)
        selection = context_selection()
        return {
            "workspace_id": workspaces.active_workspace_id,
            "context_token": selection.context_token,
            "context_revision": selection.revision,
            "host_project_id": selection.host_project_id,
            "categories": dict(MODULE_CATEGORIES),
            "modules": modules,
            "discovery_errors": list(module_registry.snapshot()["discovery_errors"]),
        }

    def workspace_initialization_snapshot() -> dict:
        """Describe everything needed by the New Research Workspace flow."""
        installed = [item for item in ready_manifests().values()
                     if not is_shared_infrastructure_module(item.module_id)]
        modules = []
        for manifest in installed:
            payload = manifest.to_dict()
            payload["installed"] = True
            modules.append(payload)

        presets = []
        for preset_id, definition in WORKSPACE_PRESETS.items():
            categories = tuple(definition.get("categories") or ())
            selected = [
                manifest.module_id
                for manifest in installed
                if str((manifest.metadata or {}).get("category") or "data_research_utilities") in categories
            ]
            presets.append({
                "id": preset_id,
                "label": definition.get("label") or preset_id,
                "description": definition.get("description") or "",
                "categories": list(categories),
                "enabled_modules": selected,
            })

        catalog = workspaces.catalog_snapshot()
        return {
            "categories": dict(MODULE_CATEGORIES),
            "presets": presets,
            "modules": modules,
            "resource_roles": list(catalog.get("resource_roles") or ()),
            "shared_roots": list(catalog.get("shared_roots") or ()),
        }

    def start_enabled_full_tools() -> None:
        if installation_jobs.busy() or installation_jobs.restart_pending():
            return
        surface_modules = {
            "documents": "tech_documents",
            "references": "reference_manager",
        }
        for surface, module_id in surface_modules.items():
            if workspaces.is_module_enabled(module_id):
                try:
                    info = full_tools.start(surface)
                    # An independent adapter is authoritative. Do not
                    # overwrite its instance registration with compatibility
                    # iframe metadata merely because the iframe is available.
                    if info.get("available") and isinstance(
                        runtime_registry.get(module_id), HostSurfaceRuntimeAdapter
                    ):
                        instance_runtime.register_module_runtime(
                            module_id,
                            metadata={"presentation": "host_surface", "surface": surface, "url": info.get("url")},
                        )
                except Exception:
                    # FullToolManager records startup errors in its own status.
                    pass
            else:
                # Workspace enablement controls new launches, not the lifetime
                # of an already running module from a different workspace.
                # Never kill or deregister a sibling solely on profile change.
                continue

    def open_native_analyzer(root) -> None:
        # Explicit launch only. Never silently redirect a running Analyzer to
        # another repository or stop independently managed instances.
        if root is None or workspaces.root != root:
            raise RuntimeRegistryError("Select the intended repository before opening Code Analyzer")
        if installation_jobs.busy() or installation_jobs.restart_pending():
            raise RuntimeRegistryError("Complete installation and restart PAH before opening Code Analyzer")
        info = full_tools.start("analysis")
        if not info.get("available") or not full_tools.analysis_bound_to(root):
            raise RuntimeRegistryError(info.get("error") or "Hosted Code Analyzer is bound to another repository. Save its work and restart PAH, or open a separate instance.")

    def full_tools_status_with_profile() -> dict:
        status = full_tools.status()
        tools = status.get("tools", {})
        for surface, module_id in {
            "analysis": "code_analyzer",
            "documents": "tech_documents",
            "references": "reference_manager",
        }.items():
            if not workspaces.is_module_enabled(module_id):
                info = tools.setdefault(surface, {})
                info["enabled"] = False
                info["launchable"] = False
                if info.get("available"):
                    # Preserve the URL for an already-running module; hiding
                    # it here makes it appear lost after a workspace switch.
                    info["error"] = None
                else:
                    info.update({
                        "available": False,
                        "url": None,
                        "error": "Disabled for the active research workspace.",
                    })
            else:
                tools.setdefault(surface, {})["enabled"] = True
        research = tools.setdefault("research_search", {})
        research_enabled = (
            workspaces.is_module_enabled("research_search")
            and workspaces.is_module_enabled("reference_manager")
        )
        research["enabled"] = research_enabled
        if not research_enabled:
            research.update({
                "available": False,
                "url": None,
                "error": "Research Search or its Reference Manager owner is disabled for the active workspace.",
            })
        return status

    def overleaf_sync_payload(remote_name: str | None = None) -> dict:
        root = workspaces.require_root()
        git_status = git_service.status()
        project = overleaf.inspect_project(root)
        candidates = overleaf.recognized_remotes(git_status.get("remotes", []))
        selected = overleaf.select_remote(git_status.get("remotes", []), remote_name)
        comparison = git_service.remote_comparison(selected) if selected else None
        events = overleaf.sync_events(root, selected)
        last_fetch = events.get("last_fetch_at")
        last_push = events.get("last_push_at")
        comparison_fresh = bool(last_fetch and (not last_push or str(last_fetch) > str(last_push)))
        ref_status = references.status()
        return {
            "workspace": str(root),
            "project": project,
            "overleaf_remotes": candidates,
            "selected_remote": selected,
            "comparison": comparison,
            "comparison_fresh": comparison_fresh,
            "sync_events": events,
            "references": {
                "available": ref_status.get("available", False),
                "configured": ref_status.get("configured", False),
                "library_root": ref_status.get("library_root"),
            },
            "git": git_status,
        }

    def analyzer_relevant_path(relative: str) -> bool:
        """Return whether a pre-existing path can affect Python analysis."""
        try:
            path = fs().resolve(relative, must_exist=True)
        except Exception:
            return str(relative).lower().endswith(".py")
        if path.is_file():
            return path.suffix.lower() == ".py"
        if path.is_dir():
            return any(item.is_file() and item.suffix.lower() == ".py" for item in path.rglob("*.py"))
        return False

    def require_current_analysis() -> None:
        status = analyzer.status()
        if not status.get("analyzed"):
            raise AnalyzerIntegrationError("Analyze the current project before generating analyzer-backed artifacts.")
        if status.get("stale"):
            raise AnalyzerIntegrationError("Re-analyze the project before generating or refreshing analyzer-backed artifacts.")

    def sync_code_analysis_artifacts() -> None:
        """Reflect host-owned Code Analyzer readiness in the lab inventory.

        Scientific adapters will register their own artifacts later.  PAH owns
        the existing Code Analyzer integration already, so this bridge only
        reflects whether the current repository analysis is usable.
        """
        artifact_id = "code-analyzer-current"
        status = analyzer.status()
        if (
            not workspaces.is_module_enabled("code_analyzer")
            or workspaces.root is None
            or not status.get("analyzed")
            or status.get("stale")
        ):
            lab_artifacts.deactivate_current(artifact_id)
            return
        lab_artifacts.register_current(ArtifactRef(
            artifact_id=artifact_id,
            kind="code_analysis",
            producer_module="code_analyzer",
            location=str(workspaces.root),
            schema_id="pah.code-analysis.current",
            schema_version="1",
            capabilities=("static_analysis",),
            validation_state="valid",
            metadata={
                "workspace": str(workspaces.root),
                "generation": status.get("generation"),
                "summary": status.get("summary"),
                "history_selectable": False,
            },
            provenance={"source": "PAH Code Analyzer integration"},
        ))

    def sync_hosted_code_analyzer(engine, event: str) -> None:
        """Reconcile analysis only when the source host workspace still matches."""
        # A hosted analyzer can remain running while PAH selects another
        # workspace. Its callback must never overwrite or invalidate the
        # current workspace's Code Analyzer state or artifacts.
        if not full_tools.analysis_bound_to(workspaces.root):
            return
        try:
            analyzer.synchronize_from_engine(engine)
        except AnalyzerIntegrationError:
            # A hosted analyzer that was manually switched away from the current
            # PAH workspace must not leave the old workflow artifact looking
            # current. The module callback itself is advisory and will log this
            # exception without breaking its standalone operation.
            analyzer.mark_stale()
            sync_code_analysis_artifacts()
            raise
        sync_code_analysis_artifacts()

    full_tools.set_analysis_change_callback(sync_hosted_code_analyzer)

    def deactivate_runtime_aliases(module_id: str) -> None:
        project_id = str(workspaces.root) if workspaces.root is not None else None
        for artifact in tuple(lab_artifacts.by_producer(module_id)):
            if not artifact.metadata.get("runtime_managed"):
                continue
            if not artifact.metadata.get("registry_alias"):
                continue
            if project_id is not None and artifact.project_id not in {None, project_id}:
                continue
            lab_artifacts.deactivate_current(artifact.artifact_id)

    def sync_runtime_artifacts(
        module_id: str,
        context: ModuleContext | None = None,
        *,
        artifact_kinds: frozenset[str] | None = None,
    ) -> None:
        """Refresh only artifacts owned by this workflow context.

        pyPIQUE appears in both the quality-modeling and MI-informed workflow
        contexts. An MI-only refresh must not withdraw its valid benchmark
        feature_dataset just because that context did not advertise it.
        """
        if not workspaces.is_module_enabled(module_id):
            if artifact_kinds is None:
                deactivate_runtime_aliases(module_id)
            else:
                reconcile_module_artifacts(
                    lab_artifacts, module_id, (),
                    project_id=str(workspaces.root) if workspaces.root is not None else None,
                    artifact_kinds=artifact_kinds,
                )
            return
        resolved_context = context or orchestration_context()
        try:
            discovered = runtime_registry.artifacts(module_id, resolved_context.for_module(module_id))
        except Exception as exc:
            job_observer.discovery_error(module_id, exc)
            raise
        if discovered is not None:
            job_observer._safe(
                job_observer.artifact_refresh, module_id, discovered,
                workspace=str(workspaces.root or ""),
                phase=str(resolved_context.runtime.get("pah_step") or ""),
            )
        if discovered is None:
            return
        reconcile_module_artifacts(
            lab_artifacts, module_id, discovered,
            project_id=str(workspaces.root) if workspaces.root is not None else None,
            artifact_kinds=artifact_kinds,
            provider_present=module_registry.get(module_id) is not None,
        )

    def reconcile_pypique_feature_handoff() -> None:
        """Recover an already-materialized pyPIQUE feature handoff into the host registry.

        Runtime discovery remains authoritative. This fallback only repairs the host-side
        alias when pyPIQUE has already written its neutral PAH handoff but a transient
        runtime/context refresh omitted the alias. The host validates only the neutral
        artifact contract; it does not interpret pyPIQUE scientific internals.
        """
        if workspaces.root is None or not workspaces.is_module_enabled("pypique"):
            return
        requirement = ArtifactRequirement(
            kind="feature_dataset",
            producer_module="pypique",
            schema_id="pah.feature-dataset.matrix",
            schema_version="1",
            capability="benchmark_reference",
        )
        if lab_artifacts.matching(requirement, project_id=str(workspaces.root)):
            return
        handoff = Path(workspaces.root) / "pyPIQUE_results" / "pah_handoff" / "feature_dataset.json"
        if not handoff.is_file():
            return
        errors: list[str] = []
        try:
            payload = json.loads(handoff.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(str(exc))
            payload = {}
        if payload.get("schema") != "pah.feature-dataset.matrix":
            errors.append(f"unexpected feature dataset schema: {payload.get('schema')!r}")
        if int(payload.get("schema_version", 0) or 0) != 1:
            errors.append(f"unsupported feature dataset schema_version: {payload.get('schema_version')!r}")
        feature_ids = payload.get("feature_ids") or []
        sample_ids = payload.get("sample_ids") or []
        values = payload.get("values") or []
        if not isinstance(feature_ids, list) or not feature_ids:
            errors.append("feature dataset requires feature_ids")
        if not isinstance(sample_ids, list) or len(sample_ids) < 2:
            errors.append("feature dataset requires at least two sample_ids")
        if not isinstance(values, list) or len(values) != len(sample_ids):
            errors.append("feature dataset values must contain one row per sample")
        elif isinstance(feature_ids, list):
            width = len(feature_ids)
            if any(not isinstance(row, list) or len(row) != width for row in values):
                errors.append("feature dataset row width does not match feature_ids")
        lab_artifacts.register_current(ArtifactRef(
            artifact_id="pypique-feature-dataset-current",
            kind="feature_dataset",
            producer_module="pypique",
            location=str(handoff.resolve()),
            schema_id="pah.feature-dataset.matrix",
            schema_version="1",
            project_id=str(workspaces.root),
            capabilities=("quality_modeling", "representation_learning", "benchmark_reference"),
            validation_state="invalid" if errors else "valid",
            validation_errors=tuple(errors),
            metadata={
                "runtime_managed": True,
                "registry_alias": True,
                "reconciled_existing_handoff": True,
                "history_selectable": True,
            },
            provenance={"source": "pyPIQUE neutral PAH handoff rediscovery"},
        ))

    def sync_code_analysis_lab_artifacts() -> None:
        sync_code_analysis_artifacts()
        try:
            _, pypique_context = code_analysis_lab.execution_context(
                "quality_modeling", orchestration_context()
            )
        except ValueError:
            # pyPIQUE is intentionally independent of the optional Code Analyzer wing.
            # Only deactivate its managed aliases when pyPIQUE itself cannot resolve
            # a usable runtime context for the current workspace.
            deactivate_runtime_aliases("pypique")
        else:
            sync_runtime_artifacts("pypique", pypique_context)
        reconcile_pypique_feature_handoff()

        try:
            _, hsqa_context = code_analysis_lab.execution_context(
                "representation_analysis", orchestration_context()
            )
        except ValueError:
            # A representation bundle is only current while its pyPIQUE feature
            # dataset handoff is current. Remove only runtime-managed HSQA
            # registrations; manually registered artifacts remain untouched.
            deactivate_runtime_aliases("hsqa_dbn")
        else:
            sync_runtime_artifacts("hsqa_dbn", hsqa_context)

        # Translate HSQA's provider-specific post-ML analysis into a neutral signed
        # information network that pyPIQUE can consume without importing HSQA_DBN.
        lab_artifacts.deactivate_current("pah-information-network-current")
        analyses = lab_artifacts.matching(ArtifactRequirement(
            kind="representation_analysis",
            producer_module="hsqa_dbn",
            schema_id="hsqa_dbn.representation_analysis",
            schema_version="1",
            capability="mutual_information_analysis",
        ), project_id=(str(workspaces.root) if workspaces.root is not None else None))
        if analyses and workspaces.root is not None:
            network_path = Path(workspaces.root) / "pyPIQUE_results" / "pah_handoff" / "information_network.json"
            network = build_information_network(analyses[-1], output_path=network_path)
            lab_artifacts.register_current(network)

        try:
            _, feedback_context = code_analysis_lab.execution_context(
                "mi_informed_analysis", orchestration_context()
            )
        except ValueError:
            for artifact_id in (
                "pypique-mi-informed-analysis-current",
                "pypique-mi-informed-model-experiment-current",
                "pypique-mi-informed-quality-model-current",
                "pypique-mi-informed-validation-current",
            ):
                lab_artifacts.deactivate_current(artifact_id)
        else:
            sync_runtime_artifacts(
                "pypique", feedback_context,
                artifact_kinds=frozenset({
                    "mi_informed_analysis",
                    "mi_informed_model_experiment",
                    "mi_informed_quality_model",
                    "mi_informed_validation",
                }),
            )
        # A saved benchmark handoff remains a valid producer reference even if
        # a focused MI refresh did not advertise it. Reconcile it after both
        # pyPIQUE workflow branches have finished refreshing their own outputs.
        reconcile_pypique_feature_handoff()

    def error_response(exc: Exception, status: int = 400):
        return jsonify({"ok": False, "error": str(exc)}), status

    @app.errorhandler(FileConflictError)
    def handle_file_conflict(exc):
        return error_response(exc, 409)

    @app.errorhandler(WorkspaceError)
    @app.errorhandler(FileSystemError)
    @app.errorhandler(EnvironmentError)
    @app.errorhandler(TerminalError)
    @app.errorhandler(GitError)
    @app.errorhandler(OverleafImportError)
    @app.errorhandler(AnalyzerIntegrationError)
    @app.errorhandler(DocumentIntegrationError)
    @app.errorhandler(CodeDocumentBridgeError)
    @app.errorhandler(ReferenceIntegrationError)
    @app.errorhandler(ReferenceDocumentBridgeError)
    @app.errorhandler(AnalysisDiagramBridgeError)
    @app.errorhandler(DocumentationScaffoldError)
    @app.errorhandler(DiagramDocumentBridgeError)
    @app.errorhandler(ComponentVersionError)
    @app.errorhandler(LauncherError)
    def handle_known_error(exc):
        return error_response(exc)

    @app.get("/pah-shared/<asset>")
    def shared_table_asset(asset: str):
        """Serve explicitly approved shared UI assets from the installed package."""
        if asset not in {"table.css", "table_view.mjs", "table_component.mjs", "table_exports.mjs",
                         "interactive_graph_view.mjs", "interactive_graph_view.css",
                         "lab_workflow_rail.mjs", "lab_workflow_rail.css"}:
            abort(404)
        mime = "text/css" if asset.endswith(".css") else "text/javascript"
        try:
            from pah_shared import static_asset
            content = static_asset(asset).read_bytes()
            if not content:
                raise ValueError("Empty shared asset")
            return Response(content, mimetype=mime)
        except (ImportError, OSError, ValueError):
            # Known asset, but the installed package is absent or incomplete.
            # Never fall back to a vendored or arbitrary filesystem copy.
            abort(503, description="Required PAH_Shared asset unavailable; check Tools > Environment.")

    @app.get("/")
    def welcome_home():
        """Always enter PAH through the context chooser, not saved host UI state."""
        return render_template("welcome.html")

    @app.get("/setup")
    def setup_home():
        return render_template("setup.html")

    @app.route("/api/external-policy", methods=["GET", "POST"])
    def host_external_policy():
        # Host installation scope, never a user-selected workspace or path.
        # JSON-only same-origin writes; no cross-origin browser mutation.
        def reply(payload, status=200):
            response = jsonify(payload)
            response.headers["Cache-Control"] = "no-store"
            return response, status

        root = component_versions.root

        def with_runtime_diagnostics(snapshot):
            launcher = runtime_registry.process_launcher
            return {**snapshot, "managed_runtimes": launcher.external_policy_status(snapshot) if launcher else [],
                    "runtime_diagnostics_scope": "this_host_process_only"}

        if request.method in {"GET", "HEAD"}:
            return reply({"ok": True, **with_runtime_diagnostics(policy_snapshot(root))})
        origin = request.headers.get("Origin")
        if ((origin is not None and origin != request.host_url.rstrip("/"))
                or request.headers.get("Sec-Fetch-Site") == "cross-site"):
            return reply({"ok": False, "error": "Cross-origin policy changes are not allowed."}, 403)
        payload = request.get_json(silent=True) if request.is_json else None
        if (not isinstance(payload, dict)
                or set(payload) != {"allow_external", "expected_revision", "acknowledge_risk"}):
            return reply({"ok": False, "error": "Provide a policy choice, expected revision and risk acknowledgement."}, 400)
        try:
            snapshot = configure_policy(root, **payload)
        except ExternalPolicyConflict as exc:
            return reply({"ok": False, "error": str(exc)}, 409)
        except ExternalPolicyError as exc:
            return reply({"ok": False, "error": str(exc)}, 400)
        return reply({"ok": True, **with_runtime_diagnostics(snapshot)})

    @app.get("/api/setup/status")
    def setup_status():
        try:
            return jsonify({"ok": True, **setup_snapshot(
                component_versions.root, registered=(item.module_id for item in module_registry.all()),
                job=installation_jobs.status()["job"], restart_required=installation_jobs.restart_pending())})
        except (ProfileError, SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/setup/selection")
    def setup_selection():
        try:
            if installation_jobs.busy():
                raise ProfileError("An installation is running; wait for its terminal result.")
            return jsonify({"ok": True, "selection": save_selection(component_versions.root, request.get_json(silent=True))})
        except (ProfileError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.get("/host")
    def index():
        """Preserve the full legacy host surface as an explicit, reachable tool."""
        return render_template("index.html")

    @app.get("/launcher")
    def launcher_home():
        return render_template("launcher.html")

    @app.get("/api/launcher")
    def launcher_snapshot():
        return jsonify({"ok": True, **launcher.snapshot()})

    @app.post("/api/launcher/workspaces/<workspace_id>/open")
    def launcher_open_workspace(workspace_id: str):
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **launcher.open_workspace(workspace_id, new_instance=bool(payload.get("new_instance", False))),
        })

    @app.post("/api/launcher/instances/<instance_id>/stop")
    def launcher_stop_instance(instance_id: str):
        return jsonify({"ok": True, **launcher.stop_instance(instance_id)})

    @app.before_request
    def check_orchestration_selection():
        # Do not intentionally start another application or mutate source settings
        # in this host while its Python environment is being reconciled.
        if request.method == "POST":
            endpoint = request.endpoint or ""
            launch = endpoint in {"orchestration_launch_new_instance", "orchestration_module_launch",
                                  "workspace_launch_project_instance", "workspace_open_embedded_analyzer", "launcher_open_workspace", "research_search_launch"} or (
                    request.path.startswith("/api/orchestration/") and request.path.endswith("/launch"))
            source_change = endpoint in {"component_acquisition_execute",
                                         "component_acquisition_configuration_save",
                                         "component_versions_fetch", "component_versions_update", "component_versions_test"}
            if (installation_jobs.busy() and (launch or source_change)) or (launch and installation_jobs.restart_pending()):
                return error_response(RuntimeError("Installation in progress or restart required; wait for completion and restart PAH."), 409)
        # Opt-in optimistic concurrency: updated PAH clients attach the token
        # observed with their module profile. Older clients remain compatible.
        # Instance-ID operations are bound to their original launched child,
        # independent of the active workspace and its selection token.
        if request.path.startswith("/api/orchestration/instances/"):
            return None
        if request.path.startswith("/api/orchestration/") and request.method in {"POST", "PUT", "DELETE"}:
            selected_token = request.headers.get("X-PAH-Context-Token")
            if selected_token is not None:
                context_selection()
                try:
                    context_guard.require_current(selected_token)
                except StaleWorkspaceContext as exc:
                    return error_response(exc, 409)
        return None

    @app.get("/api/orchestration/context")
    def orchestration_context_identity():
        return jsonify({"ok": True, **context_selection().to_dict()})

    @app.get("/api/orchestration/modules")
    def orchestration_modules():
        return jsonify({"ok": True, **module_state_snapshot()})

    @app.get("/api/components/applications")
    def component_application_catalog():
        # This is the management inventory, not the workspace module registry.
        selection = context_selection()
        context = orchestration_context()
        payload = application_catalog(
            component_versions.root, enabled=workspaces.enabled_modules() if workspaces.active_workspace_id else (),
            registered=(item.module_id for item in module_registry.all()),
            runtime_status=lambda key: runtime_registry.status(key, context.for_module(key)).to_dict(),
        )
        return jsonify({"ok": True, "workspace_id": workspaces.active_workspace_id,
                        "host_project_id": selection.host_project_id,
                        "context_token": selection.context_token,
                        "installation_job": installation_jobs.status()["job"],
                        "restart_required": installation_jobs.restart_pending(), **payload})

    @app.get("/api/infrastructure/shared")
    def infrastructure_shared_status():
        """Read-only readiness of mandatory shared infrastructure, not a science module."""
        return jsonify({"ok": True, "shared": shared_infrastructure_snapshot(Path(__file__).resolve().parents[1])})

    @app.get("/api/components/acquisition-configuration")
    def component_acquisition_configuration():
        try:
            return jsonify({"ok": True, **acquisition_configuration(component_versions.root)})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/acquisition-configuration")
    def component_acquisition_configuration_save():
        payload = request.get_json(silent=True)
        if (not isinstance(payload, dict) or set(payload) != {"key", "remote", "branch"}
                or not isinstance(payload["key"], str)
                or any(payload[field] is not None and not isinstance(payload[field], str)
                       for field in ("remote", "branch"))):
            raise ComponentVersionError("Provide key, remote and branch (null to clear/omit).")
        try:
            return jsonify({"ok": True, **configure_remote(component_versions.root, payload["key"], payload["remote"], payload["branch"])})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/acquisition-plan")
    def component_acquisition_plan():
        try:
            return jsonify({"ok": True, **preview_clone(component_versions.root, request.get_json(silent=True))})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/acquisition-review")
    def component_acquisition_review():
        try:
            return jsonify({"ok": True, **review_acquisition(component_versions.root, request.get_json(silent=True))})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/acquisition-execute")
    def component_acquisition_execute():
        try:
            return jsonify({"ok": True, **execute_acquisition(component_versions.root, request.get_json(silent=True))})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/installation-review")
    def component_installation_review():
        try:
            return jsonify({"ok": True, **review_installation(component_versions.root, request.get_json(silent=True))})
        except (InstallationActionError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.post("/api/components/installation-start")
    def component_installation_start():
        try:
            return jsonify({"ok": True, **installation_jobs.start(
                component_versions.root, request.get_json(silent=True),
                active_instances=lambda: bool(runtime_registry.instances()) or any(
                    item.get("available") for key, item in full_tools.status().get("tools", {}).items()
                    if key != "research_search"))}), 202
        except (InstallationActionError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.get("/api/components/installation-status")
    def component_installation_status():
        return jsonify({"ok": True, **installation_jobs.status()})

    @app.post("/api/components/acquisition-discovery")
    def component_acquisition_discovery():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"base"} or not isinstance(payload["base"], str):
            raise ComponentVersionError("Provide one explicit discovery base directory.")
        try:
            return jsonify({"ok": True, **discover_at(component_versions.root, Path(payload["base"]))})
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise ComponentVersionError(str(exc)) from exc

    @app.get("/api/components/source-configuration")
    def component_source_configuration():
        return jsonify({"ok": True, **component_versions.source_configuration()})

    @app.post("/api/components/source-configuration")
    @app.post("/api/components/source")
    def retired_component_source_pointer():
        return jsonify({"ok": False, "error": "Source pointers are retired. Use managed module acquisition and installation."}), 410

    @app.get("/api/components/status")
    def component_versions_status():
        return jsonify({"ok": True, **component_versions.snapshot()})

    @app.post("/api/components/fetch")
    def component_versions_fetch():
        payload = repository_request("fetch", request.get_json(silent=True))
        return jsonify({"ok": True, **component_versions.fetch(payload["keys"], allow_network=payload["allow_network"])})

    @app.post("/api/components/update-plan")
    def component_versions_update_plan():
        payload = repository_request("plan", request.get_json(silent=True))
        return jsonify({"ok": True, **component_versions.plan_update(payload["keys"])})

    @app.post("/api/components/update")
    def component_versions_update():
        payload = repository_request("apply", request.get_json(silent=True))
        return jsonify({"ok": True, **component_versions.update(payload["keys"], plan_tokens=payload["plan_tokens"])})

    @app.post("/api/components/restore-pinned")
    def component_versions_restore_pinned():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **component_versions.restore_pinned(payload.get("keys") or [])})

    @app.post("/api/components/test")
    def component_versions_test():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **component_versions.test(payload.get("keys"))})

    @app.post("/api/components/record")
    def component_versions_record():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **component_versions.record(
                payload.get("keys") or [],
                message=payload.get("message"),
            ),
        })

    @app.get("/api/orchestration/labs")
    def orchestration_labs():
        return jsonify({"ok": True, **lab_registry.snapshot(active_module_registry())})

    @app.get("/api/orchestration/runtimes")
    def orchestration_runtimes():
        return jsonify({"ok": True, **runtime_registry.snapshot(orchestration_context())})

    @app.get("/api/orchestration/instances")
    def orchestration_module_instances():
        # Safe read-only routing directory. Never expose argv or env variables.
        return jsonify({
            "ok": True,
            "instances": [
                runtime_registry.route_instance(identity)
                for identity in runtime_registry.instances()
            ],
        })

    @app.post("/api/orchestration/modules/<module_id>/instances")
    def orchestration_launch_new_instance(module_id: str):
        # Deliberately no command, environment, port, or filesystem arguments
        # from HTTP. Only an installed trusted module adapter can supply them.
        if request.get_json(silent=True) not in (None, {}):
            return jsonify({"ok": False, "error": "Instance launch accepts no client-supplied parameters"}), 400
        try:
            require_enabled_module(module_id)
            record = runtime_registry.launch_instance(
                module_id, context=orchestration_context().for_module(module_id)
            )
        except RuntimeRegistryError as exc:
            return error_response(exc, 503)
        return jsonify({
            "ok": True,
            "instance": runtime_registry.route_instance(record["module_instance_id"]),
        }), 201

    @app.get("/api/orchestration/instances/<module_instance_id>")
    def orchestration_module_instance(module_instance_id: str):
        try:
            route = runtime_registry.route_instance(module_instance_id)
        except ModuleInstanceNotFound as exc:
            return error_response(exc, 404)
        return jsonify({"ok": True, "instance": route})

    @app.get("/api/orchestration/instances/<module_instance_id>/code-analyzer-readiness")
    def orchestration_code_analyzer_readiness(module_instance_id: str):
        try:
            result = code_analyzer_readiness(runtime_registry, module_instance_id)
        except ModuleInstanceNotFound as exc:
            return error_response(exc, 404)
        except (RuntimeRegistryError, ValueError, OSError) as exc:
            return error_response(exc, 409)
        response = jsonify({"ok": True, **result})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/orchestration/instances/<module_instance_id>/shutdown")
    def orchestration_module_instance_shutdown(module_instance_id: str):
        try:
            runtime_registry.stop_process(module_instance_id)
        except ModuleInstanceNotFound as exc:
            return error_response(exc, 404)
        except ModuleInstanceConflict as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "module_instance_id": module_instance_id, "stopped": True})

    @app.get("/api/orchestration/modules/<module_id>/runtime")
    def orchestration_module_runtime(module_id: str):
        status = runtime_registry.status(module_id, orchestration_context().for_module(module_id)).to_dict()
        if module_id in managed_application_keys():
            lifecycle = application_states([module_id])[module_id]
            status["lifecycle"] = lifecycle
            if not lifecycle["ready"]:
                status.update(available=False, launchable=False, message=lifecycle["detail"])
        return jsonify({"ok": True, **status})

    @app.post("/api/orchestration/modules/<module_id>/launch")
    def orchestration_module_launch(module_id: str):
        raw_payload = request.get_json(silent=True)
        if module_id == "code_analyzer":
            payload = {} if raw_payload is None else raw_payload
            if (not isinstance(payload, dict) or set(payload) - {"detached"}
                    or type(payload.get("detached", False)) is not bool):
                return error_response(ValueError("Code Analyzer launch accepts only a detached boolean"), 400)
        else:
            payload = raw_payload or {}
        try:
            with job_observer.trace(f"Launch module {module_id}") as observed:
                require_enabled_module(module_id)
                context = orchestration_context().for_module(module_id)
                if module_id == "code_analyzer":
                    # Reuse the repository-analysis launch contract, including
                    # exact workspace/repository validation and supervised detach.
                    launch = launch_code_analyzer_step(
                        runtime_registry, context,
                        workspaces.workspace_snapshot(context.workspace_id),
                        detached=bool(payload.get("detached", False)),
                    )
                    if launch.presentation == "host_surface":
                        open_native_analyzer(context.resource("repository", context.project_root))
                else:
                    launch = runtime_registry.launch(
                        module_id, context,
                        detached=bool(payload.get("detached", False)),
                    )
                observed.launched(launch)
        except (RuntimeRegistryError, ValueError, OSError) as exc:
            return error_response(exc, 503)
        return jsonify({"ok": True, **launch.to_dict()})

    @app.post("/api/orchestration/modules/<module_id>/shutdown")
    def orchestration_module_shutdown(module_id: str):
        runtime_registry.shutdown(module_id, orchestration_context().for_module(module_id))
        return jsonify({"ok": True, "module_id": module_id})

    @app.get("/api/orchestration/ml-lab")
    def orchestration_ml_lab():
        context = orchestration_context()
        enabled = workspaces.is_module_enabled("ml_lab")
        if enabled:
            sync_runtime_artifacts("ml_lab", context)
        lab = lab_registry.lab_snapshot("ml_lab", active_module_registry())
        runtime = runtime_registry.status("ml_lab", context.for_module("ml_lab")).to_dict()
        if not enabled:
            runtime.update({
                "available": False,
                "launchable": False,
                "message": "ML Lab is disabled for the active research workspace.",
            })
        artifacts = [item.to_dict() for item in lab_artifacts.by_producer("ml_lab")]
        return jsonify({
            "ok": True,
            "workspace": str(workspaces.root) if workspaces.root else None,
            "lab": lab,
            "runtime": runtime,
            "artifacts": artifacts,
        })

    @app.get("/api/orchestration/labs/<lab_id>")
    def orchestration_lab(lab_id: str):
        try:
            return jsonify({"ok": True, **lab_registry.lab_snapshot(lab_id, active_module_registry())})
        except RegistryError as exc:
            return error_response(exc, 404)

    @app.get("/api/orchestration/artifact-references")
    def orchestration_artifact_references():
        # The selected context, never caller-supplied project IDs, scopes reads.
        selection = context_selection()
        try:
            result = artifact_references.query(
                lab_artifacts,
                host_project_id=selection.host_project_id,
                workspace_id=selection.workspace_id,
                producer_module=request.args.get("producer_module"),
                module_instance_id=request.args.get("module_instance_id"),
                kind=request.args.get("kind"),
                schema_id=request.args.get("schema_id"),
                capability=request.args.get("capability"),
                search=request.args.get("search"),
                include_history=request.args.get("include_history", "false").lower() == "true",
                include_aliases=request.args.get("include_aliases", "false").lower() == "true",
                limit=int(request.args.get("limit", "50")),
                offset=int(request.args.get("offset", "0")),
            )
        except ValueError as exc:
            return error_response(exc, 400)
        return jsonify({"ok": True, "context": selection.to_dict(), **result})

    @app.post("/api/orchestration/artifact-references")
    def orchestration_publish_artifact_reference():
        # A new producer must explicitly acknowledge the selected host context;
        # this is stronger than the optional legacy orchestration token header.
        payload = request.get_json(silent=True)
        try:
            if not isinstance(payload, dict):
                raise ValueError("Publication must be a JSON object")
            selection = context_selection()
            descriptor, created = publish_reference(
                lab_artifacts, payload, active_context=selection,
                known_modules={item.module_id for item in module_registry.all()},
                module_instances=instance_runtime.module_instances(),
            )
        except (ValueError, TypeError) as exc:
            # Immutable duplicate IDs and scope errors are conflicts, not
            # opportunities to overwrite previously published references.
            return error_response(exc, 409)
        return jsonify({"ok": True, "artifact": descriptor, "created": created}), (201 if created else 200)

    @app.post("/api/orchestration/artifact-references/<artifact_id>/status")
    def orchestration_artifact_reference_status(artifact_id: str):
        payload = request.get_json(silent=True)
        try:
            if not isinstance(payload, dict):
                raise ValueError("Reference status request must be a JSON object")
            selection = context_selection()
            if payload.get("context_token") != selection.context_token:
                raise ValueError("Workspace context changed; refresh the selection")
            module_id = payload.get("module_id")
            if not isinstance(module_id, str) or module_registry.get(module_id) is None:
                raise ValueError("Unknown artifact producer")
            descriptor = observe_reference_status(
                lab_artifacts, artifact_id, state=payload.get("state"),
                reason=payload.get("reason", ""), active_context=selection,
                module_id=module_id,
                module_instance_id=payload.get("module_instance_id"),
                module_instances=instance_runtime.module_instances(),
            )
        except KeyError as exc:
            return error_response(exc, 404)
        except (TypeError, ValueError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "artifact": descriptor})

    @app.get("/api/orchestration/artifacts")
    def orchestration_artifacts():
        return jsonify({"ok": True, **lab_artifacts.registry_snapshot()})

    @app.get("/api/orchestration/artifacts/<artifact_id>")
    def orchestration_artifact(artifact_id: str):
        artifact = lab_artifacts.get(artifact_id)
        if artifact is None:
            return error_response(KeyError(f"Unknown PAH artifact {artifact_id!r}"), 404)
        return jsonify({
            "ok": True,
            "artifact": artifact.to_dict(),
            "canonical_artifact_id": lab_artifacts.resolve_alias(artifact_id),
            "dependencies": [item.to_dict() for item in lab_artifacts.dependencies(artifact_id)],
            "dependents": [item.to_dict() for item in lab_artifacts.dependents(artifact_id)],
            "ancestors": list(lab_artifacts.ancestor_ids(artifact_id)),
            "siblings": [item.to_dict() for item in lab_artifacts.siblings(artifact_id)],
        })

    @app.post("/api/orchestration/artifacts")
    def orchestration_register_artifact():
        payload = request.get_json(force=True) or {}
        try:
            artifact = coerce_artifact_ref(payload)
        except (TypeError, ValueError) as exc:
            return error_response(exc)
        if module_registry.get(artifact.producer_module) is None:
            return error_response(
                ValueError(f"Artifact producer {artifact.producer_module!r} is not registered with PAH")
            )
        replace = request.args.get("replace", "true").lower() not in {"0", "false", "no"}
        try:
            lab_artifacts.register(artifact, replace=replace)
        except ValueError as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "artifact": artifact.to_dict()}), 201

    @app.delete("/api/orchestration/artifacts/<artifact_id>")
    def orchestration_remove_artifact(artifact_id: str):
        removed = lab_artifacts.remove(artifact_id)
        if removed is None:
            return error_response(KeyError(f"Unknown PAH artifact {artifact_id!r}"), 404)
        return jsonify({"ok": True, "artifact": removed.to_dict()})


    @app.post("/api/orchestration/code-analysis/steps/<step_id>/inputs/<kind>/select")
    def orchestration_code_analysis_select_input(step_id: str, kind: str):
        payload = request.get_json(silent=True) or {}
        sync_code_analysis_lab_artifacts()
        artifact_id = payload.get("artifact_id")
        try:
            selection = code_analysis_lab.select_input(
                step_id,
                kind,
                str(artifact_id) if artifact_id else None,
                context=orchestration_context(),
            )
        except (KeyError, ValueError) as exc:
            return error_response(exc, 409)
        sync_code_analysis_lab_artifacts()
        return jsonify({
            "ok": True,
            "selection": selection,
            **code_analysis_lab.snapshot(context=orchestration_context()),
        })

    @app.post("/api/orchestration/code-analysis/steps/representation_analysis/bundles/select")
    def orchestration_code_analysis_select_representation_bundle():
        payload = request.get_json(silent=True) or {}
        raw_path = str(payload.get("path") or "").strip()
        if not raw_path:
            return error_response(ValueError("RepresentationBundle path is required"))

        sync_code_analysis_lab_artifacts()
        context = orchestration_context()
        snapshot = code_analysis_lab.snapshot(context=context)
        step = next(
            (item for item in snapshot["workflow"]["steps"] if item["step_id"] == "representation_analysis"),
            None,
        )
        runtime = ((step or {}).get("resolution") or {}).get("provider", {}).get("runtime") or {}
        discovery = ((runtime.get("metadata") or {}).get("handoff") or {}).get("artifact_discovery") or {}
        bundles = discovery.get("bundles") or []
        requested = Path(raw_path).expanduser().resolve()
        selected_bundle = None
        for bundle in bundles:
            if not isinstance(bundle, dict) or not bundle.get("path"):
                continue
            try:
                candidate = Path(str(bundle["path"])).expanduser().resolve()
            except OSError:
                continue
            if candidate == requested:
                selected_bundle = bundle
                break
        if selected_bundle is None:
            return error_response(
                ValueError("The requested RepresentationBundle is not in HSQA_DBN's current discovery set"),
                409,
            )

        try:
            selection = code_analysis_lab.select_discovered_representation(
                selected_bundle, context=context
            )
        except (KeyError, ValueError) as exc:
            return error_response(exc, 409)

        # Re-sync with the selected representation in the HSQA context.  If that
        # bundle already has completed analysis, HSQA advertises it immediately
        # and PAH can build the neutral information_network without a rerun.
        sync_code_analysis_lab_artifacts()
        return jsonify({
            "ok": True,
            "selection": selection,
            **code_analysis_lab.snapshot(context=context),
        })

    @app.post("/api/orchestration/code-analysis/steps/<step_id>/launch")
    def orchestration_code_analysis_step_launch(step_id: str):
        raw_payload = request.get_json(silent=True)
        if step_id == "repository_analysis":
            payload = {} if raw_payload is None else raw_payload
            if (not isinstance(payload, dict) or set(payload) - {"detached"}
                    or type(payload.get("detached", False)) is not bool):
                return error_response(ValueError("Repository analysis launch accepts only a detached boolean"), 400)
        else:
            payload = raw_payload or {}
        sync_code_analysis_lab_artifacts()
        try:
            with job_observer.trace(f"Launch analysis step {step_id}") as observed:
                module_id, context = code_analysis_lab.execution_context(step_id, orchestration_context())
                observed.note(f"Resolved provider: {module_id}")
                observed.note(f"Selected inputs: {', '.join(sorted((context.runtime.get('input_artifacts') or {}).keys())) or 'none'}")
                if step_id == "repository_analysis" and module_id == "code_analyzer":
                    require_enabled_module(module_id)
                    launch = launch_code_analyzer_step(
                        runtime_registry, context.for_module(module_id),
                        workspaces.workspace_snapshot(context.workspace_id),
                        detached=bool(payload.get("detached", False)),
                    )
                    if launch.presentation == "host_surface":
                        open_native_analyzer(context.resource("repository", context.project_root))
                else:
                    require_application_ready(module_id)
                    launch = runtime_registry.launch(
                        module_id,
                        context.for_module(module_id),
                        detached=bool(payload.get("detached", False)),
                    )
                observed.launched(launch)
        except (ValueError, RuntimeRegistryError, OSError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "step_id": step_id, **launch.to_dict()})

    def quality_impact_workspace_key() -> str:
        # A live selection belongs to exactly one research workspace; never
        # retain it as the implicit selection for a different workspace.
        return str(workspaces.active_workspace_id or workspaces.root or '__unassigned__')

    @app.get("/api/orchestration/code-analysis/quality-impact")
    def quality_impact_snapshot():
        return jsonify({"ok": True, **quality_impact.snapshot(quality_impact_workspace_key())})

    @app.post("/api/orchestration/code-analysis/quality-impact/select")
    def quality_impact_select():
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            selected = quality_impact.select(
                quality_impact_workspace_key(), payload.get('path'), payload.get('findings_path')
            )
        except (QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, **selected})

    @app.post("/api/orchestration/code-analysis/quality-impact/scenario")
    def quality_impact_scenario():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            result = quality_impact.scenario_action(
                quality_impact_workspace_key(), payload.get('action'),
                node_id=payload.get('node_id'), value=payload.get('value'),
                expected_revision=payload.get('expected_revision'),
            )
        except (ScenarioError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, **result})

    @app.post("/api/orchestration/code-analysis/quality-impact/forward/inputs")
    def quality_impact_forward_inputs():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            result = quality_impact.bind_native_inputs(quality_impact_workspace_key(), payload.get('path'))
        except (ForwardEvaluationError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, **result})

    @app.post("/api/orchestration/code-analysis/quality-impact/forward/clear")
    def quality_impact_forward_clear():
        return jsonify({"ok": True, **quality_impact.clear_native_inputs(quality_impact_workspace_key())})

    @app.post("/api/orchestration/code-analysis/quality-impact/mi/adapter")
    def quality_impact_mi_adapter():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            snapshot = quality_impact.bind_mi_adapter(quality_impact_workspace_key(), payload.get('path'))
        except (MIContractError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, **snapshot})

    @app.post("/api/orchestration/code-analysis/quality-impact/mi/clear")
    def quality_impact_mi_clear():
        return jsonify({"ok": True, **quality_impact.clear_mi_adapter(quality_impact_workspace_key())})

    @app.post("/api/orchestration/code-analysis/quality-impact/mi/prepare")
    def quality_impact_mi_prepare():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            envelope = quality_impact.prepare_mi_request(
                quality_impact_workspace_key(), expected_revision=payload.get('expected_revision'))
        except (MIContractError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "request": envelope})

    @app.post("/api/orchestration/code-analysis/quality-impact/comparison")
    def quality_impact_comparison_action():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            result = quality_impact.comparison_action(
                quality_impact_workspace_key(), payload.get('action'),
                label=payload.get('label'), checkpoint_id=payload.get('checkpoint_id'),
                expected_revision=payload.get('expected_revision'))
        except (ComparisonError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, **result})

    @app.post("/api/orchestration/code-analysis/quality-impact/export")
    def quality_impact_export():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error_response(ValueError('Expected a JSON object'), 400)
        try:
            report = quality_impact.export_report(
                quality_impact_workspace_key(), expected_revision=payload.get('expected_revision'))
        except (ComparisonError, QualityImpactError, OSError, ValueError, TypeError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "report": report})

    @app.post("/api/orchestration/code-analysis/quality-impact/clear")
    def quality_impact_clear():
        quality_impact.clear(quality_impact_workspace_key())
        return jsonify({"ok": True, **quality_impact.snapshot(quality_impact_workspace_key())})

    @app.post("/api/uca/navigation/verify-source")
    def uca_verify_source_selection():
        """Verify a user-selected disk source revision. Never returns source content."""
        if request.mimetype != "application/json":
            return jsonify({"ok":False,"error":"Expected application/json"}), 415
        origin = request.headers.get("Origin")
        if origin:
            from urllib.parse import urlsplit
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
                return jsonify({"ok":False,"error":"Cross-origin request denied"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok":False,"error":"Invalid selection"}), 400
        project_id = workspaces.active_workspace_id
        root = workspaces.resolve_resource("repository")
        if not project_id or root is None or payload.get("project_id") != project_id:
            return jsonify({"ok":False,"error":"Active project/repository mismatch"}), 409
        try:
            selection = verified_selection(root, project_id, payload.get("relative_path"),
                                          payload.get("start_line"), payload.get("end_line"))
        except (SourceEvidenceError, ValueError, OSError) as exc:
            return jsonify({"ok":False,"error":str(exc)}), 409
        response = jsonify({"ok":True,"selection":selection})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/uca/analysis-handoff/inspect")
    def uca_analysis_handoff_inspect():
        """Explicit read-only job/artifact verification; no inferred associations."""
        if request.content_length is None or request.content_length > 8192:
            return jsonify({"ok": False, "error": "Bounded JSON request required"}), 413
        if request.mimetype != "application/json":
            return jsonify({"ok": False, "error": "JSON request required"}), 415
        # Same-origin script can use this endpoint; reject cross-origin browser writes.
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
            return jsonify({"ok": False, "error": "Cross-origin request rejected"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid handoff JSON"}), 400
        try:
            scope = navigation_scope(workspaces.active_workspace_id,
                                     workspaces.resolve_resource("repository"),
                                     context_selection().context_token,
                                     context_selection().revision)
            expected = {"schema", "project_id", "repository_id", "producer", "source_sha256", "job_id", "artifact_id", "module_instance_id"}
            if set(payload) - expected or payload.get("schema") != "pah.uca-analysis-handoff@1":
                raise HandoffError("Unsupported handoff schema or fields")
            handoff = AnalysisHandoff(project_id=payload.get("project_id"),
                                      repository_id=payload.get("repository_id"),
                                      producer=payload.get("producer"),
                                      source_sha256=payload.get("source_sha256"),
                                      job_id=payload.get("job_id"),
                                      artifact_id=payload.get("artifact_id"),
                                      module_instance_id=payload.get("module_instance_id"))
            # Artifact identity must be issued by the producer and present in PAH's
            # existing registry. Never register or synthesize it here.
            artifact = lab_artifacts.get(handoff.artifact_id) if handoff.artifact_id else None
            attach_workspace_job_sources()
            result = inspect_handoff(handoff,
                project_id=scope["project_id"], repository_id=scope["repository_id"],
                readers=job_monitor.readers_snapshot(), artifact=artifact)
            # Invalidate if workspace context was switched during the lookup.
            latest = context_selection()
            if (latest.context_token != scope["context_token"] or
                    latest.revision != scope["context_revision"] or
                    workspaces.active_workspace_id != scope["project_id"]):
                raise HandoffError("Workspace changed during verification")
        except (HandoffError, ValueError, OSError, RuntimeError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        response = jsonify({"ok": True, "result": result})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/uca/navigation/scope")
    def uca_navigation_scope():
        """Return only the currently authorized workspace/repository identity.

        Does not publish navigation or allow source access. Consumers must
        verify source evidence independently, including after project changes.
        """
        selection = context_selection()
        try:
            result = navigation_scope(
                workspaces.active_workspace_id,
                workspaces.resolve_resource("repository"),
                selection.context_token,
                selection.revision,
            )
        except (ValueError, OSError, RuntimeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        response = jsonify({"ok": True, "scope": result})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/orchestration/code-analysis/source-evidence/findings")
    def code_analysis_source_evidence_findings():
        """Opt-in pyPIQUE projection: selection only, never reads source files."""
        project_id = workspaces.active_workspace_id
        root = workspaces.resolve_resource("repository")
        if not project_id or root is None or not workspaces.is_module_enabled("pypique"):
            return jsonify({"ok": False, "error": "An active project, repository and pyPIQUE module are required"}), 409
        view = request.args.get("view", "all")
        if view not in ("all", "scoring"):
            return jsonify({"ok": False, "error": "Unsupported findings view"}), 400
        try:
            # The producer owns parsing, finding identities and projection rules.
            # Never derive scan-time fingerprints from the current checkout.
            from pique_py.source_evidence_locator import project_findings_evidence
            raw_offset = request.args.get("offset", "0")
            if not raw_offset.isascii() or not raw_offset.isdecimal() or len(raw_offset) > 12:
                return jsonify({"ok": False, "error": "Invalid finding page offset"}), 400
            offset = int(raw_offset)
            # Page size limits only the response payload, never the number of
            # findings a user can access. Each page is read from the producer.
            projection = project_findings_evidence(
                str(root), project_id=project_id, view=view, limit=200, offset=offset
            )
        except ImportError:
            return jsonify({"ok": False, "error": "pyPIQUE finding projection is unavailable in this PAH environment"}), 503
        except TypeError:
            return jsonify({"ok": False, "error": "pyPIQUE finding adapter must be updated for paginated evidence"}), 503
        except (OSError, ValueError, KeyError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        if projection.get("schema") != "pypique.source-evidence-projections@1" or projection.get("project_id") != project_id:
            return jsonify({"ok": False, "error": "Unexpected pyPIQUE projection contract"}), 409
        response = jsonify({"ok": True, "projection": projection})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/orchestration/code-analysis/source-evidence/preview")
    def code_analysis_source_evidence_preview():
        """Explicit, same-origin, read-only preview; never invokes an editor."""
        if request.mimetype != "application/json":
            return jsonify({"ok": False, "error": "Expected application/json"}), 415
        origin = request.headers.get("Origin")
        if origin:
            from urllib.parse import urlsplit
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
                return jsonify({"ok": False, "error": "Cross-origin evidence preview denied"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Expected a JSON locator"}), 400
        project_id = workspaces.active_workspace_id
        root = workspaces.resolve_resource("repository")
        if not project_id or root is None:
            return jsonify({"ok": False, "error": "An active research workspace and repository resource are required"}), 409
        try:
            locator = SourceEvidenceLocator.from_mapping(payload)
            excerpt = read_source_evidence(
                repository_root=root, active_project_id=project_id, locator=locator)
        except (SourceEvidenceError, OSError, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        return jsonify({"ok": True, "evidence": excerpt})

    @app.get("/api/orchestration/code-analysis")
    def orchestration_code_analysis():
        sync_code_analysis_lab_artifacts()
        overview = code_analysis_lab.snapshot(context=orchestration_context())
        job_observer._safe(job_observer.workflow_snapshot, overview.get("workflow") or {},
                           workspace=str(workspaces.root or ""))
        return jsonify({
            "ok": True,
            "workspace": str(workspaces.root) if workspaces.root else None,
            **overview,
        })

    @app.get("/api/workspace")
    def get_workspace():
        return jsonify({"ok": True, **workspaces.snapshot()})

    @app.post("/api/workspace/open")
    def open_workspace():
        payload = request.get_json(force=True)
        root = workspaces.open(payload.get("path", ""))
        lab_artifacts.clear()
        bind_workspace_services()
        return jsonify({
            "ok": True,
            "root": str(root),
            **workspaces.snapshot(),
            "analyzer": analyzer.status(),
            "documents": documents.status(),
            "references": references.status(),
            "full_tools": full_tools_status_with_profile(),
            "git": git_service.status(),
        })

    @app.get("/workspaces/<workspace_id>")
    def workspace_overview(workspace_id: str):
        """Addressable workspace page; never changes the host's active context."""
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            abort(404)
        routes = []
        for identity in runtime_registry.instances():
            try:
                routes.append(runtime_registry.route_instance(identity))
            except (ModuleInstanceNotFound, ModuleInstanceConflict):
                continue
        host_id = instance_runtime.instance_id
        home = workspace_home_inventory(
            snapshot, ready_manifests(), routes,
            host_id=host_id, adapter_ids=runtime_registry.module_ids(),
        )
        artifact_count = len(published_artifacts_for_workspace(
            lab_artifacts.all(), workspace_id=snapshot["id"], host_instance_id=host_id,
        ))
        return render_template("workspace_overview.html", workspace=snapshot, home=home,
                               artifact_count=artifact_count, host_id=host_id,
                               launch_modules=[m for m in PROJECT_LAUNCH_MODULES if runtime_registry.can_launch_instance(m)],
                               staged_launch_modules=[m for m in staged_project_modules(component_versions.root, PROJECT_LAUNCH_MODULES)
                                                      if m in snapshot.get("enabled_modules", ())])

    @app.post("/api/research-workspaces/<workspace_id>/projects/<project_id>/code-analyzer/open")
    def workspace_open_embedded_analyzer(workspace_id: str, project_id: str):
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if set(payload) != {"session_id"} or not isinstance(payload["session_id"], str) or not payload["session_id"]:
            return error_response(WorkspaceError("Embedded launch requires the current workspace session"), 400)
        try:
            with workspace_sessions.locked_session(workspace_id, payload["session_id"]):
                workspaces.catalog_snapshot()
                snapshot = workspaces.workspace_snapshot(workspace_id)
                require_application_ready("code_analyzer")
                if module_registry.get("code_analyzer") is None or runtime_registry.get("code_analyzer") is None:
                    raise WorkspaceError("Code Analyzer is not installed or registered")
                context = project_launch_context(snapshot, project_id, "code_analyzer", runtime={})
                if (full_tools.status()["tools"]["analysis"].get("available") and
                        not full_tools.analysis_bound_to(context.project_root)):
                    raise WorkspaceError("Hosted Code Analyzer is bound to another repository. Save its work and restart PAH, or open a separate instance.")
                # No process launch: bind the existing host surface to the
                # explicit project, leaving independent instances untouched.
                workspaces.select_host_project(workspace_id, project_id, expected_root=context.project_root)
                lab_artifacts.clear()
                bind_workspace_services()
                open_native_analyzer(context.project_root)
        except (SessionLedgerError, WorkspaceError, RuntimeRegistryError, OSError, ValueError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "workspace_id": workspace_id, "project_id": project_id,
                        "host_instance_id": instance_runtime.instance_id, "url": "/host?app_focus=code_analyzer"})

    @app.post("/api/research-workspaces/<workspace_id>/projects/<project_id>/modules/<module_id>/instances")
    def workspace_launch_project_instance(workspace_id: str, project_id: str, module_id: str):
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if set(payload) - {"session_id", "runtime_mode"} or ("session_id" in payload and not isinstance(payload["session_id"], str)):
            return error_response(WorkspaceError("Project launch accepts session identity and runtime mode only"), 400)
        mode = payload.get("runtime_mode", "legacy")
        if mode not in ("legacy", "isolated"):
            return error_response(WorkspaceError("Unknown project runtime mode"), 400)
        session_id = payload.get("session_id")
        if mode == "isolated" and not session_id:
            return error_response(WorkspaceError("Independent environment launch requires a session"), 400)
        # Reload the persisted catalog before resolving an explicitly named
        # workspace; this does not activate or select that workspace.
        workspaces.catalog_snapshot()
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            abort(404)
        if mode == "legacy":
            try:
                require_application_ready(module_id)
            except RuntimeRegistryError as exc:
                return error_response(exc, 409)
        if mode == "legacy" and (module_registry.get(module_id) is None or not runtime_registry.can_launch_instance(module_id)):
            return error_response(RuntimeRegistryError("No installed independent application runtime"), 409)
        if mode == "isolated" and module_id not in staged_project_modules(component_versions.root, PROJECT_LAUNCH_MODULES):
            return error_response(RuntimeRegistryError("No staged project application environment"), 409)
        try:
            context = project_launch_context(snapshot, project_id, module_id, runtime={
                "instance_id": instance_runtime.instance_id,
                "runtime_dir": str(instance_runtime.runtime_dir),
                "state_dir": str(workspaces.state_dir),
            }, launch_session_id=session_id)
        except (WorkspaceError, OSError, ValueError) as exc:
            return error_response(exc, 400)
        try:
            # A session-bound launch cannot race a close observation in this host.
            # Legacy identity-only requests remain explicitly unassigned.
            guard = workspace_sessions.locked_session(workspace_id, session_id) if session_id is not None else nullcontext()
            with guard:
                if mode == "isolated":
                    record = runtime_registry.launch_staged_instance(component_versions.root, module_id, context=context)
                else:
                    record = runtime_registry.launch_instance(module_id, context=context)
                route = runtime_registry.route_instance(record["module_instance_id"])
        except SessionLedgerError as exc:
            return error_response(exc, 409)
        except (RuntimeError, ValueError, OSError) as exc:
            return error_response(exc, 503)
        return jsonify({"ok": True, "instance": route}), 201

    @app.get("/workspaces/<workspace_id>/instances/<instance_id>/open")
    def workspace_open_registered_instance(workspace_id: str, instance_id: str):
        """Recheck the exact registered child; never launch or retarget a module."""
        if not workspaces.workspace_snapshot(workspace_id):
            abort(404)
        try:
            route = runtime_registry.route_instance(instance_id)
        except (ModuleInstanceNotFound, ModuleInstanceConflict):
            abort(404, description="This application instance is no longer registered with this PAH host. Return to Workspace Applications and inspect the process log before launching again.")
        if not scoped_instance(route, workspace_id, instance_runtime.instance_id):
            abort(404)
        if is_shared_infrastructure_module(route.get("module_id")):
            abort(404)
        target = local_instance_url(route)
        if not target:
            abort(409, description="The registered instance has no current managed local browser target.")
        if route.get("module_id") == "code_analyzer":
            try:
                readiness = code_analyzer_readiness(runtime_registry, instance_id)
            except (RuntimeError, ValueError, OSError) as exc:
                abort(409, description=str(exc))
            if not readiness.get("ready") or readiness.get("url") != target:
                abort(409, description="Code Analyzer is registered but not browser-ready. Retry after it starts.")
        response = redirect(target)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/research-workspaces/<workspace_id>")
    def research_workspace_detail(workspace_id: str):
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        # A read of Workspace B must never activate it or rebind services
        # associated with Workspace A.
        instances = []
        for identity in runtime_registry.instances():
            try:
                route = runtime_registry.route_instance(identity)
            except ModuleInstanceNotFound:
                continue  # A child may exit between listing and inspection.
            if route.get("workspace_id") == snapshot["id"]:
                instances.append(route)
        return jsonify({
            "ok": True, "workspace": snapshot,
            "instances": instances, "host_instance_id": instance_runtime.instance_id,
        })

    @app.get("/api/research-workspaces/<workspace_id>/instance-activity")
    def research_workspace_instance_activity(workspace_id: str):
        """Read-only activity from this host's explicitly workspace-bound children.

        Legacy module-wide readers and global host jobs cannot be attributed
        to this workspace; they remain available in the original Job Monitor.
        Never switch active context or read producer-private databases.
        """
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        session_id = request.args.get("launch_session_id")
        try:
            guard = workspace_sessions.locked_session(workspace_id, session_id) if session_id is not None else nullcontext()
            with guard:
                result = observe_workspace_activity(snapshot["id"], launch_session_id=session_id)
        except SessionLedgerError as exc:
            return error_response(exc, 409)
        response = jsonify({"ok": True, "workspace_id": snapshot["id"],
                            "host_instance_id": instance_runtime.instance_id, **result})
        response.headers["Cache-Control"] = "no-store"
        return response

    def observe_workspace_activity(workspace_id, *, launch_session_id=None):
        job_observer._safe(job_observer.attach_runtime_readers, runtime_registry, job_monitor)
        routes = []
        for identity in runtime_registry.instances():
            try:
                routes.append(runtime_registry.route_instance(identity))
            except (ModuleInstanceNotFound, ModuleInstanceConflict):
                continue
        return instance_activity_for_workspace(
            routes, job_monitor.readers_snapshot(), workspace_id=workspace_id,
            host_instance_id=instance_runtime.instance_id, launch_session_id=launch_session_id,
        )

    def _workspace_session_request():
        """Reject cross-origin browser mutations; enforce a small JSON contract."""
        from urllib.parse import urlsplit
        origin = request.headers.get("Origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
                return None, (jsonify({"ok": False, "error": "Cross-origin session mutation denied"}), 403)
        if request.mimetype != "application/json":
            return None, (jsonify({"ok": False, "error": "Expected application/json"}), 415)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return None, (jsonify({"ok": False, "error": "Expected a JSON object"}), 400)
        return payload, None

    @app.post("/api/research-workspaces/<workspace_id>/sessions")
    def research_workspace_session_open(workspace_id: str):
        if not workspaces.workspace_snapshot(workspace_id):
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if payload:
            return jsonify({"ok": False, "error": "Session creation accepts no client settings"}), 400
        record = workspace_sessions.open(workspace_id)
        response = jsonify({"ok": True, "session": record})
        response.headers["Cache-Control"] = "no-store"
        return response, 201

    @app.get("/api/research-workspaces/<workspace_id>/sessions")
    def research_workspace_session_history(workspace_id: str):
        if not workspaces.workspace_snapshot(workspace_id):
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        response = jsonify({"ok": True, "workspace_id": workspace_id,
                            **workspace_sessions.history(workspace_id)})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/research-workspaces/<workspace_id>/sessions/<session_id>/close")
    def research_workspace_session_close(workspace_id: str, session_id: str):
        if not workspaces.workspace_snapshot(workspace_id):
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if set(payload) != {"policy"} or payload.get("policy") != "keep_background":
            return jsonify({"ok": False, "error": "Only keep_background is supported until session-owned jobs can be verified"}), 409
        # Do not close a session if its requested observation cannot be saved.
        # No host-global jobs or unnamed module readers are assigned to it.
        try:
            with workspace_sessions.locked_session(workspace_id, session_id, require_open=False) as existing:
                if existing.get("state") == "closed":
                    archived = existing
                else:
                    observed = observe_workspace_activity(workspace_id)
                    archived = workspace_sessions.close(workspace_id, session_id,
                        observed_activity=observed, policy="keep_background",
                        session_activity=session_activity_from_observation(observed, session_id))
        except SessionLedgerError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        except OSError:
            return jsonify({"ok": False, "error": "Could not persist the session archive; session remains open"}), 503
        response = jsonify({"ok": True, "session": archived})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/research-workspaces/<workspace_id>/published-artifacts")
    def research_workspace_published_artifacts(workspace_id: str):
        """Read-only published evidence for this exact workspace in this host.

        Does not activate a workspace or treat legacy/unspecified project paths
        as first-class project bindings. No producer files are opened.
        """
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            return error_response(WorkspaceError(f"Unknown research workspace: {workspace_id}"), 404)
        artifacts = published_artifacts_for_workspace(
            lab_artifacts.all(), workspace_id=snapshot["id"],
            host_instance_id=instance_runtime.instance_id,
        )
        return jsonify({
            "ok": True, "workspace_id": snapshot["id"],
            "host_instance_id": instance_runtime.instance_id,
            "artifacts": artifacts, "count": len(artifacts),
            "scope": "explicitly published in this workspace and PAH host",
        })

    @app.post("/api/research-workspaces/<workspace_id>/projects/<project_id>/handoff-scope/inspect")
    def workspace_handoff_scope_inspect(workspace_id: str, project_id: str):
        # Read-only identity preflight; no artifact contents or transfer capability.
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if set(payload) != {"artifact_id", "receiver_instance_id"} or not all(
                isinstance(v, str) and v.strip() for v in payload.values()):
            return error_response(ValueError("Explicit artifact and receiving instance identities required"), 400)
        workspaces.catalog_snapshot()
        snapshot = workspaces.workspace_snapshot(workspace_id)
        if not snapshot:
            abort(404)
        try:
            artifact = lab_artifacts.get(payload["artifact_id"])
            entries = published_artifacts_for_workspace([artifact] if artifact else [],
                workspace_id=workspace_id, host_instance_id=instance_runtime.instance_id)
            if not entries:
                raise ValueError("Artifact lacks matching workspace publication metadata")
            producer = runtime_registry.route_instance(entries[0]["module_instance_id"])
            receiver = runtime_registry.route_instance(payload["receiver_instance_id"])
            result = inspect_project_handoff_scope(artifact, snapshot, project_id,
                host_instance_id=instance_runtime.instance_id, producer_route=producer, receiver_route=receiver)
        except (ValueError, ModuleInstanceNotFound, ModuleInstanceConflict) as exc:
            return error_response(exc, 409)
        response = jsonify({"ok": True, "result": result})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/research-workspaces/<workspace_id>/projects/from-legacy")
    def associate_workspace_legacy_repository(workspace_id: str):
        payload, error = _workspace_session_request()
        if error is not None:
            return error
        if set(payload) != {"expected_path"} or not isinstance(payload["expected_path"], str) or not payload["expected_path"]:
            return error_response(WorkspaceError("Expected the explicitly reviewed legacy repository path"), 400)
        try:
            project = workspaces.associate_legacy_repository(workspace_id, expected_path=payload["expected_path"])
        except (WorkspaceError, OSError, ValueError) as exc:
            return error_response(exc, 409)
        return jsonify({"ok": True, "project": project,
                        "workspace": workspaces.workspace_snapshot(workspace_id)})

    @app.post("/api/research-workspaces/<workspace_id>/projects")
    def add_workspace_project(workspace_id: str):
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return error_response(ValueError("Project request must be an object"), 400)
        project = workspaces.add_project(
            workspace_id, payload.get("name"), root_id=payload.get("root_id", ""),
            relative_path=payload.get("relative_path"), project_id=payload.get("id"),
        )
        return jsonify({"ok": True, "project": project,
                        "workspace": workspaces.workspace_snapshot(workspace_id)}), 201

    @app.get("/api/research-workspaces")
    def research_workspaces():
        return jsonify({"ok": True, **workspaces.catalog_snapshot()})

    @app.get("/api/research-workspaces/initialization")
    def research_workspace_initialization():
        return jsonify({"ok": True, **workspace_initialization_snapshot()})

    @app.post("/api/research-workspaces/initialize")
    def initialize_research_workspace():
        payload = request.get_json(force=True)
        if not isinstance(payload, dict):
            return error_response(ValueError("Initialization request must be an object"))
        enabled_modules = payload.get("enabled_modules", [])
        resources = payload.get("resources", {})
        projects = payload.get("projects", [])
        if not isinstance(projects, list):
            return error_response(ValueError("projects must be a JSON list"))
        if not isinstance(enabled_modules, list):
            return error_response(ValueError("enabled_modules must be a JSON list"))
        if not isinstance(resources, dict):
            return error_response(ValueError("resources must be a JSON object keyed by resource role"))

        installed_ids = {item.module_id for item in module_registry.all()
                         if not is_shared_infrastructure_module(item.module_id)}
        unavailable_modules = sorted({str(value) for value in enabled_modules if str(value) not in installed_ids})
        if unavailable_modules:
            return error_response(ValueError(
                "Unavailable modules selected: " + ", ".join(unavailable_modules)
            ))

        catalog_roots = {item["id"]: item for item in workspaces.catalog_snapshot().get("shared_roots", [])}
        unavailable_roots = []
        for binding in resources.values():
            if not binding:
                continue
            if not isinstance(binding, dict):
                return error_response(ValueError("Each resource mapping must be a JSON object"))
            root_id = str(binding.get("root_id") or "").strip()
            if not root_id:
                continue
            root = catalog_roots.get(root_id)
            if root is None:
                unavailable_roots.append(f"{root_id} (not registered)")
            elif not root.get("available"):
                unavailable_roots.append(root_id)
            else:
                relative_path = str(binding.get("relative_path") or "").strip()
                if relative_path:
                    candidate = (Path(str(root.get("local_path"))) / relative_path).resolve()
                    root_path = Path(str(root.get("local_path"))).resolve()
                    try:
                        candidate.relative_to(root_path)
                    except ValueError:
                        unavailable_roots.append(f"{root_id}/{relative_path} (outside registered root)")
                    else:
                        if not candidate.exists() or not candidate.is_dir():
                            unavailable_roots.append(f"{root_id}/{relative_path}")
        if unavailable_roots:
            return error_response(ValueError(
                "Unavailable resource roots selected: " + ", ".join(sorted(set(unavailable_roots)))
            ))

        workspace = workspaces.create_workspace(
            payload.get("name", ""),
            workspace_id=payload.get("id"),
            activate=bool(payload.get("activate", True)),
            enabled_modules=enabled_modules,
            resources=resources,
            projects=projects,
        )
        if workspace.get("active"):
            lab_artifacts.clear()
            bind_workspace_services()
        return jsonify({
            "ok": True,
            "workspace": workspace,
            **workspaces.catalog_snapshot(),
        })

    @app.post("/api/research-workspaces")
    def create_research_workspace():
        payload = request.get_json(force=True) or {}
        workspace = workspaces.create_workspace(
            payload.get("name", ""),
            workspace_id=payload.get("id"),
            activate=bool(payload.get("activate", False)),
            enabled_modules=payload.get("enabled_modules") if "enabled_modules" in payload else None,
        )
        if workspace.get("active"):
            lab_artifacts.clear()
            bind_workspace_services()
        return jsonify({"ok": True, "workspace": workspace, **workspaces.catalog_snapshot()})

    @app.post("/api/research-workspaces/<workspace_id>/activate")
    def activate_research_workspace(workspace_id: str):
        workspace = workspaces.activate(workspace_id)
        lab_artifacts.clear()
        bind_workspace_services()
        return jsonify({
            "ok": True,
            "workspace": workspace,
            **workspaces.snapshot(),
            "analyzer": analyzer.status(),
            "documents": documents.status(),
            "references": references.status(),
            "full_tools": full_tools_status_with_profile(),
            "git": git_service.status(),
        })

    @app.put("/api/research-workspaces/<workspace_id>/modules")
    def configure_workspace_modules(workspace_id: str):
        payload = request.get_json(force=True) or {}
        if not isinstance(payload.get("enabled_modules"), list):
            return error_response(ValueError("enabled_modules must be a JSON list"))
        workspace = workspaces.set_enabled_modules(workspace_id, payload.get("enabled_modules"))
        if workspace.get("active"):
            bind_workspace_services()
        return jsonify({
            "ok": True,
            "workspace": workspace,
            "module_profile": module_state_snapshot() if workspace.get("active") else None,
            **workspaces.catalog_snapshot(),
        })

    @app.put("/api/research-workspaces/<workspace_id>/modules/<module_id>")
    def configure_workspace_module(workspace_id: str, module_id: str):
        payload = request.get_json(force=True) or {}
        if "enabled" not in payload or not isinstance(payload.get("enabled"), bool):
            return error_response(ValueError("enabled must be a JSON boolean"))
        workspace = workspaces.set_module_enabled(workspace_id, module_id, payload["enabled"])
        if workspace.get("active"):
            if not payload["enabled"]:
                runtime_registry.shutdown(module_id, orchestration_context().for_module(module_id))
            bind_workspace_services()
        return jsonify({
            "ok": True,
            "workspace": workspace,
            "module_profile": module_state_snapshot() if workspace.get("active") else None,
            **workspaces.catalog_snapshot(),
        })

    @app.put("/api/shared-roots/<root_id>")
    def configure_shared_root(root_id: str):
        payload = request.get_json(force=True) or {}
        root = workspaces.register_root(
            root_id,
            name=payload.get("name"),
            role=payload.get("role"),
            path=payload.get("path") if "path" in payload else None,
            sync_policy=payload.get("sync_policy", "externally_managed"),
            transport_hint=payload.get("transport_hint"),
        )
        bind_workspace_services()
        return jsonify({"ok": True, "shared_root": root, **workspaces.catalog_snapshot()})

    @app.put("/api/research-workspaces/<workspace_id>/resources/<role>")
    def configure_workspace_resource(workspace_id: str, role: str):
        payload = request.get_json(force=True) or {}
        workspace = workspaces.set_resource(
            workspace_id,
            role,
            root_id=payload.get("root_id", ""),
            relative_path=payload.get("relative_path"),
        )
        if workspace.get("active"):
            lab_artifacts.clear()
            bind_workspace_services()
        return jsonify({"ok": True, "workspace": workspace, **workspaces.snapshot()})

    @app.delete("/api/research-workspaces/<workspace_id>/resources/<role>")
    def remove_workspace_resource(workspace_id: str, role: str):
        workspace = workspaces.remove_resource(workspace_id, role)
        if workspace.get("active"):
            lab_artifacts.clear()
            bind_workspace_services()
        return jsonify({"ok": True, "workspace": workspace, **workspaces.snapshot()})


    @app.get("/git")
    def git_workspace():
        return render_template("git.html")

    @app.get("/api/git/status")
    def git_status():
        return jsonify({"ok": True, **git_service.status()})

    @app.post("/api/git/init")
    def git_init():
        return jsonify({"ok": True, **git_service.init()})

    @app.get("/api/git/diff")
    def git_diff():
        staged = request.args.get("staged", "0").lower() in {"1", "true", "yes"}
        path = request.args.get("path") or None
        return jsonify({"ok": True, **git_service.diff(path=path, staged=staged)})

    @app.post("/api/git/stage")
    def git_stage():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **git_service.stage(payload.get("paths") or [])})

    @app.post("/api/git/unstage")
    def git_unstage():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **git_service.unstage(payload.get("paths") or [])})

    @app.post("/api/git/commit")
    def git_commit():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **git_service.commit(str(payload.get("message", "")))})

    @app.get("/api/git/history")
    def git_history():
        limit = request.args.get("limit", "40")
        try:
            parsed_limit = int(limit)
        except ValueError:
            raise GitError("Git history limit must be an integer.")
        return jsonify({"ok": True, "history": git_service.history(limit=parsed_limit)})

    @app.get("/api/git/branches")
    def git_branches():
        return jsonify({"ok": True, **git_service.branches()})

    @app.post("/api/git/branches/switch")
    def git_switch_branch():
        payload = request.get_json(silent=True) or {}
        result = git_service.switch_branch(str(payload.get("name", "")))
        # A branch switch may replace Python/document files on disk. Preserve
        # dirty editor buffers client-side, but invalidate quick analysis so PAH
        # never presents pre-switch analyzer results as current.
        analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.post("/api/git/connectivity")
    def git_connectivity():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **git_service.set_connectivity(str(payload.get("mode", "")))})

    @app.get("/api/git/remotes")
    def git_remotes():
        status = git_service.status()
        return jsonify({
            "ok": True,
            "remotes": status.get("remotes", []),
            "tracking": status.get("tracking"),
            "connectivity_mode": status.get("connectivity_mode"),
            "local_only": status.get("local_only", True),
            "remote_enabled": status.get("remote_enabled", False),
        })

    @app.post("/api/git/remotes")
    def git_add_remote():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **git_service.add_remote(str(payload.get("name", "")), str(payload.get("url", ""))),
        })

    @app.delete("/api/git/remotes/<name>")
    def git_remove_remote(name: str):
        return jsonify({"ok": True, **git_service.remove_remote(name)})

    @app.post("/api/git/fetch")
    def git_fetch():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **git_service.fetch(payload.get("remote") or None, prune=bool(payload.get("prune", True))),
        })

    @app.post("/api/git/pull")
    def git_pull():
        payload = request.get_json(silent=True) or {}
        result = git_service.pull(payload.get("remote") or None)
        analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.post("/api/git/push")
    def git_push():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **git_service.push(
                payload.get("remote") or None,
                set_upstream=bool(payload.get("set_upstream", False)),
            ),
        })

    @app.post("/api/git/clone")
    def git_clone():
        payload = request.get_json(silent=True) or {}
        result = git_service.clone(
            str(payload.get("url", "")),
            str(payload.get("destination", "")),
            branch=str(payload.get("branch", "")) or None,
        )
        return jsonify({"ok": True, **result})

    @app.post("/api/git/submodules/update")
    def git_update_submodules():
        payload = request.get_json(silent=True) or {}
        result = git_service.update_submodules(str(payload.get("mode", "recorded")))
        analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.post("/api/overleaf/import-zip")
    def overleaf_import_zip():
        archive = request.files.get("archive")
        if archive is None or not archive.filename:
            raise OverleafImportError("Choose an Overleaf source ZIP to import.")
        destination = request.form.get("destination", "")
        result = overleaf.import_zip(archive.stream, destination, filename=archive.filename)
        return jsonify({"ok": True, **result, **git_service.connectivity()})

    @app.post("/api/overleaf/clone")
    def overleaf_clone():
        payload = request.get_json(silent=True) or {}
        cloned = git_service.clone(
            str(payload.get("url", "")),
            str(payload.get("destination", "")),
            branch=str(payload.get("branch", "")) or None,
        )
        project = overleaf.inspect_project(cloned["destination"])
        return jsonify({
            "ok": True,
            "acquisition_mode": "git",
            **cloned,
            "project": project,
            **git_service.connectivity(),
        })

    @app.get("/api/overleaf/status")
    def overleaf_status():
        remote = request.args.get("remote") or None
        return jsonify({"ok": True, **overleaf_sync_payload(remote)})

    @app.post("/api/overleaf/fetch")
    def overleaf_fetch():
        payload = request.get_json(silent=True) or {}
        root = workspaces.require_root()
        remote = overleaf.select_remote(git_service.status().get("remotes", []), payload.get("remote"))
        if not remote:
            raise OverleafImportError("Choose a recognized Overleaf Git remote before fetching.")
        git_service.fetch(remote)
        overleaf.record_sync_event(root, remote, "fetch")
        return jsonify({"ok": True, **overleaf_sync_payload(remote)})

    @app.post("/api/overleaf/pull")
    def overleaf_pull():
        payload = request.get_json(silent=True) or {}
        root = workspaces.require_root()
        status = git_service.status()
        remote = overleaf.select_remote(status.get("remotes", []), payload.get("remote"))
        if not remote:
            raise OverleafImportError("Choose a recognized Overleaf Git remote before pulling.")
        if status.get("has_conflicts"):
            raise GitError("Overleaf pull is blocked while unresolved Git conflicts exist.")
        git_service.pull(remote)
        overleaf.record_sync_event(root, remote, "pull")
        analyzer.mark_stale()
        return jsonify({"ok": True, **overleaf_sync_payload(remote)})

    @app.post("/api/overleaf/push")
    def overleaf_push():
        payload = request.get_json(silent=True) or {}
        root = workspaces.require_root()
        status = git_service.status()
        remote = overleaf.select_remote(status.get("remotes", []), payload.get("remote"))
        if not remote:
            raise OverleafImportError("Choose a recognized Overleaf Git remote before pushing.")
        if status.get("has_conflicts"):
            raise GitError("Overleaf push is blocked while unresolved Git conflicts exist.")
        comparison = git_service.remote_comparison(remote)
        if comparison.get("state") in {"behind", "diverged"}:
            raise GitError("Overleaf push is blocked because the cached remote state is behind/diverged. Fetch and resolve the remote changes first.")
        git_service.push(remote, set_upstream=not bool(status.get("tracking")))
        overleaf.record_sync_event(root, remote, "push")
        return jsonify({"ok": True, **overleaf_sync_payload(remote)})

    @app.post("/api/overleaf/bibtex/import")
    def overleaf_import_bibtex():
        payload = request.get_json(silent=True) or {}
        relative = str(payload.get("path", "")).strip()
        path = fs().resolve(relative, must_exist=True)
        if not path.is_file() or path.suffix.lower() != ".bib":
            raise OverleafImportError("Choose a .bib file from the current PAH workspace.")
        text = path.read_text(encoding="utf-8")
        result = references.import_bibtex(text)
        return jsonify({"ok": True, "path": relative, **result, "references": references.status()})

    @app.get("/api/tree")
    def get_tree():
        relative = request.args.get("path", ".")
        return jsonify({"ok": True, "path": relative, "tree": fs().list_directory(relative)})

    @app.get("/api/file")
    def read_file():
        result = fs().read_text(request.args.get("path", ""))
        result["language"] = fs().language_for(result["path"])
        return jsonify({"ok": True, **result})

    @app.put("/api/file")
    def save_file():
        payload = request.get_json(force=True)
        relative = payload.get("path", "")
        if not isinstance(payload.get("source_sha256"), str):
            return error_response(
                FileSystemError("An expected source_sha256 is required to save an editor file."), 428
            )
        result = fs().write_text(
            relative, payload.get("content", ""), expected_sha256=payload["source_sha256"]
        )
        if str(relative).lower().endswith(".py"):
            analyzer.mark_stale()
        return jsonify({"ok": True, **result, "analyzer_stale": analyzer.status()["stale"]})

    @app.post("/api/fs/create")
    def create_item():
        payload = request.get_json(force=True)
        relative = payload.get("path", "")
        kind = payload.get("kind", "file")
        result = fs().create(relative, kind)
        if kind == "file" and str(relative).lower().endswith(".py"):
            analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.post("/api/fs/rename")
    def rename_item():
        payload = request.get_json(force=True)
        relative = payload.get("path", "")
        relevant = analyzer_relevant_path(relative) or str(payload.get("new_name", "")).lower().endswith(".py")
        result = fs().rename(relative, payload.get("new_name", ""))
        if relevant:
            analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.post("/api/fs/move")
    def move_item():
        payload = request.get_json(force=True)
        relative = payload.get("path", "")
        relevant = analyzer_relevant_path(relative) or str(payload.get("destination", "")).lower().endswith(".py")
        result = fs().move(relative, payload.get("destination", ""))
        if relevant:
            analyzer.mark_stale()
        return jsonify({"ok": True, **result})

    @app.delete("/api/fs")
    def delete_item():
        relative = request.args.get("path", "")
        relevant = analyzer_relevant_path(relative)
        fs().delete(relative)
        if relevant:
            analyzer.mark_stale()
        return jsonify({"ok": True})

    @app.get("/api/environment")
    def environment_status():
        before = context_selection()
        status = environments.status()
        if context_selection().context_token != before.context_token:
            return error_response(StaleWorkspaceContext("Host editor context changed during Python status inspection."), 409)
        return jsonify({"ok": True, **status, "workspace_id": before.workspace_id,
                        "host_project_id": before.host_project_id})

    @app.post("/api/environment/create")
    def environment_create():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **environments.create(payload.get("path", ".venv"), payload.get("python"))})

    @app.post("/api/environment/select")
    def environment_select():
        payload = request.get_json(force=True)
        return jsonify({"ok": True, **environments.select(payload.get("path"))})

    @app.post("/api/terminal/start")
    def terminal_start():
        session = terminals.start(workspaces.require_root(), environments.process_env())
        return jsonify({"ok": True, "id": session.id})

    @app.get("/api/terminal/read")
    def terminal_read():
        return jsonify({"ok": True, **terminals.read(request.args.get("id", ""))})

    @app.post("/api/terminal/input")
    def terminal_input():
        payload = request.get_json(force=True)
        terminals.write(payload.get("id", ""), payload.get("data", ""))
        return jsonify({"ok": True})

    @app.post("/api/terminal/resize")
    def terminal_resize():
        payload = request.get_json(force=True)
        terminals.resize(payload.get("id", ""), payload.get("cols", 80), payload.get("rows", 24))
        return jsonify({"ok": True})

    @app.delete("/api/terminal")
    def terminal_stop():
        terminals.stop(request.args.get("id", ""))
        return jsonify({"ok": True})

    @app.post("/api/run")
    def run_python():
        payload = request.get_json(force=True)
        relative = payload.get("path", "")
        file_path = fs().resolve(relative, must_exist=True)
        if not file_path.is_file() or file_path.suffix.lower() != ".py":
            raise FileSystemError("Run File currently supports Python (.py) files only.")
        session_id = payload.get("terminal_id")
        if not session_id:
            session_id = terminals.start(workspaces.require_root(), environments.process_env()).id
        args = payload.get("args", [])
        if not isinstance(args, list):
            raise FileSystemError("Run arguments must be a list.")
        command = shlex.join([str(environments.interpreter()), str(file_path), *[str(x) for x in args]])
        terminals.write(session_id, command + "\n")
        return jsonify({"ok": True, "terminal_id": session_id, "command": command})

    @app.post("/api/uca/analyzer/provider-navigation")
    def uca_provider_navigation():
        """Explicit read-only Python/ATLAS analysis of one selected source file.

        The installed Code Analyzer module owns parsing, capabilities, and
        source-revision verification. PAH owns workspace authorization only.
        """
        if request.mimetype != "application/json":
            return jsonify({"ok": False, "error": "Expected application/json"}), 415
        origin = request.headers.get("Origin")
        if origin:
            from urllib.parse import urlsplit
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
                return jsonify({"ok": False, "error": "Cross-origin request denied"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Expected a JSON object"}), 400
        project_id = workspaces.active_workspace_id
        root = workspaces.resolve_resource("repository")
        if (not project_id or root is None or
                not workspaces.is_module_enabled("code_analyzer") or
                payload.get("project_id") != project_id):
            return jsonify({"ok": False, "error": "Active project/repository mismatch"}), 409
        relative = payload.get("relative_path")
        if not isinstance(relative, str) or not relative or len(relative) > 2048:
            return jsonify({"ok": False, "error": "Invalid source path"}), 400
        before = context_selection()
        try:
            from code_analyzer.language_providers.navigation import build_navigation_snapshot
            snapshot = build_navigation_snapshot(relative, root)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            # Never return source text, absolute filesystem paths or tracebacks.
            return jsonify({"ok": False, "error": "Provider unavailable or source could not be verified"}), 409
        after = context_selection()
        if (before.context_token != after.context_token or
                before.revision != after.revision or
                project_id != workspaces.active_workspace_id or
                root != workspaces.resolve_resource("repository")):
            return jsonify({"ok": False, "error": "Workspace changed during analysis"}), 409
        response = jsonify({"ok": True, "project_id": project_id, "snapshot": snapshot})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/analyzer/status")
    def analyzer_status():
        if workspaces.root is not None:
            analyzer.bind(workspaces.root)
        return jsonify({"ok": True, **analyzer.status()})

    @app.post("/api/analyzer/analyze")
    def analyzer_analyze():
        analyzer.bind(workspaces.require_root())
        result = analyzer.analyze()
        sync_code_analysis_artifacts()
        return jsonify({"ok": True, **result})

    @app.get("/api/analyzer/functions")
    def analyzer_functions():
        return jsonify({"ok": True, "functions": analyzer.functions(), "stale": analyzer.status()["stale"]})

    @app.get("/api/analyzer/file")
    def analyzer_file():
        return jsonify({"ok": True, **analyzer.file_entities(request.args.get("path", ""))})

    @app.get("/api/analyzer/entity")
    def analyzer_entity():
        return jsonify({"ok": True, "entity": analyzer.entity(request.args.get("id", "")), "stale": analyzer.status()["stale"]})

    @app.get("/api/analyzer/dependencies")
    def analyzer_dependencies():
        return jsonify({"ok": True, **analyzer.dependencies(request.args.get("id", ""))})

    @app.get("/api/analyzer/similar")
    def analyzer_similar():
        return jsonify({
            "ok": True,
            **analyzer.similar(
                request.args.get("id", ""),
                limit=int(request.args.get("limit", 8)),
                context_depth=int(request.args.get("context_depth", 1)),
                distance_decay=float(request.args.get("distance_decay", 0.5)),
                external_import_weight=float(request.args.get("external_import_weight", 0.20)),
            ),
        })

    @app.post("/api/analyzer/compare")
    def analyzer_compare():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **analyzer.compare(
                payload.get("left_id", ""),
                payload.get("right_id", ""),
                context_depth=int(payload.get("context_depth", 1)),
                distance_decay=float(payload.get("distance_decay", 0.5)),
                external_import_weight=float(payload.get("external_import_weight", 0.20)),
            ),
        })

    @app.post("/api/analyzer/matrix")
    def analyzer_matrix():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **analyzer.matrix(
                include_matrix=bool(payload.get("include_matrix", False)),
                context_depth=int(payload.get("context_depth", 1)),
                distance_decay=float(payload.get("distance_decay", 0.5)),
                external_import_weight=float(payload.get("external_import_weight", 0.20)),
                ordering=str(payload.get("ordering", "qualified_name")),
            ),
        })

    @app.post("/api/analyzer/duplicates")
    def analyzer_duplicates():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **analyzer.duplicates(
                threshold=float(payload.get("threshold", 0.65)),
                limit=int(payload.get("limit", 25)),
                factor_limit=int(payload.get("factor_limit", 12)),
                context_depth=int(payload.get("context_depth", 1)),
                distance_decay=float(payload.get("distance_decay", 0.5)),
                external_import_weight=float(payload.get("external_import_weight", 0.20)),
                include_source=bool(payload.get("include_source", False)),
            ),
        })

    @app.post("/api/analyzer/clusters")
    def analyzer_clusters():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **analyzer.clusters(
                k=int(payload.get("k", 3)),
                random_state=int(payload.get("random_state", 42)),
                context_depth=int(payload.get("context_depth", 1)),
                distance_decay=float(payload.get("distance_decay", 0.5)),
                external_import_weight=float(payload.get("external_import_weight", 0.20)),
                ordering=str(payload.get("ordering", "qualified_name")),
                common_factor_limit=int(payload.get("common_factor_limit", 12)),
            ),
        })


    @app.get("/api/documents/status")
    def document_status():
        return jsonify({"ok": True, **documents.status()})

    @app.get("/api/documents/files")
    def document_files():
        return jsonify({"ok": True, "files": documents.files()})

    @app.post("/api/documents/diagram/parse")
    def document_parse_diagram():
        payload = request.get_json(silent=True) or {}
        return jsonify({
            "ok": True,
            **documents.parse_diagram(
                str(payload.get("content", "")),
                direction=payload.get("direction"),
                preset=payload.get("preset"),
            ),
        })

    @app.post("/api/documents/latex/compile")
    def document_compile_latex():
        payload = request.get_json(silent=True) or {}
        return jsonify({"ok": True, **documents.compile_latex(str(payload.get("path", "")))})

    @app.get("/api/documents/build")
    def document_build_file():
        path = documents.build_file(
            request.args.get("build_id", ""),
            request.args.get("filename", ""),
        )
        return send_file(path, mimetype="application/pdf", as_attachment=False, download_name=path.name)

    @app.post("/api/documents/code-snippet")
    def document_code_snippet():
        payload = request.get_json(silent=True) or {}
        target = str(payload.get("target", ""))
        target_path = fs().resolve(target, must_exist=True)
        if not target_path.is_file():
            raise FileSystemError("Code-reference target must be a file.")
        entity = analyzer.entity(str(payload.get("entity_id", "")))
        snippet = code_document_snippet(
            entity,
            target,
            include_source=bool(payload.get("include_source", False)),
        )
        return jsonify({"ok": True, "target": target, "snippet": snippet, "entity": entity})


    @app.get("/api/full-tools/status")
    def full_tools_status():
        start_enabled_full_tools()
        return jsonify({"ok": True, **full_tools_status_with_profile()})

    @app.post("/api/full-tools/refresh")
    def full_tools_refresh():
        repository_root = workspaces.root
        document_root = workspaces.resolve_resource("documents") or repository_root
        full_tools.bind_workspace(repository_root)
        full_tools.bind_document_root(document_root)
        start_enabled_full_tools()
        ref_status = references.status()
        full_tools.bind_reference_library(ref_status.get("library_root") if ref_status.get("configured") else None)
        return jsonify({"ok": True, **full_tools_status_with_profile()})

    @app.post("/api/research-search/launch")
    def research_search_launch():
        try:
            require_enabled_module("research_search")
            require_enabled_module("reference_manager")
            with job_observer.trace("Research Search launch dispatch"):
                return jsonify({"ok": True, **full_tools.launch_research_search()})
        except RuntimeError as exc:
            return error_response(exc, 503)

    @app.post("/api/full-tools/return")
    def full_tools_return():
        payload = request.get_json(silent=True) or {}
        mode = str(payload.get("mode", ""))
        # Full Analysis retains the standalone refactor controls, so returning
        # from it conservatively invalidates the quick-panel analyzer cache.
        if mode == "analysis":
            analyzer.mark_stale()
        # If the user changed the library from inside the full Reference Manager,
        # adopt that selection back into PAH's quick reference surface.
        if mode == "references":
            tool_root = full_tools.reference_library_from_tool()
            current = references.status().get("library_root")
            if tool_root is not None and str(tool_root) != str(current or ""):
                references.select_library(tool_root)
        return jsonify({
            "ok": True,
            "analyzer": analyzer.status(),
            "references": references.status(),
        })


    @app.get("/api/references/status")
    def reference_status():
        references.bind_workspace(workspaces.root)
        tool_root = full_tools.reference_library_from_tool()
        current = references.status().get("library_root")
        if tool_root is not None and str(tool_root) != str(current or ""):
            references.select_library(tool_root)
        return jsonify({"ok": True, **references.status()})

    @app.post("/api/references/library")
    def reference_select_library():
        payload = request.get_json(silent=True) or {}
        result = references.select_library(str(payload.get("path", "")))
        full_tools.bind_reference_library(result.get("library_root"))
        return jsonify({"ok": True, **result})

    @app.delete("/api/references/library")
    def reference_clear_library():
        result = references.clear_library()
        full_tools.bind_reference_library(None)
        return jsonify({"ok": True, **result})

    @app.post("/api/references/library/use-workspace")
    def reference_use_workspace():
        references.bind_workspace(workspaces.require_root())
        result = references.use_workspace()
        full_tools.bind_reference_library(result.get("library_root"))
        return jsonify({"ok": True, **result})

    @app.get("/api/references/papers")
    def reference_papers():
        return jsonify({
            "ok": True,
            **references.papers(
                query=request.args.get("q", ""),
                status=request.args.get("status", ""),
                topic=request.args.get("topic", ""),
                limit=int(request.args.get("limit", 500)),
            ),
        })

    @app.get("/api/references/paper")
    def reference_paper():
        return jsonify({"ok": True, "paper": references.paper(request.args.get("id", ""))})

    @app.put("/api/references/paper")
    def reference_save_paper():
        payload = request.get_json(silent=True) or {}
        paper = references.save_paper(
            str(payload.get("paper_id", "")),
            status=payload.get("status"),
            notes=payload.get("notes"),
        )
        return jsonify({"ok": True, "paper": paper, "summary": references.status().get("summary")})

    @app.post("/api/references/sync")
    def reference_sync():
        payload = request.get_json(silent=True) or {}
        with job_observer.trace("Reference Manager library sync"):
            return jsonify({
                "ok": True,
                **references.sync(
                    detect_moves=bool(payload.get("detect_moves", True)),
                    extract_titles=bool(payload.get("extract_titles", False)),
                ),
            })

    @app.get("/api/references/duplicates")
    def reference_duplicates():
        return jsonify({"ok": True, "groups": references.duplicates()})

    @app.post("/api/references/bibtex/import")
    def reference_import_bibtex():
        payload = request.get_json(silent=True) or {}
        with job_observer.trace("Reference Manager BibTeX import"):
            return jsonify({"ok": True, **references.import_bibtex(str(payload.get("content", "")))})

    @app.get("/api/references/pdf")
    def reference_pdf():
        path = references.pdf_file(request.args.get("id", ""))
        return send_file(path, mimetype="application/pdf", as_attachment=False, download_name=path.name)

    @app.post("/api/references/document-snippet")
    def reference_document_snippet_route():
        payload = request.get_json(silent=True) or {}
        target = str(payload.get("target", ""))
        target_path = fs().resolve(target, must_exist=True)
        if not target_path.is_file():
            raise FileSystemError("Reference target must be a file.")
        paper = references.paper(str(payload.get("paper_id", "")))
        snippet = reference_document_snippet(
            paper,
            target,
            kind=str(payload.get("kind", "citation")),
        )
        return jsonify({"ok": True, "target": target, "snippet": snippet, "paper": paper})

    # ------------------------------------------------------------------
    # PAH-owned cross-module workflows (0.5)
    # ------------------------------------------------------------------
    @app.post("/api/workflows/diagram/entity")
    def workflow_entity_diagram():
        require_current_analysis()
        payload = request.get_json(silent=True) or {}
        entity = analyzer.entity(str(payload.get("entity_id", "")))
        dependencies = analyzer.dependencies(str(entity.get("id", "")))
        source = entity_dependency_diagram(
            entity,
            dependencies,
            direction=str(payload.get("direction", "LR") or "LR"),
            preset=str(payload.get("preset", "architecture") or "architecture"),
        )
        # Validation/rendering remains DocumentEngine-owned.
        parsed = documents.parse_diagram(source)
        target = str(payload.get("target") or suggested_diagram_path(entity))
        if not target.lower().endswith(".diagram"):
            raise FileSystemError("Generated analyzer diagrams must use the .diagram extension.")
        target_path = fs().resolve(target)
        if target_path.exists():
            raise FileSystemError(f"Diagram already exists: {target}")
        result = fs().write_text(target, source)
        return jsonify({
            "ok": True,
            "path": result["path"],
            "source": source,
            "mermaid": parsed.get("mermaid", ""),
            "graph": parsed.get("graph", {}),
            "entity": entity,
        })

    @app.post("/api/workflows/diagram/document-snippet")
    def workflow_diagram_document_snippet():
        payload = request.get_json(silent=True) or {}
        diagram_path = str(payload.get("diagram_path", ""))
        target = str(payload.get("target", ""))
        diagram_file = fs().resolve(diagram_path, must_exist=True)
        target_file = fs().resolve(target, must_exist=True)
        if not diagram_file.is_file() or diagram_file.suffix.lower() != ".diagram":
            raise FileSystemError("Open a .diagram file before inserting it into a document.")
        if not target_file.is_file():
            raise FileSystemError("Diagram insertion target must be a file.")
        parsed = documents.parse_diagram(str(payload.get("content", "")))
        snippet = diagram_document_snippet(diagram_path, target, str(parsed.get("mermaid", "")))
        return jsonify({"ok": True, "target": target, "snippet": snippet, "graph": parsed.get("graph", {})})

    @app.post("/api/workflows/docs/scaffold")
    def workflow_documentation_scaffold():
        require_current_analysis()
        payload = request.get_json(silent=True) or {}
        kind = str(payload.get("kind", "entity") or "entity").lower()
        target = str(payload.get("target") or "").strip()

        if kind == "entity":
            entity = analyzer.entity(str(payload.get("entity_id", "")))
            content = entity_scaffold(entity, analyzer.dependencies(str(entity.get("id", ""))))
            default_name = str(entity.get("qualified_name") or entity.get("name") or "entity").replace(".", "_")
            suggested = f"docs/code/{default_name}.md"
        elif kind == "file":
            path = str(payload.get("path", ""))
            content = file_scaffold(path, analyzer.file_entities(path)["entities"])
            stem = Path(path).stem or "module"
            suggested = f"docs/code/{stem}.md"
        elif kind == "project":
            content = project_scaffold(analyzer.overview(), analyzer.functions())
            suggested = "docs/technical_overview.md"
        else:
            raise DocumentationScaffoldError("Scaffold kind must be entity, file, or project.")

        destination = target or suggested
        if not destination.lower().endswith((".md", ".markdown")):
            raise FileSystemError("PAH 0.5 documentation scaffolds are Markdown files.")
        destination_path = fs().resolve(destination)
        if destination_path.exists():
            raise FileSystemError(f"Documentation file already exists: {destination}")
        result = fs().write_text(destination, content)
        return jsonify({"ok": True, "path": result["path"], "content": content, "kind": kind})

    @app.post("/api/workflows/code/refresh")
    def workflow_refresh_code_references():
        require_current_analysis()
        payload = request.get_json(silent=True) or {}
        target = str(payload.get("target", ""))
        target_path = fs().resolve(target, must_exist=True)
        if not target_path.is_file():
            raise FileSystemError("Code-reference refresh target must be a file.")
        result = refresh_code_references(
            str(payload.get("content", "")),
            target,
            analyzer.resolve_entity_marker,
        )
        return jsonify({"ok": True, "target": target, **result, "stale": analyzer.status()["stale"]})

    @app.post("/api/workflows/links")
    def workflow_artifact_links():
        payload = request.get_json(silent=True) or {}
        index = ArtifactLinkIndex(workspaces.require_root())
        data = index.index()
        response = {"ok": True, "summary": data["summary"]}

        entity_id = str(payload.get("entity_id", "")).strip()
        if entity_id:
            entity = analyzer.entity(entity_id)
            response["entity"] = entity
            response["entity_used_in"] = index.entity_usage(entity)

        paper_id = str(payload.get("paper_id", "")).strip()
        if paper_id:
            response["paper_id"] = paper_id
            response["paper_used_in"] = index.paper_usage(paper_id)

        document_path = str(payload.get("document_path", "")).strip()
        if document_path:
            content = payload.get("document_content")
            if content is None:
                content = fs().read_text(document_path)["content"]
            response["document"] = index.inspect_content(document_path, str(content))
        return jsonify(response)

    monitored_workspace = {"root": None}

    def attach_workspace_job_sources():
        # Only the explicitly selected workspace's opt-in publisher snapshots.
        root = str(workspaces.root.resolve()) if workspaces.root is not None else None
        if monitored_workspace["root"] == root:
            return
        for owner in ("pypique", "hsqa_dbn", "ml_lab", "code_analyzer", "tech_documents", "reference_manager", "research_search"):
            job_monitor.detach(owner)
        monitored_workspace["root"] = root
        if root is not None:
            journal_dir = Path(root) / ".pah" / "job_monitor"
            for owner in ("pypique", "hsqa_dbn", "ml_lab", "code_analyzer", "tech_documents", "reference_manager", "research_search"):
                job_monitor.attach(WorkspaceJobReader(journal_dir, owner))

    @app.get("/api/jobs")
    def job_monitor_snapshot():
        # Only explicit module readers and PIDs returned by trusted runtimes.
        job_observer._safe(job_observer.attach_runtime_readers, runtime_registry, job_monitor)
        attach_workspace_job_sources()
        job_observer._safe(job_observer.observe_processes)
        monitor_snapshot = job_monitor.snapshot()
        if (os.environ.get("PAH_JOB_OBSERVATION_HISTORY") == "1" and
                workspaces.root is not None):
            try:
                ObservationHistory(workspaces.root).record(monitor_snapshot["observations"])
            except (OSError, ValueError, RuntimeError):
                # Observation history is optional; monitoring never breaks jobs.
                pass
            except sqlite3.Error:
                pass
        response = jsonify({"ok": True, **monitor_snapshot})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/jobs/<owner>/<job_id>/output")
    def job_monitor_output(owner: str, job_id: str):
        job_observer._safe(job_observer.attach_runtime_readers, runtime_registry, job_monitor)
        attach_workspace_job_sources()
        try:
            limit = int(request.args.get("limit", "100"))
        except (TypeError, ValueError):
            abort(400, description="limit must be an integer")
        if not 1 <= limit <= 100:
            abort(400, description="limit must be between 1 and 100")
        try:
            lines = job_monitor.outputs(owner, job_id, limit=limit)
        except KeyError:
            abort(404, description="registered job not found")
        except ValueError:
            abort(400, description="limit exceeds source capacity")
        response = jsonify({"ok": True, "owner": owner, "job_id": job_id, "output": lines})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/runtime/instance")
    def runtime_instance():
        return jsonify({"ok": True, **instance_runtime.snapshot()})

    @app.get("/api/health")
    def health():
        return jsonify({
            "ok": True,
            "service": "PAH",
            "version": "0.9.16",
            "analyzer": analyzer.status(),
            "documents": documents.status(),
            "references": references.status(),
            "full_tools": full_tools_status_with_profile(),
            "component_versions": component_versions.snapshot()["summary"],
            "orchestration": {
                "module_count": len(module_registry.all()),
                "lab_count": len(lab_registry.all()),
                "discovery_errors": module_registry.snapshot()["discovery_errors"],
                "runtime_discovery_errors": runtime_registry.snapshot(orchestration_context())["discovery_errors"],
            },
            "git": git_service.status(),
            "instance": instance_runtime.snapshot(),
        })

    instance_runtime.mark_running()
    return app
