"""Resolve and reconcile one selected set of trusted local editable owners.

Runs inside the prepared target interpreter, so markers, build tools and
installed metadata refer to the environment that is actually modified.
No separate per-application pip transactions and no guessed dependency URLs.
"""
from __future__ import annotations

from importlib import metadata
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .components import ECOSYSTEM
from .external_policy import require_external
from .offline_provisioning import _offline_env
from .offline_source_builds import project_metadata, source_revision, verify_local_requirements
from .source_locations import require_source


class ManagedEnvironmentError(RuntimeError):
    pass


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def package_fingerprint(path, import_name):
    """Fingerprint owner code/assets, not unrelated research or user data."""
    candidates = [path / import_name, path / "src" / import_name]
    package = next((p for p in candidates if p.is_dir()), None)
    if package is None:
        raise ManagedEnvironmentError(f"Owner package directory missing: {import_name}")
    entries = []
    for parent, dirs, files in os.walk(package, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in {"__pycache__", ".pytest_cache", ".git"}
                       and not d.endswith(".egg-info"))
        for name in sorted(files):
            if name.endswith((".pyc", ".pyo")):
                continue
            file = Path(parent) / name
            if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(path):
                raise ManagedEnvironmentError(f"Nonregular owner package file: {file}")
            entries.append([file.relative_to(path).as_posix(), _digest(file)])
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()

def source_record(root, key):
    """Bind editable metadata to current local source and Git revision."""
    path = require_source(root, key)
    from packaging.version import Version
    from packaging.utils import canonicalize_name as canonical
    owner = ECOSYSTEM.component(key)
    project, build = project_metadata(path)
    if canonical(project["name"]) != canonical(owner.package.distribution):
        raise ManagedEnvironmentError(f"{key}: managed distribution identity mismatch.")
    try:
        version = str(Version(project["version"]))
    except (KeyError, ValueError) as exc:
        raise ManagedEnvironmentError(f"{key}: static source version is required.") from exc
    extra = owner.package.default_extra
    if extra and canonical(extra) not in {canonical(x) for x in project.get("optional-dependencies", {})}:
        raise ManagedEnvironmentError(f"{key}: source does not declare the required {extra!r} extra.")
    return {"key": key, "path": str(path), "distribution": owner.package.distribution,
            "version": version, "extra": extra, "revision": source_revision(path),
            "metadata_sha256": _digest(path/"pyproject.toml"),
            "package_fingerprint": package_fingerprint(path, owner.package.imports[0])}


def records(root, keys):
    return [source_record(root, key) for key in keys]


def _requirements(rows):
    """Installed dependency roots, including manifest-level integration edges."""
    roots = []
    for row in rows:
        roots.append(row["distribution"] + ("[" + row["extra"] + "]" if row["extra"] else ""))
        owner = ECOSYSTEM.component(row["key"])
        for edge in owner.dependencies:
            if edge.when_extra in (None, row["extra"]):
                roots.append(ECOSYSTEM.component(edge.component).package.distribution + edge.constraint)
    return list(dict.fromkeys(roots))


