"""Target-interpreter identity, dependency, registration and factory probes.

Factory probes use disposable project/config/home directories and local-only
policy. No server, application instance, scientific job or user workspace is
opened. These are trusted owner-code checks, not an operating-system sandbox.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .components import ECOSYSTEM
from .managed_installation_state import read_state
from .offline_provisioning import _offline_env
from .source_locations import resolve_source

# Standalone script so no PAH-root path injection masks an incorrect editable
# import. The actual installed PAH registries are used for normalization.
_PROBE = r'''
import contextlib, hashlib, importlib, importlib.metadata as md, importlib.util
import json, os, sys, traceback
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import url2pathname
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name as canonical
from packaging.version import Version
from packaging.markers import default_environment

req = json.load(sys.stdin)
key = req["key"]
source = Path(req["path"]).resolve()
scratch = Path.cwd()
result = {"key": key, "ok": False, "status": "unverified", "diagnostic": None,
          "version": None, "identity": None, "startup_verified": False}
stage = "not_installed"

def reject(status, message):
    global stage
    stage = status
    raise ValueError(message)

def distribution(name):
    matches = [d for d in md.distributions()
               if canonical(d.metadata.get("Name") or "") == canonical(name)]
    if len(matches) != 1:
        reject("not_installed" if not matches else "ambiguous_distribution",
               "Expected exactly one installed distribution: " + name)
    return matches[0]

def dependency_evidence(roots):
    packages = {}
    pending = [(raw, "") for raw in roots]
    visited = set()
    marker_env = default_environment()
    while pending:
        raw, context = pending.pop()
        requirement = Requirement(raw)
        if requirement.marker and not requirement.marker.evaluate({**marker_env, "extra": context}):
            continue
        if requirement.url:
            reject("dependency_incompatible", "Direct-reference dependency: " + requirement.name)
        try:
            d = distribution(requirement.name)
        except ValueError:
            reject("dependency_incompatible", "Missing or ambiguous dependency: " + requirement.name)
        if not requirement.specifier.contains(Version(d.version), prereleases=True):
            reject("dependency_incompatible", "Version mismatch: " + requirement.name + str(requirement.specifier))
        extras = tuple(sorted(canonical(x) for x in requirement.extras))
        if not set(extras).issubset({canonical(x) for x in d.metadata.get_all("Provides-Extra") or []}):
            reject("dependency_incompatible", "Missing selected extra: " + requirement.name)
        name = canonical(requirement.name)
        packages[name] = [d.version, sorted(d.requires or []), sorted(d.metadata.get_all("Provides-Extra") or [])]
        token = (name, extras)
        if token not in visited:
            visited.add(token)
            pending.extend((dep, ctx) for dep in d.requires or [] for ctx in ("", *extras))
    return hashlib.sha256(json.dumps(packages, sort_keys=True).encode()).hexdigest()

def owned_origin(module_name, *, load):
    if load:
        module = importlib.import_module(module_name)
        origin = getattr(module, "__file__", None)
    else:
        spec = importlib.util.find_spec(module_name)
        origin = spec.origin if spec else None
    if not origin or not Path(origin).resolve().is_relative_to(source):
        reject("source_mismatch", "Owner import does not originate from managed source: " + module_name)

def adapter_field(adapter, field):
    return adapter.get(field) if isinstance(adapter, Mapping) else getattr(adapter, field, None)

def native_factory():
    # Use the audited native process entry contracts. This exercises route /
    # callback construction without launching, binding or reloading a server.
    workspace = scratch/"workspace"
    workspace.mkdir(exist_ok=True)
    if key == "code_analyzer":
        from code_analyzer.api import CodeAnalyzer
        from code_analyzer.web.app import create_app
        if not callable(CodeAnalyzer):
            raise TypeError("Code Analyzer public facade unavailable")
        app = create_app(workspace)
    elif key == "ml_lab":
        from ml_lab.process_ui import configuration_from_environment
        from ml_lab.ui import create_app
        app = create_app(config=configuration_from_environment(os.environ))
    elif key == "pypique":
        from pique_py.visualizer import create_app
        app = create_app(initial_target=None)
    elif key == "hsqa_dbn":
        from hsqa_dbn.process_ui import settings_from_environment, prepare_config
        from hsqa_dbn.ui.shell import ModuleShell
        settings = settings_from_environment()
        settings.results_root.mkdir(parents=True, exist_ok=True)
        config = prepare_config(settings)
        shell = ModuleShell(config_path=config, project_root=settings.project_root,
                            working_root=settings.working_root, results_root=settings.results_root,
                            host="127.0.0.1")
        app = shell.server
    elif key == "tech_documents":
        from tech_documents.web.app import app
    elif key == "reference_manager":
        from reference_manager.web.config import save_config
        save_config({"library_root": ""})
        from reference_manager.web.app import create_app
        app = create_app()
    elif key == "pah":
        from pah import create_app
        app = create_app(state_dir=scratch/"host-state", instance_id="installation-probe")
        from pah.runtime import HostSurfaceRuntimeAdapter
        runtimes = app.extensions["pah_runtime_registry"]
        modules = app.extensions["pah_module_registry"]
        for owner in req["applications"]:
            adapter = runtimes.get(owner)
            if adapter is None or isinstance(adapter, HostSurfaceRuntimeAdapter):
                raise RuntimeError("Native runtime registration unavailable: " + owner)
            if modules.get(owner) is None:
                raise RuntimeError("Module registration unavailable: " + owner)
    else:
        raise RuntimeError("No declared native startup probe for " + key)
    rules = list(app.url_map.iter_rules())
    if not any(str(rule) != "/static/<path:filename>" for rule in rules):
        raise RuntimeError("Factory did not register application routes")

try:
    d = distribution(req["distribution"])
    result["version"] = str(Version(d.version))
    if result["version"] != req["version"]:
        reject("version_mismatch", "Installed distribution version differs from managed source.")
    stage = "source_mismatch"
    direct = json.loads(d.read_text("direct_url.json") or "{}")
    address = urlsplit(direct.get("url", ""))
    if (direct.get("dir_info", {}).get("editable") is not True or address.scheme != "file"
            or address.netloc not in ("", "localhost") or address.query or address.fragment
            or Path(url2pathname(address.path)).resolve() != source):
        reject("source_mismatch", "Installed distribution is not editable from the canonical managed source.")
    stage = "dependency_incompatible"
    dependencies = dependency_evidence(req["requirements"])
    stage = "registration_failed"
    expected = {tuple(pair) for pair in req["entry_points"]}
    entries = []
    for group, name in sorted(expected):
        own = [ep for ep in d.entry_points if (ep.group, ep.name) == (group, name)]
        all_entries = [ep for candidate in md.distributions() for ep in candidate.entry_points
                       if (ep.group, ep.name) == (group, name)]
        if len(own) != 1 or len(all_entries) != 1 or all_entries[0].value != own[0].value:
            reject("registration_failed", "Missing or ambiguous owner registration: " + group + ":" + name)
        entries.append(own[0])
    stage = "import_failed"
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        owned_origin(req["imports"][0], load=req["full"])
        for module in req["imports"][1:]:
            if req["full"]:
                importlib.import_module(module)
            elif importlib.util.find_spec(module) is None:
                raise ImportError("Required import unavailable: " + module)
        if req["full"]:
            stage = "registration_failed"
            from pah.runtime import RuntimeRegistry
            from pah.labs import ModuleRegistry
            for ep in entries:
                owned_origin(ep.module, load=False)
                if ep.group == "pah.runtimes":
                    adapter = RuntimeRegistry(policy_root=source).register(ep.load())
                    identity = adapter_field(adapter, "module_id") or adapter_field(adapter, "id")
                    if identity != key or not callable(adapter_field(adapter, "status")) or not (
                            callable(adapter_field(adapter, "launch")) or callable(adapter_field(adapter, "process_launch_spec"))):
                        raise ValueError("Runtime adapter identity or launch/status contract mismatch")
                elif ep.group == "pah.modules":
                    if ModuleRegistry().register(ep.load()).module_id != key:
                        raise ValueError("Module manifest identity mismatch")
            stage = "factory_failed"
            if key == "pah_shared":
                from pah_shared import static_asset, __version__
                if str(Version(__version__)) != req["version"]:
                    raise ValueError("Shared runtime version differs from installed metadata")
                from pah.shared_policy_probe import PROBE, contract_expectation
                scope = {}
                exec(PROBE, scope)
                scope["verify_runtime_policy"](contract_expectation())
                for name in req["shared_assets"]:
                    f = source / "src" / "pah_shared" / "static" / name
                    if hashlib.sha256(static_asset(name).read_bytes()).digest() != hashlib.sha256(f.read_bytes()).digest():
                        raise ValueError("Shared public asset mismatch: " + name)
            else:
                native_factory()
            result["startup_verified"] = True
    result["identity"] = {
        "distribution": canonical(req["distribution"]), "version": result["version"],
        "source": str(source), "interpreter": os.path.abspath(sys.executable),
        "prefix": str(Path(sys.prefix).resolve()), "python_version": list(sys.version_info[:3]),
        "entries": sorted([ep.group, ep.name, ep.value] for ep in entries),
        "dependency_fingerprint": dependencies,
    }
    result.update(ok=True, status="verified" if req["full"] else "identity_verified")
except Exception as exc:
    result.update(ok=False, status=stage, diagnostic=type(exc).__name__ + ": " + str(exc))
print(json.dumps(result))
'''


def _scratch_env(directory):
    root = Path(directory)
    env = _offline_env()
    for key in list(env):
        if key.upper().startswith(("HSQA_DBN_", "ML_LAB_", "PYPIQUE_", "PIQUE_", "WORKBENCH_",
                                   "RDW_", "REFERENCE_MANAGER_", "CODE_ANALYZER_")):
            env.pop(key)
    for name in ("home", "data", "config", "cache", "runtime", "workbench", "builds", "workspace"):
        (root/name).mkdir(exist_ok=True)
    env.update(HOME=str(root/"home"), USERPROFILE=str(root/"home"),
               XDG_CONFIG_HOME=str(root/"config"), XDG_DATA_HOME=str(root/"data"),
               XDG_CACHE_HOME=str(root/"cache"), PAH_MODULE_INSTANCE_ID="installation-probe",
               PAH_MODULE_RUNTIME_DIR=str(root/"runtime"), PAH_MODULE_PORT="8050",
               PAH_MODULE_HOST="127.0.0.1", ML_LAB_PROJECT_ROOT=str(root/"workspace"),
               HSQA_DBN_PROJECT_ROOT=str(root/"workspace"), HSQA_DBN_WORKING_ROOT=str(root/"workspace"),
               HSQA_DBN_RESULTS_ROOT=str(root/"workspace"/"results"),
               RDW_PROCESS_DATA_ROOT=str(root/"workbench"), RDW_PROCESS_BUILDS_ROOT=str(root/"builds"),
               REFERENCE_MANAGER_CONFIG_PATH=str(root/"config"/"reference-manager.json"),
               CODE_ANALYZER_INITIAL_REPOSITORY=str(root/"workspace"))
    return env


def _source_record_in_target(root, python, key):
    engine = Path(__file__).resolve().parents[1]
    snippet = ("import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
               "from pah.managed_environment import source_record; print(json.dumps(source_record(Path(sys.argv[2]),sys.argv[3])))")
    result = subprocess.run([str(python), "-I", "-c", snippet, str(engine), str(root), key],
                            cwd=root, env=_offline_env(), text=True, capture_output=True, check=False)
    if result.returncode:
        raise ValueError("Cannot verify current static source metadata.")
    return json.loads(result.stdout)


def probe(root, python, record, *, full=False, applications=()):
    owner = ECOSYSTEM.component(record["key"])
    requirements = [record["distribution"] + ("[" + record["extra"] + "]" if record["extra"] else "")]
    requirements.extend(ECOSYSTEM.component(d.component).package.distribution + d.constraint
                        for d in owner.dependencies if d.when_extra in (None, record["extra"]))
    request = {**record, "imports": owner.package.imports, "entry_points": owner.package.entry_points,
               "requirements": requirements, "full": full, "applications": list(applications),
               "shared_assets": list(ECOSYSTEM.required_shared_assets)}
    try:
        with tempfile.TemporaryDirectory(prefix="pah-readiness-") as scratch:
            result = subprocess.run([str(python), "-I", "-c", _PROBE], input=json.dumps(request),
                                    cwd=scratch, env=_scratch_env(scratch), capture_output=True,
                                    text=True, check=False, timeout=180)
        if result.returncode:
            raise ValueError("Target interpreter probe failed (exit " + str(result.returncode) + ").")
        row = json.loads(result.stdout)
        if row.get("key") != record["key"] or type(row.get("ok")) is not bool:
            raise ValueError("Invalid target readiness response.")
        return row
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return {"key": record["key"], "ok": False, "status": "probe_failed",
                "diagnostic": str(exc), "version": None, "identity": None, "startup_verified": False}


def verify_selected(root, python, rows):
    """Verify each owner and the final host factory in the target interpreter."""
    result, receipts = [], {}
    applications = [row["key"] for row in rows if ECOSYSTEM.component(row["key"]).role == "application"]
    # Host factory is checked after the native application factories.
    for row in sorted(rows, key=lambda r: r["key"] == "pah"):
        checked = probe(root, python, row, full=True, applications=applications)
        try:
            if _source_record_in_target(root, python, row["key"]) != row:
                checked.update(ok=False, status="source_changed", diagnostic="Source changed during verification.")
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            checked.update(ok=False, status="source_changed", diagnostic=str(exc))
        result.append(checked)
        if checked["ok"]:
            receipts[row["key"]] = {"source": row, "identity": checked["identity"],
                                    "startup_verified": checked["startup_verified"],
                                    "verified_at": datetime.now(timezone.utc).isoformat()}
    return result, receipts


def observe(root, python, keys):
    """Doctor: exact source/install identity and prior startup evidence; no server."""
    try:
        data = read_state(root)
        receipts, error = data["receipts"], None
    except (ValueError, OSError) as exc:
        receipts, error = {}, str(exc)
    statuses = {}
    for key in keys:
        source = resolve_source(root, key)
        if not source.standalone_eligible:
            statuses[key] = {"key": key, "ok": False,
                             "status": "missing_source" if source.source_kind == "missing" else "invalid_source",
                             "diagnostic": source.diagnostic}
            continue
        if not Path(python).is_file():
            statuses[key] = {"key": key, "ok": False, "status": "environment_missing",
                             "diagnostic": "Target .venv is unavailable."}
            continue
        try:
            row = _source_record_in_target(root, python, key)
            checked = probe(root, python, row)
            checked["source"] = row
            receipt = receipts.get(key)
            if checked["ok"] and (not isinstance(receipt, dict) or receipt.get("source") != row or
                    receipt.get("identity") != checked["identity"] or receipt.get("startup_verified") is not True):
                checked.update(ok=False, status="reconciliation_required",
                               diagnostic="No matching source/dependency/startup receipt; rerun managed setup.")
            elif checked["ok"]:
                checked.update(status="ready", startup_verified=True, verified_at=receipt.get("verified_at"))
            statuses[key] = checked
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            statuses[key] = {"key": key, "ok": False, "status": "source_unverified", "diagnostic": str(exc)}
    return {"components": statuses, "journal_error": error,
            "last_run": data["run"] if error is None else None}
