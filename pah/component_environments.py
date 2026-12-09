"""Staged component interpreter bindings, separate from editor and workspace state.

Only explicit CLI stage/inspect operations execute a user-selected, trusted
Python interpreter. They inspect distribution metadata, not owner entry points.
Bindings are candidates: no launch, install, or legacy discovery path reads them
as active runtimes until the isolated adapter/telemetry migration is accepted.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from .components import ECOSYSTEM
from .core.file_locking import interprocess_lock
from .source_locations import validate_editable_entry_point


class ComponentEnvironmentError(ValueError):
    """Invalid staged interpreter or registry; never fall back implicitly."""


SCHEMA = "pah-component-environments@1"
APPLICATIONS = tuple(c.key for c in ECOSYSTEM.components.values() if c.role == "application")
# Metadata only. -I suppresses user site/PYTHONPATH and the working directory.
# A trusted venv is a prerequisite: Python startup may execute installed .pth
# files. This is neither a sandbox nor an integrity attestation.
_PROBE = r'''
import importlib.metadata as md
import json, re, sys

def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

wanted = {canonical(name) for name in json.loads(sys.argv[1])}
packages = {name: [] for name in wanted}
for dist in md.distributions():
    name = dist.metadata.get("Name")
    if not name or canonical(name) not in wanted:
        continue
    packages[canonical(name)].append({
        "name": name, "version": dist.version,
        "entry_points": [{"group": ep.group, "name": ep.name, "value": ep.value}
                         for ep in dist.entry_points if ep.group in ("pah.modules", "pah.runtimes")],
        "direct_url": dist.read_text("direct_url.json"),
    })
print(json.dumps({"executable": sys.executable, "prefix": sys.prefix,
                  "base_prefix": sys.base_prefix, "version": list(sys.version_info[:3]),
                  "packages": packages}))
'''


def _component(key: str):
    try:
        component = ECOSYSTEM.component(key)
    except KeyError as exc:
        raise ComponentEnvironmentError(f"Unknown component: {key}") from exc
    if component.key not in APPLICATIONS or component.package is None:
        raise ComponentEnvironmentError(f"{key}: only declared primary applications can stage an independent environment")
    return component


def registry_path(root: Path) -> Path:
    return root.resolve() / ".pah" / "component_environments.json"


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ComponentEnvironmentError(f"Duplicate registry key: {key}")
        result[key] = value
    return result


def _absolute(value) -> bool:
    return isinstance(value, str) and bool(value) and not any(ord(c) < 32 for c in value) and Path(value).is_absolute()


def _read(root: Path) -> dict:
    path = registry_path(root)
    if not path.exists() and not path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(data, dict) or set(data) != {"schema", "bindings"} or data["schema"] != SCHEMA:
            raise ComponentEnvironmentError("Unsupported component environment registry")
        bindings = data["bindings"]
        if not isinstance(bindings, dict):
            raise ComponentEnvironmentError("Invalid bindings object")
        prefixes = set()
        for key, binding in bindings.items():
            if key not in APPLICATIONS or not isinstance(binding, dict) or set(binding) != {"interpreter", "prefix"}:
                raise ComponentEnvironmentError(f"Invalid staged binding: {key}")
            if not all(_absolute(binding[field]) for field in ("interpreter", "prefix")):
                raise ComponentEnvironmentError(f"Non-absolute interpreter/prefix: {key}")
            prefix = os.path.normcase(str(Path(binding["prefix"]).resolve()))
            if prefix in prefixes:
                raise ComponentEnvironmentError("Independent bindings share an environment prefix")
            prefixes.add(prefix)
        return bindings
    except (OSError, ValueError, RuntimeError) as exc:
        raise ComponentEnvironmentError(f"Invalid component environment registry: {exc}") from exc


def _write(root: Path, bindings: dict) -> None:
    path = registry_path(root)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".component-environments-", delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            json.dump({"schema": SCHEMA, "bindings": bindings}, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def configuration(root: Path) -> dict:
    """No interpreter execution, no filesystem writes, no owner discovery."""
    bindings = _read(root)
    return {
        "schema": "pah-component-environment-configuration@1",
        "activation_enabled": False,
        "components": [{"component_id": key, "staged": bindings.get(key),
                        "runtime_mode": "legacy_unchanged", "installation_verified": False}
                       for key in APPLICATIONS],
    }


def _canonical(name: str) -> str:
    import re
    return re.sub(r"[-_.]+", "-", name).lower()


def _interpreter_path(raw: str | Path) -> Path:
    # Do NOT resolve the executable symlink: venv/bin/python typically links
    # to the system executable, but invoking the latter loses the venv prefix.
    path = Path(os.path.abspath(Path(raw).expanduser()))
    if not _absolute(str(path)) or not path.is_file() or not os.access(path, os.X_OK):
        raise ComponentEnvironmentError(f"Interpreter is not an executable file: {path}")
    return path


def _probe(root: Path, key: str, interpreter: str | Path) -> dict:
    component = _component(key)
    path = _interpreter_path(interpreter)
    owner = component.package.distribution
    shared = ECOSYSTEM.component("pah_shared").package.distribution
    host = ECOSYSTEM.component("pah").package.distribution
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON") and k not in {"VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__"}}
    env.update(PAH_LOCAL_ONLY="1", PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="file")
    try:
        result = subprocess.run([str(path), "-I", "-c", _PROBE, json.dumps([owner, shared, host])],
                                cwd=root.resolve(), env=env, text=True, encoding="utf-8",
                                capture_output=True, timeout=30, check=False)
        if result.returncode:
            raise ComponentEnvironmentError(f"Interpreter metadata probe failed (exit {result.returncode})")
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or set(data) != {"executable", "prefix", "base_prefix", "version", "packages"}:
            raise ComponentEnvironmentError("Unexpected interpreter metadata response")
        if not all(_absolute(data[field]) for field in ("executable", "prefix", "base_prefix")):
            raise ComponentEnvironmentError("Interpreter returned invalid paths")
        if os.path.normcase(os.path.abspath(data["executable"])) != os.path.normcase(str(path)):
            raise ComponentEnvironmentError("Interpreter executable does not match the requested path")
        version = data["version"]
        if not isinstance(version, list) or len(version) != 3 or any(type(x) is not int or x < 0 for x in version) or tuple(version[:2]) < (3, 10):
            raise ComponentEnvironmentError("Component environments require Python 3.10 or newer")
        prefix = Path(data["prefix"]).resolve()
        if prefix in {Path(data["base_prefix"]).resolve(), Path(sys.prefix).resolve(), (root / ".venv").resolve()}:
            raise ComponentEnvironmentError("Select an independent virtual environment, not the base or PAH host environment")
        cfg = prefix / "pyvenv.cfg"
        settings = {}
        for line in cfg.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                settings[k.strip().lower()] = v.strip().lower()
        if settings.get("include-system-site-packages") != "false":
            raise ComponentEnvironmentError("Independent environments must disable system site-packages")
        if path.parent.resolve() not in {(prefix / "bin").resolve(), (prefix / "Scripts").resolve()}:
            raise ComponentEnvironmentError("Interpreter is not located in its reported virtual environment")
        packages = data["packages"]
        if not isinstance(packages, dict) or set(packages) != {_canonical(name) for name in (owner, shared, host)}:
            raise ComponentEnvironmentError("Unexpected distribution metadata response")
    except ComponentEnvironmentError:
        raise
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        # Avoid including child output or direct_url.json credentials in reports.
        raise ComponentEnvironmentError(f"Interpreter verification failed ({type(exc).__name__})") from exc

    diagnostics = []
    observations = {}
    for name in (owner, shared, host):
        records = packages[_canonical(name)]
        if not isinstance(records, list):
            raise ComponentEnvironmentError("Invalid distribution metadata list")
        if len(records) != 1:
            observations[name] = {"status": "missing" if not records else "ambiguous", "version": None, "entry_points": []}
            continue
        record = records[0]
        if (not isinstance(record, dict) or set(record) != {"name", "version", "entry_points", "direct_url"}
                or not isinstance(record["name"], str) or _canonical(record["name"]) != _canonical(name)
                or not isinstance(record["version"], str) or not record["version"]
                or not isinstance(record["entry_points"], list)
                or any(not isinstance(ep, dict) or set(ep) != {"group", "name", "value"}
                       or not all(isinstance(v, str) for v in ep.values()) for ep in record["entry_points"])
                or (record["direct_url"] is not None and not isinstance(record["direct_url"], str))):
            raise ComponentEnvironmentError("Invalid distribution metadata record")
        status = "metadata_present"
        if name != host:
            distribution = SimpleNamespace(metadata={"Name": name}, read_text=lambda _filename, raw=record["direct_url"]: raw)
            try:
                validate_editable_entry_point(root, SimpleNamespace(dist=distribution))
            except ValueError:
                status = "editable_source_unverified"
        observations[name] = {"status": status, "version": record["version"], "entry_points": record["entry_points"]}
    owner_observation = observations[owner]
    owner_eps = owner_observation["entry_points"]
    # The six audited primary owners all declare exactly one named runtime EP.
    expected = set(component.package.entry_points) | {("pah.runtimes", component.key)}
    pairs = [(ep["group"], ep["name"]) for ep in owner_eps]
    if owner_observation["status"] != "metadata_present":
        diagnostics.append("owner_distribution_missing_ambiguous_or_editable_unverified")
    if any(pairs.count(pair) != 1 for pair in expected):
        diagnostics.append("owner_entry_points_missing_or_ambiguous")
    shared_required = any(dep.component == "pah_shared" and dep.when_extra in (None, component.package.default_extra)
                          for dep in component.dependencies)
    if shared_required and observations[shared]["status"] != "metadata_present":
        diagnostics.append("shared_distribution_missing_ambiguous_or_editable_unverified")
    return {
        "schema": "pah-component-environment-observation@1", "component_id": component.key,
        "interpreter": str(path), "prefix": str(prefix), "python_version": version,
        "distributions": observations, "metadata_status": "incomplete" if diagnostics else "observed",
        "diagnostics": diagnostics, "owner_contract": component.owner_contract,
        "shared_required_by_declared_extra": shared_required,
        "telemetry_verified": False, "dependency_compatibility_verified": False,
        "installation_verified": False, "activation_enabled": False,
    }


def inspect_environment(root: Path, key: str, interpreter: str | Path | None = None) -> dict:
    component = _component(key)
    binding = _read(root).get(component.key)
    if interpreter is None and binding is None:
        raise ComponentEnvironmentError(f"{component.key}: no staged interpreter; specify --interpreter")
    observation = _probe(root, component.key, interpreter if interpreter is not None else binding["interpreter"])
    if interpreter is None and observation["prefix"] != binding["prefix"]:
        raise ComponentEnvironmentError("Staged environment prefix changed; review and stage again")
    return observation


def stage_environment(root: Path, key: str, interpreter: str | Path, *, replace_existing: bool = True) -> dict:
    component = _component(key)
    # Explicit execution authorization is the CLI stage operation. An empty
    # venv is a valid *candidate* for future dependency installation.
    observation = _probe(root, component.key, interpreter)
    with interprocess_lock(registry_path(root).with_suffix(".lock")):
        bindings = _read(root)
        if not replace_existing and component.key in bindings:
            raise ComponentEnvironmentError("Existing staged binding preserved; clear it explicitly first")
        prefix = Path(observation["prefix"])
        if any(k != component.key and Path(b["prefix"]).resolve() == prefix for k, b in bindings.items()):
            raise ComponentEnvironmentError("Environment already staged for another application")
        bindings[component.key] = {field: observation[field] for field in ("interpreter", "prefix")}
        _write(root, bindings)
    return observation


def clear_environment(root: Path, key: str) -> dict:
    component = _component(key)
    with interprocess_lock(registry_path(root).with_suffix(".lock")):
        bindings = _read(root)
        if component.key in bindings:
            del bindings[component.key]
            _write(root, bindings)
    return configuration(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage and inspect trusted application virtual environments (not active runtimes)")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="Read staged bindings without executing interpreters")
    inspect = sub.add_parser("inspect", help="Explicitly execute a trusted interpreter's metadata probe")
    inspect.add_argument("component")
    inspect.add_argument("--interpreter", type=Path)
    stage = sub.add_parser("stage", help="Verify and save a candidate interpreter (does not activate)")
    stage.add_argument("component")
    stage.add_argument("interpreter", type=Path)
    clear = sub.add_parser("clear", help="Remove a staged mapping; never delete its environment")
    clear.add_argument("component")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            result = configuration(args.root)
        elif args.command == "inspect":
            result = inspect_environment(args.root, args.component, args.interpreter)
        elif args.command == "stage":
            result = stage_environment(args.root, args.component, args.interpreter)
        else:
            result = clear_environment(args.root, args.component)
    except (ComponentEnvironmentError, OSError) as exc:
        print(f"Component environment error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
