"""Host-only activation preparation. No browser/CLI permission or saved approval.

Trusted installation verification is a required host dependency, not a boolean
provided by a user, environment variable, or adapter. Until REL-LC-04D supplies
it the production RuntimeRegistry cannot launch staged applications.
"""
from pathlib import Path

from .component_environments import inspect_environment
from .contracts import ModuleContext
from .isolated_adapters import inspect_adapter, prepare_process_spec
from .telemetry_preflight import TELEMETRY_OWNERS, inspect_telemetry
from .runtime import RuntimeRegistryError


def prepare_verified_launch(root: Path, module_id: str, context: ModuleContext, verifier):
    if not isinstance(context, ModuleContext) or context.module_id != module_id:
        raise RuntimeRegistryError("Independent launch requires explicit matching module context")
    if not context.workspace_id or not context.workspace_project_id or not context.launch_session_id:
        raise RuntimeRegistryError("Independent launch requires workspace, project and session bindings")
    if context.project_root is None or not context.project_root.is_dir():
        raise RuntimeRegistryError("Independent launch requires an available project directory")
    if context.module_instance_id is not None:
        raise RuntimeRegistryError("Independent launch must allocate a fresh instance identity")
    if any(k in context.runtime for k in ("input_artifacts", "artifact_history")):
        raise RuntimeRegistryError("Independent artifact-bearing launches are not yet supported")
    if not callable(verifier):
        raise RuntimeRegistryError("Installed-package verifier not configured")
    try:
        observation = inspect_environment(root, module_id)
        if observation["component_id"] != module_id or observation["metadata_status"] != "observed":
            raise RuntimeRegistryError("Independent environment metadata is incomplete")
        if observation["distributions"]["project-assistant-host"]["status"] != "missing":
            raise RuntimeRegistryError("PAH Core must not be installed in the independent environment")
        # No persisted approval; verify this exact environment on each launch.
        if verifier(root, module_id, observation) is not True:
            raise RuntimeRegistryError("Installed-package verification did not approve this environment")
        status = inspect_adapter(root, module_id, context=context)
        if not status["reported_available"] or not status["reported_launchable"]:
            raise RuntimeRegistryError("Independent owner adapter is not launchable")
        if any(status[k] != observation[k] for k in ("interpreter", "prefix")):
            raise RuntimeRegistryError("Staged environment changed during adapter inspection")
        publish_jobs = module_id in TELEMETRY_OWNERS
        if publish_jobs:
            report = inspect_telemetry(root, module_id)
            if not report["producer_protocol_verified"] or report["interpreter"] != observation["interpreter"]:
                raise RuntimeRegistryError("Independent telemetry preflight failed")
        spec = prepare_process_spec(root, module_id, context=context)
        if spec["command"][0] != observation["interpreter"] or inspect_environment(root, module_id) != observation:
            raise RuntimeRegistryError("Staged environment changed during launch preparation")
        # Never allow recipes to redirect the interpreter or policy. The owner
        # recipe may provide its domain-specific project settings only.
        if any(k.startswith(("PAH_", "PYTHON", "CONDA", "LD_", "DYLD_")) or
               k in {"PATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__", "PIP_NO_INDEX", "GIT_ALLOW_PROTOCOL"}
               for k in spec.get("env", {})):
            raise RuntimeRegistryError("Independent recipe contains reserved environment settings")
        return spec, observation, publish_jobs
    except RuntimeRegistryError:
        raise
    except Exception as exc:
        raise RuntimeRegistryError(f"Independent launch preflight failed ({type(exc).__name__})") from exc
