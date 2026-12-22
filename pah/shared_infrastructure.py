"""Read-only PAH_Shared infrastructure readiness for Tools -> Environment.

Scientific applications are separate module entries; PAH_Shared is infrastructure.
The checker reuses the local source resolver and setup's target-interpreter
probes. It never installs, downloads, imports a scientific module or edits a
workspace. Setup now enforces public graph accessibility and, when a valid
source is available, graph-asset byte parity.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from . import shared_bootstrap
from .components import ECOSYSTEM
from .lifecycle import _venv_python
from .source_locations import resolve_source


def _unavailable_public_graph_assets(python: Path, root: Path) -> tuple[str, ...]:
    """Probe the graph pair through the same public accessor as the HTTP route.

    A stale 0.4.0 wheel may contain both files but reject their public names.
    Keep this UI readiness check separate from P1 setup enforcement.
    """
    names = ECOSYSTEM.required_shared_assets
    snippet = """import json
from pah_shared import static_asset
missing = []
for name in %r:
    try:
        if not static_asset(name).read_bytes():
            missing.append(name)
    except (OSError, ValueError):
        missing.append(name)
print(json.dumps(missing))
""" % (names,)
    result = subprocess.run([str(python), "-c", snippet], cwd=root,
                            capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise shared_bootstrap.SharedBootstrapError("Cannot inspect PAH_Shared public graph assets in PAH environment")
    try:
        missing = json.loads(result.stdout)
        if not isinstance(missing, list) or any(name not in names for name in missing):
            raise ValueError("invalid public asset probe")
    except (ValueError, TypeError) as exc:
        raise shared_bootstrap.SharedBootstrapError("Invalid PAH_Shared public graph asset probe output") from exc
    return tuple(missing)


def shared_infrastructure_snapshot(root: str | Path, *, python: Path | None = None, source_paths=None) -> dict:
    """Report installed readiness and source availability independently.

    A locally available checkout is *not* proof of an installed package.
    Managed host readiness requires the canonical source and matching editable runtime.
    Probe the intended PAH venv, never an arbitrary module's Python runtime.
    """
    root = Path(root).resolve()
    declaration = ECOSYSTEM.component("pah_shared")
    result = {
        "key": declaration.key,
        "label": declaration.label,
        "role": "core_infrastructure",
        "required": declaration.required_in_all_profiles,
        "enforced_by_setup": True,
        "status": "unavailable",
        "ready": False,
        "version": None,
        "constraints": [],
        "missing_assets": [],
        "source_available": False,
        "source_version": None,
        "source_path": None,
        "source_error": None,
        "detail": None,
    }
    observation = resolve_source(root, "pah_shared")
    result["source_observation"] = observation.to_dict()
    result["source_path"] = observation.resolved_path
    result["source_available"] = observation.standalone_eligible
    if not observation.standalone_eligible:
        result["source_error"] = observation.diagnostic

    interpreter = Path(python) if python is not None else _venv_python(root)
    result["interpreter"] = str(interpreter)
    if not interpreter.is_file():
        result.update(status="interpreter_unavailable", detail="PAH virtual environment Python is missing")
        return result

    try:
        if observation.standalone_eligible:
            result["source_version"] = shared_bootstrap._source_version(Path(observation.resolved_path))
        # Match the managed installer's selected dependency closure. Scanning
        # requirements.txt and every checkout also includes inactive extras,
        # development requirements and unselected applications.
        if source_paths is None:
            from .managed_lifecycle import selected_scope
            source_paths = {}
            for key in selected_scope(root)["component_order"]:
                if key == "pah":
                    continue
                source = resolve_source(root, key)
                if source.standalone_eligible:
                    source_paths[key] = Path(source.resolved_path)
        selected = {"pah", *source_paths}
        constraints = tuple(dict.fromkeys((
            *shared_bootstrap.declared_constraints(root, source_paths=source_paths),
            *(d.constraint for key in sorted(selected) for d in ECOSYSTEM.component(key).dependencies
              if d.component == "pah_shared" and d.when_extra in (None, ECOSYSTEM.component(key).package.default_extra))
        )))
        result["constraints"] = list(constraints)
        installed = shared_bootstrap._installed_version(interpreter, root)
        result["version"] = installed
        if not observation.standalone_eligible:
            result.update(status="source_missing", detail="Run setup to acquire the required managed PAH_Shared source.")
        elif not installed:
            result.update(status="missing", detail="PAH_Shared is not installed in the PAH environment")
        elif not shared_bootstrap.satisfies_all(installed, constraints):
            result.update(status="incompatible", detail=(
                f"Installed {installed} does not satisfy selected requirements: " + ", ".join(constraints)))
        elif installed != result["source_version"]:
            result.update(status="source_mismatch", detail="Installed version differs from managed source; reconcile installation.")
        elif (problem := shared_bootstrap.installed_source_error(interpreter, root, Path(observation.resolved_path), installed)):
            result.update(status="source_mismatch", detail=problem)
        else:
            if shared_bootstrap._graph_assets_required(installed):
                missing = shared_bootstrap._installed_missing_graph_assets(interpreter, root, ECOSYSTEM.required_shared_assets)
                public_missing = _unavailable_public_graph_assets(interpreter, root)
                result["missing_assets"] = list(dict.fromkeys((*missing, *public_missing)))
            if result["missing_assets"]:
                result.update(status="missing_assets", detail="Required shared graph assets or runtime policy capability are missing, stale or unavailable")
            elif python is None and Path(sys.prefix).resolve() != (root / ".venv").resolve():
                result.update(status="host_environment_mismatch",
                              detail="PAH is running outside its managed .venv; restart using .venv Python.")
            else:
                result.update(status="ready", ready=True, detail="Compatible installed package, graph assets and runtime policy capability detected")
    except (shared_bootstrap.SharedBootstrapError, OSError, ValueError) as exc:
        result.update(status="check_failed", detail=str(exc))
    return result
