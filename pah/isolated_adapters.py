"""Explicit staged-interpreter adapter checks; never automatic runtime activation.

Owner entry points are trusted executable code. This short-lived bridge is not
an OS sandbox or a persistent adapter server. It never calls launch/shutdown,
installs packages, or exposes a browser-callable execution endpoint.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .component_environments import ComponentEnvironmentError, inspect_environment
from .components import ECOSYSTEM
from .contracts import ModuleContext, coerce_module_manifest


class IsolatedAdapterError(ValueError):
    """An explicitly requested adapter check could not be completed."""


# Process recipe compatibility gate from the six audited owner adapters. This
# is not a second source or environment registry. A new recipe shape needs
# explicit review before this bridge can prepare it.
_PROCESS_MODULES = {
    "pypique": "pique_py.process_ui",
    "hsqa_dbn": "hsqa_dbn.process_ui",
    "ml_lab": "ml_lab.process_ui",
    "code_analyzer": "code_analyzer.process_ui",
    "tech_documents": "tech_documents.process_ui",
    "reference_manager": "reference_manager.process_ui",
}

# Run with the staged interpreter, not by importing the owner into PAH. The
# request travels on stdin rather than argv (project and context may be private).
# Redirect owner stdout/stderr away from the JSON protocol. Do not relay raw
# exceptions or logs: owner diagnostics can contain private paths or tokens.
_WORKER = r'''
import contextlib, importlib.metadata as md, inspect, json, os, re, sys
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass

req = json.load(sys.stdin)

def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

def field(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, Mapping) else getattr(obj, name, default)

def mapping(value):
    if isinstance(value, Mapping):
        return dict(value)
    if callable(getattr(value, "to_dict", None)):
        return value.to_dict()
    if is_dataclass(value):
        return asdict(value)
    raise TypeError("Expected mapping")

try:
    if os.path.normcase(os.path.realpath(sys.prefix)) != os.path.normcase(req["prefix"]):
        raise ValueError("Environment prefix changed")
    if os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(req["interpreter"]):
        raise ValueError("Interpreter changed")
    dists = [d for d in md.distributions() if canonical(d.metadata.get("Name") or "") == canonical(req["distribution"])]
    if len(dists) != 1 or dists[0].version != req["version"]:
        raise ValueError("Distribution changed")
    eps = [ep for ep in dists[0].entry_points if ep.group == req["group"] and ep.name == req["component_id"]]
    if len(eps) != 1 or eps[0].value != req["entry_point"]:
        raise ValueError("Runtime entry point changed")
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        adapter = eps[0].load()
        if req["operation"] == "manifest":
            if callable(adapter) and not isinstance(adapter, Mapping):
                adapter = adapter()
            payload = mapping(adapter)
        else:
            if inspect.isclass(adapter) or (callable(adapter) and not hasattr(adapter, "status") and not isinstance(adapter, Mapping)):
                adapter = adapter()
            if inspect.isclass(adapter) or field(adapter, "module_id", field(adapter, "id")) != req["component_id"]:
                raise ValueError("Runtime adapter identity mismatch")
            method = field(adapter, "status" if req["operation"] == "status" else "process_launch_spec")
            if not callable(method):
                raise TypeError("Adapter method missing")
            payload = mapping(method(context=req["context"]))
    response = {"ok": True, "payload": payload}
    result = json.dumps(response, allow_nan=False)
except Exception as exc:
    result = json.dumps({"ok": False, "error_type": type(exc).__name__})
print(result)
'''


def _context_payload(component: str, context: ModuleContext | None) -> dict | None:
    if context is None:
        return None
    if not isinstance(context, ModuleContext):
        raise IsolatedAdapterError("Use the host ModuleContext contract")
    if context.module_id not in (None, component):
        raise IsolatedAdapterError("Context and adapter component disagree")
    # pyPIQUE's recipe can materialize feature-dataset inputs. Other owners may
    # prepare handoffs too. These checks are not a transfer/launch operation.
    if any(key in context.runtime for key in ("input_artifacts", "artifact_history")):
        raise IsolatedAdapterError("Artifact-bearing contexts require the later handoff activation contract")
    payload = context.to_dict()
    try:
        json.dumps(payload, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise IsolatedAdapterError("ModuleContext is not JSON serializable") from exc
    return payload


def _execute(root: Path, key: str, operation: str, context: ModuleContext | None) -> tuple[dict, dict]:
    try:
        component = ECOSYSTEM.component(key)
    except KeyError as exc:
        raise IsolatedAdapterError("Unknown component") from exc
    if component.key not in _PROCESS_MODULES:
        raise IsolatedAdapterError("No audited independent runtime adapter for this component")
    group = "pah.modules" if operation == "manifest" else "pah.runtimes"
    if (group, component.key) not in component.package.entry_points:
        raise IsolatedAdapterError(f"No audited {group} declaration for {component.key}")
    payload = _context_payload(component.key, context)
    try:
        observation = inspect_environment(root, component.key)
    except ComponentEnvironmentError as exc:
        raise IsolatedAdapterError(str(exc)) from exc
    if observation["metadata_status"] != "observed":
        raise IsolatedAdapterError("Staged environment metadata is incomplete: " + ", ".join(observation["diagnostics"]))
    owner = observation["distributions"][component.package.distribution]
    entry, = [ep for ep in owner["entry_points"] if ep["group"] == group and ep["name"] == component.key]
    request = {"operation": operation, "component_id": component.key,
               "distribution": component.package.distribution, "version": owner["version"],
               "entry_point": entry["value"], "group": group, "interpreter": observation["interpreter"],
               "prefix": observation["prefix"], "context": payload}
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")
           and not k.startswith("PAH_MODULE_")
           and k not in {"VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__", "PAH_WORKSPACE_ID",
                         "PAH_HOST_PROJECT_ID", "PAH_WORKSPACE_PROJECT_ID", "PAH_LAUNCH_SESSION_ID",
                         "PAH_HOST_INSTANCE_ID", "PAH_JOB_MONITOR_DIR"}}
    env.update(PAH_LOCAL_ONLY="1", PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="file")
    # Owner code is trusted, not sandboxed. No host source/PYTHONPATH injection.
    try:
        # No implicit project rooted at PAH's source checkout. The disposable
        # cwd contains any incidental relative-path output from trusted code.
        # Absolute project paths are still passed unchanged in the context.
        with tempfile.TemporaryDirectory(prefix="pah-adapter-check-") as scratch:
            result = subprocess.run([observation["interpreter"], "-I", "-c", _WORKER],
                                    input=json.dumps(request, allow_nan=False), cwd=scratch, env=env,
                                    text=True, encoding="utf-8", capture_output=True, timeout=30, check=False)
        if result.returncode:
            raise IsolatedAdapterError(f"Adapter process failed (exit {result.returncode})")
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or type(response.get("ok")) is not bool:
            raise IsolatedAdapterError("Invalid adapter protocol response")
        if not response["ok"]:
            error = response.get("error_type")
            if not isinstance(error, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", error):
                error = "UnknownError"
            raise IsolatedAdapterError(f"Owner adapter {operation} failed ({error})")
        value = response.get("payload")
        if not isinstance(value, dict):
            raise IsolatedAdapterError("Adapter payload must be a JSON object")
    except IsolatedAdapterError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise IsolatedAdapterError(f"Adapter process/protocol failed ({type(exc).__name__})") from exc
    return observation, value


def inspect_adapter(root: Path, key: str, *, context: ModuleContext | None = None) -> dict:
    """Explicit status observation in a fresh owner adapter process.

    Not a live instance observation: the fresh adapter's running/URL fields
    must never be interpreted as host-managed process state.
    """
    observation, value = _execute(root, key, "status", context)
    if value.get("module_id") != observation["component_id"]:
        raise IsolatedAdapterError("Status component identity mismatch")
    if any(type(value.get(name)) is not bool for name in ("available", "launchable")):
        raise IsolatedAdapterError("Adapter availability fields must be booleans")
    return {"schema": "pah-isolated-adapter-observation@1", "component_id": observation["component_id"],
            "interpreter": observation["interpreter"], "prefix": observation["prefix"],
            "reported_available": value["available"], "reported_launchable": value["launchable"],
            "live_instance_observed": False, "activation_enabled": False,
            "installation_verified": False, "telemetry_verified": False}


def inspect_manifest(root: Path, key: str) -> dict:
    """Observe a declared module manifest without registering it in PAH."""
    observation, value = _execute(root, key, "manifest", None)
    try:
        manifest = coerce_module_manifest(value)
    except (TypeError, ValueError) as exc:
        raise IsolatedAdapterError("Invalid owner module manifest") from exc
    if manifest.module_id != observation["component_id"]:
        raise IsolatedAdapterError("Manifest component identity mismatch")
    return {"schema": "pah-isolated-manifest-observation@1", "component_id": observation["component_id"],
            "interpreter": observation["interpreter"], "manifest": manifest.to_dict(),
            "activation_enabled": False, "installation_verified": False}


def prepare_process_spec(root: Path, key: str, *, context: ModuleContext | None = None) -> dict:
    """Execute the trusted owner's recipe method; validate but never launch it."""
    observation, value = _execute(root, key, "recipe", context)
    expected = [observation["interpreter"], "-m", _PROCESS_MODULES[observation["component_id"]]]
    if set(value) - {"command", "cwd", "env", "requested_port", "ui_path"} or value.get("command") != expected:
        raise IsolatedAdapterError("Recipe differs from the audited interpreter/process module contract")
    env = value.get("env", {})
    if not isinstance(env, dict) or any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k)
                                      or not isinstance(v, str) or "\x00" in v for k, v in env.items()):
        raise IsolatedAdapterError("Invalid recipe environment mapping")
    if any(k.startswith(("PYTHON", "PAH_MODULE_")) or k in {"PAH_WORKSPACE_ID", "PAH_HOST_PROJECT_ID", "PAH_WORKSPACE_PROJECT_ID", "PAH_LAUNCH_SESSION_ID", "PAH_HOST_INSTANCE_ID", "PAH_JOB_MONITOR_DIR"} for k in env):
        raise IsolatedAdapterError("Recipe attempts to set reserved interpreter or host context variables")
    if "cwd" in value and (not isinstance(value["cwd"], str) or not Path(value["cwd"]).is_absolute() or not Path(value["cwd"]).is_dir()):
        raise IsolatedAdapterError("Recipe working directory must be an existing absolute directory")
    if type(value.get("requested_port")) is not int or value["requested_port"] != 0 or value.get("ui_path") != "/":
        raise IsolatedAdapterError("Recipe must request a host-assigned port and the audited root UI path")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Explicitly execute a trusted staged owner adapter (no activation or launch)")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("operation", choices=("status", "manifest", "check-recipe"))
    parser.add_argument("component")
    parser.add_argument("--project-root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.project_root is not None and not args.project_root.is_dir():
            raise IsolatedAdapterError("Select an existing project directory")
        context = ModuleContext(project_root=args.project_root) if args.project_root is not None else None
        if args.operation == "manifest":
            if context is not None:
                raise IsolatedAdapterError("Manifest inspection does not accept project context")
            result = inspect_manifest(args.root, args.component)
        elif args.operation == "status":
            result = inspect_adapter(args.root, args.component, context=context)
        else:
            spec = prepare_process_spec(args.root, args.component, context=context)
            # Do not expose recipe environment values or context on stdout.
            result = {"schema": "pah-isolated-recipe-check@1", "component_id": ECOSYSTEM.component(args.component).key,
                      "command": spec["command"], "recipe_validated": True,
                      "environment_keys": sorted(spec.get("env", {})), "launched": False,
                      "activation_enabled": False, "telemetry_verified": False,
                      "installation_verified": False}
    except IsolatedAdapterError as exc:
        print(f"Isolated adapter check failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
