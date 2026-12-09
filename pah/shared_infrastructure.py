"""Read-only PAH_Shared infrastructure readiness for Tools -> Environment.

Scientific applications are separate module entries; PAH_Shared is infrastructure.
The checker reuses the local source resolver and setup's target-interpreter
probes. It never installs, downloads, imports a scientific module or edits a
workspace. Enforcement of the required dependency is a separate P1 change.
"""
from __future__ import annotations

from pathlib import Path

from . import shared_bootstrap
from .lifecycle import _venv_python
from .source_locations import source_path


def shared_infrastructure_snapshot(root: str | Path, *, python: Path | None = None) -> dict:
    """Report installed readiness and source availability independently.

    A locally available checkout is *not* proof of an installed package.
    An installed compatible wheel may be ready without a Git/source checkout.
    Probe the intended PAH venv, never an arbitrary module's Python runtime.
    """
    root = Path(root).resolve()
    result = {
        "key": "pah_shared",
        "label": "PAH_Shared",
        "role": "core_infrastructure",
        "required": True,
        "enforced_by_setup": False,  # P1 installation migration is not implemented yet.
        "status": "unavailable",
        "ready": False,
        "version": None,
        "constraints": [],
        "missing_assets": [],
        "source_available": False,
        "source_path": None,
        "source_error": None,
        "detail": None,
    }
    try:
        source = source_path(root, "pah_shared")
        result["source_path"] = str(source)
        result["source_available"] = source.is_dir() and (
            (source / "pyproject.toml").is_file() or (source / "setup.py").is_file()
        )
    except (OSError, ValueError) as exc:
        result["source_error"] = str(exc)

    interpreter = Path(python) if python is not None else _venv_python(root)
    if not interpreter.is_file():
        result.update(status="interpreter_unavailable", detail="PAH virtual environment Python is missing")
        return result

    try:
        constraints = shared_bootstrap.declared_constraints(root)
        result["constraints"] = list(constraints)
        installed = shared_bootstrap._installed_version(interpreter, root)
        result["version"] = installed
        if not installed:
            result.update(status="missing", detail="PAH_Shared is not installed in the PAH environment")
        elif not shared_bootstrap.satisfies_all(installed, constraints):
            result.update(status="incompatible", detail="Installed version does not satisfy declared requirements")
        else:
            if shared_bootstrap._graph_assets_required(installed):
                missing = shared_bootstrap._installed_missing_graph_assets(interpreter, root)
                result["missing_assets"] = list(missing)
            if result["missing_assets"]:
                result.update(status="missing_assets", detail="Required graph assets are missing from installed package")
            else:
                result.update(status="ready", ready=True, detail="Compatible installed package and required assets detected")
    except (shared_bootstrap.SharedBootstrapError, OSError, ValueError) as exc:
        result.update(status="check_failed", detail=str(exc))
    return result