def preflight(root, rows, *, offline):
    """Validate prospective owner versions/extras before any owner pip mutation.

    For local-only execution substitute selected source metadata for currently
    installed owner versions, then walk the actual installed third-party closure.
    Online execution lets pip resolve third-party dependencies together, but never
    substitutes an index distribution for an undeclared managed owner.
    """
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name as canonical
    from packaging.version import Version
    from packaging.markers import default_environment

    selected, build_requires, installed = {}, [], {}
    managed = {canonical(c.package.distribution) for c in ECOSYSTEM.components.values() if c.package}
    for row in rows:
        p, build = project_metadata(Path(row["path"]))
        selected[canonical(row["distribution"])] = (row, p)
        build_requires.extend(build["requires"])
    # Build tooling must already exist. Owner code is never run to infer its
    # identity or missing build dependencies.
    verify_local_requirements(Path(sys.executable), list(dict.fromkeys(["pip", *build_requires])), cwd=root)
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            installed.setdefault(canonical(name), []).append(dist)
    markers = default_environment()
    visited = set()
    def walk(raw, extra_context="", parent="installation"):
        req = Requirement(raw)
        if req.marker and not req.marker.evaluate({**markers, "extra": extra_context}):
            return
        if req.url is not None:
            raise ManagedEnvironmentError(f"{parent}: direct-reference dependency refused: {req.name}")
        name = canonical(req.name)
        extras = tuple(sorted(canonical(x) for x in req.extras))
        if name in selected:
            row, project = selected[name]
            if not req.specifier.contains(Version(row["version"]), prereleases=True):
                raise ManagedEnvironmentError(f"{parent}: managed source {req.name} {row['version']} does not satisfy {req.specifier}.")
            optional = {canonical(k): v for k, v in project.get("optional-dependencies", {}).items()}
            if not set(extras).issubset(optional):
                raise ManagedEnvironmentError(f"{parent}: requested extra not declared by {req.name}.")
            token = (name, extras)
            if token in visited:
                return
            visited.add(token)
            for dep in project.get("dependencies", []):
                walk(dep, parent=req.name)
            for extra in extras:
                for dep in optional[extra]:
                    walk(dep, extra, req.name)
        elif name in managed:
            raise ManagedEnvironmentError(f"{parent}: managed dependency {req.name} is not in the selected source closure; update the release declaration/selection.")
        elif offline:
            matches = installed.get(name, [])
            if len(matches) != 1 or not req.specifier.contains(Version(matches[0].version), prereleases=True):
                raise ManagedEnvironmentError(f"{parent}: local dependency {req.name}{req.specifier} unavailable or incompatible; prepare the environment or enable authorized dependency acquisition.")
            d = matches[0]
            if not set(extras).issubset({canonical(x) for x in d.metadata.get_all("Provides-Extra") or []}):
                raise ManagedEnvironmentError(f"{parent}: installed {req.name} does not provide requested extras.")
            token = (name, extras)
            if token in visited:
                return
            visited.add(token)
            for dep in d.requires or []:
                for context in ("", *extras):
                    walk(dep, context, req.name)
    for raw in _requirements(rows):
        walk(raw)
    shared = next((row for row in rows if row["key"] == "pah_shared"), None)
    if shared is None:
        raise ManagedEnvironmentError("Required PAH_Shared not selected.")
    from .shared_bootstrap import _source_missing_graph_assets
    missing = _source_missing_graph_assets(Path(shared["path"]), ECOSYSTEM.required_shared_assets)
    if missing or not (Path(shared["path"])/"src/pah_shared/runtime_policy.py").is_file():
        raise ManagedEnvironmentError("PAH_Shared source is missing required public assets/runtime policy: " +
                                      ", ".join(missing or ["runtime_policy.py"]))
    return _requirements(rows)


def _pip_environment(offline):
    env = _offline_env()
    env.update(PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1", PIP_NO_CACHE_DIR="1")
    if not offline:
        env.pop("PAH_LOCAL_ONLY", None)
        env.pop("PIP_NO_INDEX", None)
    return env


def reconcile(root, keys, *, offline):
    """One dependency-consistent installation in the selected interpreter.

    Pip is not transactional at the filesystem level. The host journal is
    invalidated before invocation; failures leave the environment for a complete
    reconciliation on retry, never report a partial installation as ready.
    """
    root = Path(root).resolve()
    before = records(root, keys)
    requirements = preflight(root, before, offline=offline)
    if not offline:
        require_external(root, "dependency_download")
    # Offline mode verifies the entire prospective dependency closure above,
    # then installs only the selected local sources; no resolver URLs or indexes.
    command = [sys.executable, "-I", "-m", "pip", "--disable-pip-version-check",
               "--no-input", "--no-cache-dir", "install", "--no-build-isolation"]
    if offline:
        command += ["--no-index", "--no-deps"]
    # Passing every owner to a single resolver prevents pip from independently
    # upgrading a previously installed Shared or other owner to satisfy one app.
    for row in before:
        command.extend(["-e", row["path"] + ("[" + row["extra"] + "]" if row["extra"] else "")])
    if records(root, keys) != before:
        raise ManagedEnvironmentError("Selected sources changed during dependency preflight.")
    env = _pip_environment(offline)
    print("Reconciling selected local editable distributions together:", ", ".join(keys), flush=True)
    subprocess.run(command, cwd=root, env=env, check=True)
    if records(root, keys) != before:
        raise ManagedEnvironmentError("Managed source changed during package reconciliation; rerun setup.")
    verify_local_requirements(Path(sys.executable), requirements, cwd=root)
    subprocess.run([sys.executable, "-I", "-m", "pip", "--disable-pip-version-check", "check"],
                   cwd=root, env=_pip_environment(True), check=True)
    return before


def run_in_target(root, python, keys, *, offline):
    """Use the target's prepared build/packaging tools even on a bare system Python."""
    root = Path(root).resolve()
    engine = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="pah-env-result-") as directory:
        output = Path(directory)/"sources.json"
        snippet = ("import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                   "from pah.managed_environment import reconcile; "
                   "result=reconcile(Path(sys.argv[2]),json.loads(sys.argv[3]),offline=sys.argv[4]=='1'); "
                   "Path(sys.argv[5]).write_text(json.dumps(result),encoding='utf-8')")
        command = [str(python), "-I", "-c", snippet, str(engine), str(root),
                   json.dumps(list(keys)), "1" if offline else "0", str(output)]
        result = subprocess.run(command, cwd=root, env=_pip_environment(offline), check=False)
        if result.returncode or not output.is_file():
            raise ManagedEnvironmentError("Selected package reconciliation failed; inspect the preceding local diagnostics.")
        return json.loads(output.read_text(encoding="utf-8"))
