"""Read-only application lifecycle projection for the running PAH host.

Source presence, installed readiness, registration and workspace enablement
are independent. Built-in compatibility manifests and surface adapters do not
prove that an independently managed application is installed.
"""
from pathlib import Path
import sys

from .components import ECOSYSTEM
from .lifecycle import _venv_python
from .managed_installation_state import read_state
from .managed_readiness import observe
from .source_locations import resolve_source


def application_readiness(root, keys, *, manifest_ids, native_runtime_ids=None):
    root = Path(root).resolve()
    manifests = set(manifest_ids)
    runtimes = None if native_runtime_ids is None else set(native_runtime_ids)
    keys = tuple(dict.fromkeys(keys))
    try:
        receipts = read_state(root)["receipts"]
        journal_error = None
    except (ValueError, OSError) as exc:
        receipts, journal_error = {}, str(exc)
    python = _venv_python(root)
    # Probe only owners with previous startup evidence. An absent receipt
    # already requires reconciliation and must never be inferred from a manifest.
    probe_keys = [key for key in keys if key in receipts and python.is_file()]
    checked = observe(root, python, probe_keys)["components"] if probe_keys else {}
    host_matches = Path(sys.prefix).resolve() == (root / ".venv").resolve()
    result = {}
    for key in keys:
        owner = ECOSYSTEM.component(key)
        source = resolve_source(root, key)
        observation = checked.get(key)
        installed = bool(observation and observation["ok"])
        registered = key in manifests and (runtimes is None or key in runtimes)
        if journal_error:
            status, detail = "journal_invalid", journal_error
        elif not source.standalone_eligible:
            status, detail = "source_unavailable", source.diagnostic
        elif not python.is_file():
            status, detail = "environment_missing", "PAH .venv is missing; run setup."
        elif not installed:
            status = observation["status"] if observation else "reconciliation_required"
            detail = (observation or {}).get("diagnostic") or "Run managed setup to verify this installation."
        elif not host_matches:
            status, detail = "host_environment_mismatch", "Restart PAH using the host .venv."
        elif not registered:
            status, detail = "registration_failed", "Restart PAH after setup; inspect discovery errors if registration still fails."
        else:
            status, detail = "ready", "Managed installation and host registration verified."
        result[key] = {
            "component_id": key, "label": owner.label, "source_available": source.standalone_eligible,
            "source_path": source.resolved_path, "installed": installed,
            "registered": registered, "ready": status == "ready", "status": status,
            "detail": detail, "version": (observation or {}).get("version"),
            "host_environment_matches": host_matches,
        }
    return result


def native_runtime_ids(registry):
    from .runtime import HostSurfaceRuntimeAdapter
    return {key for key in registry.module_ids()
            if not isinstance(registry.get(key), HostSurfaceRuntimeAdapter)}


def managed_application_keys():
    return tuple(c.key for c in ECOSYSTEM.components.values() if c.role == "application")
