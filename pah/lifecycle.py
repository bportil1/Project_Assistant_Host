"""Unified setup, update, asset provisioning, and readiness diagnostics for PAH."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Iterable, Sequence
import urllib.error
import urllib.request

from .shared_bootstrap import (
    SharedBootstrapError, _source_version, _installed_version,
    _installed_missing_graph_assets, _graph_assets_required, _sources,
    bootstrap_pah_shared, declared_constraints, satisfies_all,
)

from .source_locations import (source_path, resolved_python_component, resolved_git_component,
                               resolve_source, require_source, SourceLocationError)
from .source_classification import SourceObservation
from .installation_profiles import ProfileError, plan_installation
from .source_clone import clone_missing_sources, CloneError

from .components import (
    BROWSER_ASSETS,
    ECOSYSTEM,
    GIT_COMPONENTS,
    PYTHON_COMPONENTS,
    SYSTEM_TOOLS,
    BrowserAsset,
    GitComponent,
    PythonComponent,
)

MIN_PYTHON = (3, 10)
ROOT = Path(__file__).resolve().parents[1]


class LifecycleError(RuntimeError):
    pass


def _run(
    args: Iterable[str | os.PathLike[str]],
    *,
    cwd: Path,
    check: bool = True,
    capture: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [str(value) for value in args]
    # Legacy editable mode is intentionally dependency-preserving when offline.
    # A no-index flag alone does not prevent direct-reference acquisition.
    from .offline_source_builds import offline_requested, legacy_editable_preflight, verify_local_requirements
    if offline_requested() and cmd[1:4] == ["-m", "pip", "install"]:
        from .offline_provisioning import _offline_env
        if "-e" not in cmd or cmd.index("-e") != len(cmd) - 2:
            raise LifecycleError("Offline legacy setup cannot acquire build tools or dependencies; prepare them locally or use offline_provisioning.")
        flags = cmd[4:-2]
        if any(flag not in {"--no-index", "--no-deps", "--no-build-isolation"} for flag in flags):
            raise LifecycleError("Unsupported offline legacy pip arguments")
        try:
            requirement, local_spec = legacy_editable_preflight(cmd[0], cmd[-1], cwd=cwd)
            result = subprocess.run([cmd[0], "-I", "-m", "pip", "--disable-pip-version-check", "--no-input",
                "--no-cache-dir", "install", "--no-index", "--no-deps", "--no-build-isolation", "-e", local_spec],
                cwd=cwd, check=check, text=True, capture_output=capture, env=_offline_env())
            if result.returncode == 0:
                verify_local_requirements(cmd[0], [requirement], cwd=cwd)
            return result
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise LifecycleError(f"Offline editable installation incomplete: {exc}") from exc
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=check,
        text=True,
        capture_output=capture,
        env=env,
    )


def _python_ok() -> bool:
    return sys.version_info >= MIN_PYTHON


def _venv_python(root: Path) -> Path:
    if os.name == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def _installable(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() or (path / "setup.py").is_file()


def _component_present(root: Path, component: PythonComponent) -> bool:
    return resolve_source(root, component.key).standalone_eligible


def _asset_path(root: Path, asset: BrowserAsset, relative: str, *, selection: SetupSelection | None = None) -> Path:
    """Resolve a browser asset against its actual standalone source location."""
    if asset.key.startswith("workbench_"):
        prefix = "../Research_Document_Workbench/"
        if relative.startswith(prefix):
            owner = (_recheck_source(root, selection, "tech_documents") if selection is not None
                     else require_source(root, "tech_documents"))
            path = owner / relative[len(prefix):]
        else:
            raise LifecycleError(f"Unexpected Workbench asset path: {relative}")
    else:
        owner, path = root.resolve(), root / relative
    if not path.resolve().is_relative_to(owner.resolve()):
        raise LifecycleError(f"Asset path escapes its source owner: {relative}")
    return path


def _asset_present(root: Path, asset: BrowserAsset, *, selection: SetupSelection | None = None) -> bool:
    return all(_asset_path(root, asset, marker, selection=selection).is_file() for marker in asset.markers)


def _submodule_state(root: Path) -> dict[str, str]:
    if not (root / ".git").exists() or not (root / ".gitmodules").is_file() or shutil.which("git") is None:
        return {}
    result = _run(["git", "submodule", "status", "--recursive"], cwd=root, check=False, capture=True)
    if result.returncode != 0:
        return {}
    states: dict[str, str] = {}
    for raw in result.stdout.splitlines():
        if not raw.strip():
            continue
        prefix = raw[0]
        body = raw[1:].strip() if prefix in "-+ U" else raw.strip()
        parts = body.split()
        if len(parts) < 2:
            continue
        path = parts[1]
        states[path] = {
            "-": "uninitialized",
            "+": "different_commit",
            "U": "conflict",
            " ": "recorded_commit",
        }.get(prefix, "recorded_commit")
    return states


def ensure_submodules(root: Path) -> None:
    """Legacy API: intentionally does not mutate embedded module checkouts.

    The authoritative module sources are sibling repositories. This guard
    prevents older setup call paths from resetting dirty module worktrees.
    """
    print("\n== Module sources ==")
    print("PAH embedded submodules are not synchronized; standalone repositories own source.")


@dataclass(frozen=True)
class SetupSelection:
    """One preflight observation set; not a lock or an installed-state claim."""
    profile: str | None
    order: tuple[str, ...]
    observations: tuple[SourceObservation, ...]

    @property
    def paths(self) -> dict[str, Path]:
        return {o.component_id: Path(o.resolved_path) for o in self.observations
                if o.standalone_eligible and o.resolved_path is not None}


def _setup_plan(profile: str | None, components: Sequence[str]) -> dict:
    if profile is None and components:
        raise LifecycleError("--component requires --profile custom")
    try:
        plan = plan_installation(profile or "full", components=components)
    except ProfileError as exc:
        raise LifecycleError(str(exc)) from exc
    if profile is not None and plan["declaration_status"] == "blocked":
        raise LifecycleError("Installation profile has unresolved owner contracts: " + "; ".join(
            f"{d['component_id']}: {d['message']}" for d in plan["diagnostics"] if d["severity"] == "blocker"))
    return plan


def preflight_standalone_sources(root: Path, *, profile: str | None = None,
                                 components: Sequence[str] = (),
                                 allow_missing: bool = False) -> SetupSelection:
    """Validate all selected sources before creating an environment or invoking pip.

    Explicit profiles are strict. Legacy no-profile setup considers available
    applications, skips missing optional sources and permits diagnostic Core
    installation without Shared; it cannot claim complete installation then.
    """
    plan = _setup_plan(profile, components)
    order = tuple(plan["component_order"])
    observations = tuple(resolve_source(root, key) for key in order)
    errors = []
    for observation in observations:
        key = observation.component_id
        if observation.standalone_eligible:
            continue
        missing_allowed = (observation.source_kind == "missing" and key != "pah"
                           and (allow_missing or (profile is None and observation.origin == "default")))
        if not missing_allowed:
            errors.append(f"{key}: {observation.status} ({observation.origin}): {observation.diagnostic}")
    if errors:
        raise LifecycleError("Invalid standalone source location(s):\n  - " + "\n  - ".join(errors))
    return SetupSelection(profile, order, observations)


def _recheck_source(root: Path, selection: SetupSelection, key: str) -> Path:
    try:
        path = require_source(root, key)
    except SourceLocationError as exc:
        raise LifecycleError(str(exc)) from exc
    if selection.paths.get(key) != path:
        raise LifecycleError(f"{key}: selected source changed after preflight; retry setup.")
    return path


def _selected_component(root: Path, original: PythonComponent, path: Path) -> PythonComponent:
    # Preserve the original host '.' spec; pass absolute validated paths for apps.
    spec = "." if original.key == "pah" else str(path)
    extra = ECOSYSTEM.component(original.key).package.default_extra
    return replace(original, path=str(path), install_spec=spec + (f"[{extra}]" if extra else ""))


def ensure_venv(root: Path, *, python_executable: str = sys.executable) -> Path:
    python = _venv_python(root)
    if python.is_file():
        print(f"\n== Python environment ==\nUsing existing {python.relative_to(root)}")
        return python
    print("\n== Python environment ==")
    print("Creating .venv")
    _run([python_executable, "-m", "venv", ".venv"], cwd=root)
    if not python.is_file():
        raise LifecycleError("Virtual environment creation completed but its Python executable is missing.")
    return python


def _editable_install_command(python: Path, spec: str) -> list[str | Path]:
    """Install local checked-out sources using build tools in PAH's venv.

    PEP 517/660 build isolation creates a temporary environment and asks pip
    to obtain the build-system requirements again.  That fails with
    PIP_NO_INDEX=1 even if PAH's own venv already has the required setuptools,
    wheel and other build backends.  All editable installs managed by PAH
    intentionally reuse its prepared venv, whether online or offline.

    This does NOT skip Python package dependencies, relax version constraints,
    or install sources from PAH's embedded modules directory.
    """
    return [python, "-m", "pip", "install", "--no-build-isolation", "-e", spec]


def preserve_legacy_code_analyzer_shadow(root: Path) -> Path | None:
    """Retire an obsolete host-root ``code_analyzer`` namespace safely.

    An old PAH integration once committed provider files beneath
    ``PAH/code_analyzer``.  Removing those files from Git does not remove a
    directory containing local/untracked content.  Such a directory can then
    shadow the standalone Code Analyzer distribution in editable installs.

    Never remove user files: relocate the *whole* legacy directory to a unique
    sibling recovery folder, and refuse to touch symlinks, nested Git checkouts,
    or host-owned tracked source.  Do not edit anything in PAH/modules/.
    """
    root = root.resolve()
    shadow = root / "code_analyzer"
    if not shadow.exists() and not shadow.is_symlink():
        return None
    if shadow.is_symlink() or not shadow.is_dir():
        raise LifecycleError(
            f"Unexpected legacy Code Analyzer import path: {shadow}; "
            "refusing to follow a symlink or relocate a non-directory."
        )
    if (shadow / ".git").exists() or (shadow / ".git").is_symlink():
        raise LifecycleError(
            f"Legacy Code Analyzer path is a Git checkout: {shadow}; "
            "refusing automatic relocation."
        )
    if (root / ".git").exists() and shutil.which("git"):
        result = _run(
            ["git", "ls-files", "--cached", "--full-name", "-z", "--", "code_analyzer"],
            cwd=root, check=False, capture=True,
        )
        if result.returncode != 0:
            raise LifecycleError(
                "Cannot verify whether PAH/code_analyzer contains tracked files; "
                "refusing to relocate it."
            )
        # A freshly applied `git apply` patch may delete the old tracked files
        # from the worktree without staging their removal in Git's index yet.
        # Only *present* tracked files must prevent relocation; deleted index
        # entries are not source files to move or overwrite.
        present_tracked = [
            relative for relative in result.stdout.split("\0") if relative
            and ((root / relative).exists() or (root / relative).is_symlink())
        ]
        if present_tracked:
            raise LifecycleError(
                "PAH/code_analyzer still contains host-tracked source files "
                f"({', '.join(present_tracked[:3])}); refusing to relocate "
                "them automatically. No files were changed."
            )

    recovery_root = root.parent / f"{root.name}_legacy_import_recovery"
    recovery_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    # Never overwrite a previous recovery directory, including across retries.
    for number in range(1000):
        suffix = f"-{number:03d}"
        destination = recovery_root / f"code_analyzer_{stamp}{suffix}"
        if not destination.exists() and not destination.is_symlink():
            try:
                shadow.rename(destination)
            except OSError as exc:
                raise LifecycleError(
                    f"Could not preserve obsolete host-root code_analyzer at "
                    f"{destination}: {exc}; original directory was not deleted."
                ) from exc
            print(
                "Preserved legacy PAH-root code_analyzer import shadow at "
                f"{destination}; standalone Code Analyzer remains authoritative."
            )
            return destination
    raise LifecycleError("Could not choose a unique Code Analyzer recovery path.")


def ensure_build_tools(root: Path, python: Path) -> None:
    """Do not contact package indexes just to upgrade tools already in the venv.

    In offline mode missing build tools require explicit local provisioning.
    Online legacy mode retains its historical pip behavior.
    """
    probe = (
        "from importlib.metadata import version; import re; "
        "v=version('setuptools'); "
        "parts=re.match(r'^(\\d+)', v); "
        "assert parts and int(parts.group(1))>=68, "
        "'setuptools>=68 required'; "
        "version('pip'); version('wheel')"
    )
    result = _run([python, "-c", probe], cwd=root, check=False, capture=True)
    if result.returncode == 0:
        print("Build tooling already available in PAH .venv (pip, setuptools>=68, wheel).")
        return
    from .offline_source_builds import offline_requested
    if offline_requested():
        raise LifecycleError("Offline setup needs locally prepared pip, setuptools>=68 and wheel; no automatic acquisition attempted.")
    print("Installing required Python build tooling in PAH .venv.")
    command = [python, "-m", "pip", "install", "--upgrade", "pip", "setuptools>=68", "wheel"]
    attempt = _run(command, cwd=root, check=False)
    if attempt.returncode != 0:
        raise LifecycleError(
            "PAH's virtual environment lacks required build tools (setuptools>=68/wheel), "
            "and pip could not install them. With PIP_NO_INDEX=1, make compatible "
            "packages available locally; no Git checkout update is needed."
        )


def install_python_components(root: Path, python: Path, *,
                              selection: SetupSelection | None = None) -> dict:
    """Install the preflight-selected local sources in dependency-first order.

    This is still the legacy host interpreter installation strategy. A successful
    pip invocation is not verified runtime readiness; REL-LC-04 owns that gate.
    """
    print("\n== Python components ==")
    selection = selection or preflight_standalone_sources(root)
    paths = selection.paths
    failures: list[str] = []
    installed: list[str] = []
    skipped: list[str] = []
    for key in paths:
        _recheck_source(root, selection, key)
    for observation in selection.observations:
        if observation.component_id not in paths:
            skipped.append(observation.component_id)
            print(f"- {observation.component_id}: missing source; skipped ({observation.candidate})")
    constraints = declared_constraints(root, source_paths=paths)
    # The manifest establishes required infrastructure even if an older host
    # package declares it only in an optional extra.
    constraints = tuple(dict.fromkeys((*constraints, *(d.constraint for d in
        ECOSYSTEM.component("pah").dependencies if d.component == "pah_shared"))))
    ensure_build_tools(root, python)
    shared_ready = False
    if "pah_shared" in paths:
        try:
            shared_path = _recheck_source(root, selection, "pah_shared")
            version = bootstrap_pah_shared(root, python, run=_run, source=shared_path,
                                           constraints=constraints)
            if not version:
                raise SharedBootstrapError("Shared bootstrap returned no verified version")
            shared_ready = True
            installed.append("pah_shared")
        except (SharedBootstrapError, LifecycleError, subprocess.CalledProcessError, OSError) as exc:
            failures.append(f"pah_shared: {exc}")
            print(f"! PAH_Shared unavailable: {exc}")
            if selection.profile is not None:
                raise LifecycleError(failures[-1]) from exc
    else:
        failures.append("pah_shared: required infrastructure source unavailable")
    registry = {component.key: component for component in PYTHON_COMPONENTS}
    for key in selection.order:
        if key == "pah_shared" or key not in paths:
            continue
        original = registry[key]
        declaration = ECOSYSTEM.component(key)
        if declaration.owner_contract != "archive_metadata":
            print(f"! {key}: legacy installation; owner dependency contract remains unverified.")
        if key != "pah" and not shared_ready:
            skipped.append(key)
            failures.append(f"{key}: shared infrastructure unavailable")
            print(f"! {failures[-1]}; skipped")
            continue
        component = _selected_component(root, original, _recheck_source(root, selection, key))
        try:
            if key == "code_analyzer":
                preserve_legacy_code_analyzer_shadow(root)
            print(f"Installing {component.label} from source: {component.path}")
            _run(_editable_install_command(python, component.install_spec), cwd=root)
            if key == "code_analyzer":
                api_ok, api_error = _code_analyzer_api_status(python, root=root)
                if not api_ok:
                    raise LifecycleError(f"Code Analyzer public API unavailable: {api_error}")
            installed.append(key)
        except (LifecycleError, subprocess.CalledProcessError, OSError) as exc:
            if component.required or selection.profile is not None:
                raise
            failures.append(f"{component.label}: {exc}")
            print(f"! Optional {component.label} unavailable: {exc}")
    if not shared_ready:
        print("! Diagnostic Core installation only; required shared infrastructure is incomplete.")
    return {"pip_completed": installed, "skipped": skipped, "failures": failures,
            "shared_ready": shared_ready, "installation_verified": False}


def provision_assets(root: Path, python: Path, *, force: bool = False, selection: SetupSelection | None = None) -> list[str]:
    print("\n== Browser assets ==")
    failures: list[str] = []
    for asset in BROWSER_ASSETS:
        if selection is not None and asset.key.startswith("workbench_") and "tech_documents" not in selection.paths:
            continue
        try:
            if _asset_present(root, asset, selection=selection) and not force:
                print(f"✓ {asset.owner}: {asset.label}")
                continue
            script = _asset_path(root, asset, asset.script, selection=selection)
            # Validate every marker even when force=True or an earlier marker is absent.
            for marker in asset.markers:
                _asset_path(root, asset, marker, selection=selection)
        except (SourceLocationError, LifecycleError, OSError, RuntimeError) as exc:
            message = f"{asset.owner}: {asset.label}: {exc}"
            failures.append(message)
            print(f"✗ {message}")
            continue
        if not script.is_file():
            message = f"{asset.owner}: provisioning script missing: {asset.script}"
            failures.append(message)
            print(f"✗ {message}")
            continue
        from .offline_source_builds import offline_requested
        if offline_requested():
            message = f"{asset.owner}: {asset.label}: offline mode prohibits provisioning scripts"
            failures.append(message)
            print(f"✗ {message}")
            continue
        print(f"Provisioning {asset.owner}: {asset.label}")
        result = _run([python, script], cwd=root, check=False)
        try:
            present_after = _asset_present(root, asset, selection=selection)
        except (SourceLocationError, LifecycleError, OSError, RuntimeError):
            present_after = False
        if result.returncode != 0 or not present_after:
            message = f"{asset.owner}: failed to provision {asset.label}"
            failures.append(message)
            print(f"✗ {message}")
        else:
            print(f"✓ {asset.owner}: {asset.label}")
    return failures


QUARTO_RELEASE_API = "https://api.github.com/repos/quarto-dev/quarto-cli/releases/latest"


def _package_manager() -> str | None:
    for key, command in (("apt", "apt-get"), ("dnf", "dnf"), ("pacman", "pacman"), ("brew", "brew")):
        if shutil.which(command):
            return key
    return None


def _privileged(command: Sequence[str]) -> list[str]:
    if os.name == "nt":
        raise LifecycleError("Automatic system-tool installation is not implemented for Windows.")
    geteuid = getattr(os, "geteuid", None)
    if geteuid is not None and geteuid() == 0:
        return list(command)
    sudo = shutil.which("sudo")
    if sudo:
        return [sudo, *command]
    raise LifecycleError("System package installation requires root privileges or sudo.")


def _install_package(package: str, *, manager: str, cwd: Path, apt_update: bool = False) -> None:
    if manager == "apt":
        if apt_update:
            _run(_privileged(["apt-get", "update"]), cwd=cwd)
        _run(_privileged(["apt-get", "install", "-y", package]), cwd=cwd)
        return
    if manager == "dnf":
        _run(_privileged(["dnf", "install", "-y", package]), cwd=cwd)
        return
    if manager == "pacman":
        _run(_privileged(["pacman", "-S", "--needed", "--noconfirm", package]), cwd=cwd)
        return
    if manager == "brew":
        _run(["brew", "install", package], cwd=cwd)
        return
    raise LifecycleError(f"No supported package manager is available to install {package}.")


def _quarto_arch() -> str:
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "amd64"
    if machine in {"aarch64", "arm64"}:
        return "arm64"
    raise LifecycleError(f"Automatic Quarto installation does not support architecture {machine!r}.")


def _select_quarto_asset(release: dict, *, manager: str, arch: str) -> dict:
    extension = {"apt": ".deb", "dnf": ".rpm"}.get(manager)
    if extension is None:
        raise LifecycleError(f"Automatic Quarto release-package installation is not supported with {manager}.")
    needle = f"linux-{arch}{extension}"
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.endswith(needle) and asset.get("browser_download_url"):
            return asset
    raise LifecycleError(f"Latest Quarto release does not contain a {needle} package.")


def _latest_quarto_asset(*, manager: str) -> dict:
    request = urllib.request.Request(
        QUARTO_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "PAH-component-lifecycle",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30.0) as response:
            release = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise LifecycleError(f"Unable to query the latest Quarto release: {exc}") from exc
    return _select_quarto_asset(release, manager=manager, arch=_quarto_arch())


def _download_release_asset(asset: dict, destination: Path) -> None:
    url = str(asset.get("browser_download_url") or "")
    if not url.startswith("https://"):
        raise LifecycleError("Quarto release asset URL was missing or not HTTPS.")
    request = urllib.request.Request(url, headers={"User-Agent": "PAH-component-lifecycle"})
    try:
        with urllib.request.urlopen(request, timeout=120.0) as response, destination.open("wb") as output:
            shutil.copyfileobj(response, output)
    except (OSError, urllib.error.URLError) as exc:
        raise LifecycleError(f"Unable to download Quarto release asset: {exc}") from exc

    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        expected = digest.split(":", 1)[1].lower()
        hasher = hashlib.sha256()
        with destination.open("rb") as downloaded:
            for chunk in iter(lambda: downloaded.read(1024 * 1024), b""):
                hasher.update(chunk)
        actual = hasher.hexdigest().lower()
        if actual != expected:
            destination.unlink(missing_ok=True)
            raise LifecycleError("Downloaded Quarto package failed its published SHA-256 digest check.")


def _install_quarto(*, manager: str, cwd: Path) -> None:
    if manager == "brew":
        _run(["brew", "install", "--cask", "quarto"], cwd=cwd)
        return
    if manager not in {"apt", "dnf"}:
        raise LifecycleError(
            f"Automatic Quarto installation is not available for package manager {manager!r}."
        )
    asset = _latest_quarto_asset(manager=manager)
    name = str(asset.get("name") or ("quarto.deb" if manager == "apt" else "quarto.rpm"))
    with tempfile.TemporaryDirectory(prefix="pah-quarto-") as temp_dir:
        package = Path(temp_dir) / name
        print(f"Downloading Quarto package: {name}")
        _download_release_asset(asset, package)
        if manager == "apt":
            _run(_privileged(["apt-get", "install", "-y", str(package)]), cwd=cwd)
        else:
            _run(_privileged(["dnf", "install", "-y", str(package)]), cwd=cwd)


def provision_system_tools(root: Path) -> list[str]:
    """Best-effort installation for optional tools PAH can provision safely."""
    from .offline_source_builds import offline_requested
    if offline_requested():
        raise LifecycleError("Offline mode prohibits automatic system tool installation.")
    print("\n== Optional feature tools ==")
    manager = _package_manager()
    failures: list[str] = []
    apt_updated = False
    for tool in SYSTEM_TOOLS:
        if not tool.auto_install:
            continue
        if shutil.which(tool.command):
            print(f"✓ {tool.label}")
            continue
        print(f"Installing {tool.label} ({tool.affects})")
        try:
            if tool.installer == "package" and tool.package_name:
                if manager is None:
                    raise LifecycleError("no supported package manager found")
                _install_package(
                    tool.package_name,
                    manager=manager,
                    cwd=root,
                    apt_update=(manager == "apt" and not apt_updated),
                )
                if manager == "apt":
                    apt_updated = True
            elif tool.installer == "quarto_release":
                if manager is None:
                    raise LifecycleError("no supported package manager found")
                _install_quarto(manager=manager, cwd=root)
            else:
                raise LifecycleError("no automatic installer is registered")
        except (LifecycleError, SourceLocationError, subprocess.CalledProcessError) as exc:
            message = f"{tool.label}: {exc}"
            failures.append(message)
            print(f"! {message}")
            continue
        if shutil.which(tool.command):
            print(f"✓ {tool.label}")
        else:
            message = f"{tool.label}: installer completed but {tool.command!r} is still unavailable on PATH"
            failures.append(message)
            print(f"! {message}")
    if failures:
        print("Optional tool installation had problems; PAH required components can still be used.")
    return failures


def _import_status(python: Path, imports: tuple[str, ...], *, root: Path) -> tuple[bool, list[str]]:
    payload = json.dumps(imports)
    code = (
        "import importlib.util,json,sys; "
        f"names=json.loads({payload!r}); "
        "missing=[name for name in names if importlib.util.find_spec(name) is None]; "
        "print(json.dumps(missing)); sys.exit(1 if missing else 0)"
    )
    result = _run([python, "-c", code], cwd=root, check=False, capture=True)
    try:
        missing = json.loads((result.stdout or "[]").strip() or "[]")
    except json.JSONDecodeError:
        missing = list(imports)
    return result.returncode == 0, [str(value) for value in missing]


def _code_analyzer_api_status(python: Path, *, root: Path) -> tuple[bool, str | None]:
    """Validate Code Analyzer's public facade in the PAH venv, not just find_spec.

    A similarly named or incomplete package can satisfy find_spec yet lack
    CodeAnalyzer, which would otherwise fail only when Analyze is clicked.
    """
    code = (
        "import importlib,json,sys,pathlib\n"
        f"host_root=pathlib.Path({str(root.resolve())!r})\n"
        "try:\n"
        "    package=importlib.import_module('code_analyzer')\n"
        "    origin=getattr(package,'__file__',None)\n"
        "    if not origin or pathlib.Path(origin).resolve().parent == host_root/'code_analyzer':\n"
        "        raise ImportError('code_analyzer resolves to PAH root or an incomplete namespace package')\n"
        "    facade=getattr(package,'CodeAnalyzer',None)\n"
        "    if not callable(facade):\n"
        "        raise AttributeError('code_analyzer.CodeAnalyzer is unavailable')\n"
        "    web=importlib.import_module('code_analyzer.web.app')\n"
        "    if not callable(getattr(web,'create_app',None)):\n"
        "        raise AttributeError('code_analyzer.web.app.create_app is unavailable')\n"
        "    print(json.dumps({'ok':True}))\n"
        "except Exception as exc:\n"
        "    package=sys.modules.get('code_analyzer')\n"
        "    origin=getattr(package,'__file__',None) or str(list(getattr(package,'__path__',())))\n"
        "    print(json.dumps({'ok':False,'error':f'{type(exc).__name__}: {exc}; import origin: {origin}'}))\n"
        "    sys.exit(1)\n"
    )
    result = _run([python, "-c", code], cwd=root, check=False, capture=True)
    try:
        report = json.loads((result.stdout or "").strip())
        if result.returncode == 0 and report.get("ok") is True:
            return True, None
        return False, str(report.get("error") or "Code Analyzer facade could not be loaded")
    except (ValueError, TypeError):
        detail = (result.stderr or "").strip().splitlines()
        return False, (detail[-1] if detail else "Code Analyzer facade check failed")


def _entry_point_status(
    python: Path,
    requirements: tuple[tuple[str, str], ...],
    *,
    root: Path,
) -> tuple[bool, list[str]]:
    if not requirements:
        return True, []
    payload = json.dumps(requirements)
    code = (
        "import importlib.metadata,json,sys\n"
        f"requirements=json.loads({payload!r})\n"
        "eps=importlib.metadata.entry_points()\n"
        "missing=[]\n"
        "for group,name in requirements:\n"
        "    matches=list(eps.select(group=group,name=name)) if hasattr(eps,'select') else [ep for ep in eps.get(group,[]) if ep.name==name]\n"
        "    if not matches:\n"
        "        missing.append(f'{group}:{name}')\n"
        "        continue\n"
        "    try:\n"
        "        matches[0].load()\n"
        "    except Exception as exc:\n"
        "        missing.append(f'{group}:{name} (load failed: {type(exc).__name__}: {exc})')\n"
        "print(json.dumps(missing))\n"
        "sys.exit(1 if missing else 0)"
    )
    result = _run([python, "-c", code], cwd=root, check=False, capture=True)
    try:
        missing = json.loads((result.stdout or "[]").strip() or "[]")
    except json.JSONDecodeError:
        missing = [f"{group}:{name}" for group, name in requirements]
    return result.returncode == 0, [str(value) for value in missing]


def doctor_report(root: Path, *, selection: SetupSelection | None = None) -> dict:
    venv_python = _venv_python(root)
    # Installed modules are standalone siblings. Do not query legacy Git
    # submodule metadata during setup/doctor, even in an older worktree.
    submodules: dict[str, str] = {}
    report: dict = {
        "root": str(root),
        "ok": True,
        "python": {
            "ok": _python_ok(),
            "version": ".".join(str(value) for value in sys.version_info[:3]),
            "minimum": ".".join(str(value) for value in MIN_PYTHON),
        },
        "venv": {
            "ok": venv_python.is_file(),
            "path": str(venv_python.relative_to(root)) if venv_python.is_file() else ".venv",
        },
        "components": [],
        "assets": [],
        "tools": [],
    }
    # Staged interpreter bindings are a separate read-only observation, not
    # proof of installed readiness and not a switch of Doctor's active runtime.
    from .component_environments import configuration, ComponentEnvironmentError
    try:
        report["component_environments"] = configuration(root)
    except ComponentEnvironmentError as exc:
        report["component_environments"] = {"activation_enabled": False, "configuration_error": str(exc)}
    if not report["python"]["ok"] or not report["venv"]["ok"]:
        report["ok"] = False

    # Explicit shared-runtime readiness. Installed version metadata alone does
    # not guarantee the graph renderer is present in this interpreter.
    # Standalone doctor retains legacy semantics until 04D; setup-scoped
    # readiness treats Shared as required.
    shared = {"ok": False, "required": selection is not None, "version": None, "missing_assets": [], "error": None}
    if venv_python.is_file():
        try:
            shared["version"] = _installed_version(venv_python, root)
            constraints = (declared_constraints(root) if selection is None else declared_constraints(root, source_paths=selection.paths))
            if selection is not None:
                constraints = tuple(dict.fromkeys((*constraints, *(d.constraint for d in
                    ECOSYSTEM.component("pah").dependencies if d.component == "pah_shared"))))
            valid = bool(shared["version"] and satisfies_all(shared["version"], constraints))
            if valid and _graph_assets_required(shared["version"]):
                shared["missing_assets"] = list(_installed_missing_graph_assets(venv_python, root))
            shared["ok"] = valid and not shared["missing_assets"]
            if not valid:
                shared["error"] = ("PAH_Shared is not installed" if not shared["version"]
                                   else "PAH_Shared does not satisfy " + ", ".join(constraints))
        except (SharedBootstrapError, OSError, ValueError) as exc:
            shared["error"] = str(exc)
    shared["source_observation"] = resolve_source(root, "pah_shared").to_dict()
    report["shared"] = shared
    if shared["required"] and not shared["ok"]:
        report["ok"] = False

    for original in PYTHON_COMPONENTS:
        if selection is not None:
            if original.key not in selection.paths:
                continue
            component = _selected_component(root, original, _recheck_source(root, selection, original.key))
            present = True
        else:
            component = original
            present = False
        observation = resolve_source(root, original.key)
        if selection is None:
            present = observation.standalone_eligible
            if observation.resolved_path:
                component = replace(original, path=observation.resolved_path)
        item = {
            "key": component.key,
            "label": component.label,
            "path": component.path,
            "required": component.required,
            "source_present": present,
            "source_observation": observation.to_dict(),
            "submodule_state": submodules.get(component.path),
            "python_ok": False,
            "missing_imports": [],
            "module_api_ok": True,
            "module_api_error": None,
            "entry_points_ok": not component.pah_entry_points,
            "missing_entry_points": [],
        }
        if present and venv_python.is_file():
            item["python_ok"], item["missing_imports"] = _import_status(
                venv_python, component.imports, root=root
            )
            item["entry_points_ok"], item["missing_entry_points"] = _entry_point_status(
                venv_python, component.pah_entry_points, root=root
            )
            if component.key == "code_analyzer" and item["python_ok"]:
                item["module_api_ok"], item["module_api_error"] = _code_analyzer_api_status(
                    venv_python, root=root
                )
        item["ok"] = bool(
            present and item["python_ok"] and item["entry_points_ok"] and item["module_api_ok"]
        )
        if (component.required and not item["ok"]) or (not present and not (
                observation.status == "missing" and observation.origin == "default")):
            report["ok"] = False
        report["components"].append(item)

    for asset in BROWSER_ASSETS:
        if selection is not None and asset.key.startswith("workbench_") and "tech_documents" not in selection.paths:
            continue
        asset_error = None
        try:
            script_present = _asset_path(root, asset, asset.script, selection=selection).is_file()
            missing = [marker for marker in asset.markers if not _asset_path(root, asset, marker, selection=selection).is_file()]
            present = not missing
        except (SourceLocationError, LifecycleError, OSError, RuntimeError) as exc:
            script_present, present = False, False
            missing = list(asset.markers)
            asset_error = str(exc)
        item = {
            "key": asset.key,
            "label": asset.label,
            "owner": asset.owner,
            "required": asset.required,
            "ok": present,
            "script_present": script_present,
            "script": asset.script,
            "missing": missing,
            "source_error": asset_error,
        }
        if asset.required and not present:
            report["ok"] = False
        report["assets"].append(item)

    for tool in SYSTEM_TOOLS:
        path = shutil.which(tool.command)
        item = {
            "key": tool.key,
            "label": tool.label,
            "required": tool.required,
            "ok": path is not None,
            "path": path,
            "affects": tool.affects,
            "auto_install": tool.auto_install,
        }
        if tool.required and path is None:
            report["ok"] = False
        report["tools"].append(item)

    # Revision state is informational: an available update or an intentionally
    # advanced development checkout must not make ordinary PAH readiness fail.
    # Remote-tracking refs are read from the local Git cache only; Doctor never
    # contacts remotes implicitly.
    try:
        from .component_versions import component_version_snapshot
        report["component_versions"] = []
        for component in GIT_COMPONENTS:
            if selection is not None and component.key not in selection.paths:
                continue
            observation = resolve_source(root, component.key)
            if observation.standalone_eligible:
                item = component_version_snapshot(root, component)
            else:
                item = {"key": component.key, "label": component.label,
                        "status": observation.status, "status_label": observation.diagnostic,
                        "source_available": False, "git_available": False, "ok": False}
            item["source_observation"] = observation.to_dict()
            report["component_versions"].append(item)
    except Exception as exc:
        report["component_versions"] = []
        report["component_versions_error"] = str(exc)
    return report


def _status_mark(ok: bool, *, optional: bool = False) -> str:
    if ok:
        return "✓"
    return "!" if optional else "✗"


def print_doctor(report: dict) -> None:
    print("PAH Component Doctor")
    print("=" * 72)
    python = report["python"]
    print("\nHOST")
    print(f"{_status_mark(python['ok'])} Python {python['version']} (requires >= {python['minimum']})")
    print(f"{_status_mark(report['venv']['ok'])} Virtual environment: {report['venv']['path']}")
    shared = report.get("shared", {})
    detail = shared.get("error") or ("missing assets: " + ", ".join(shared.get("missing_assets", []))
                                     if shared.get("missing_assets") else "")
    required = shared.get("required", False)
    print(f"{_status_mark(shared.get('ok', False), optional=not required)} "
          f"{'Required' if required else 'Optional (legacy doctor)'} PAH_Shared "
          f"{shared.get('version') or 'not installed'}" + (f" — {detail}" if detail else ""))

    print("\nCOMPONENTS")
    for item in report["components"]:
        mark = _status_mark(item["ok"], optional=not item["required"])
        detail: list[str] = []
        if not item["source_present"]:
            observation = item.get("source_observation", {})
            detail.append(f"source {observation.get('status', 'unavailable')} at {item['path']}: {observation.get('diagnostic', '')}")
        elif not report["venv"]["ok"]:
            detail.append("virtual environment not ready")
        elif not item["python_ok"]:
            detail.append("missing Python: " + ", ".join(item["missing_imports"]))
        if not item.get("module_api_ok", True):
            detail.append("public API: " + str(item["module_api_error"]))
        if not item.get("entry_points_ok", True):
            detail.append("PAH discovery: " + ", ".join(item["missing_entry_points"]))
        if item.get("submodule_state") in {"uninitialized", "conflict", "different_commit"}:
            detail.append(f"submodule={item['submodule_state']}")
        suffix = f" — {'; '.join(detail)}" if detail else ""
        print(f"{mark} {item['label']}{suffix}")

    staged = report.get("component_environments", {})
    print("\nSTAGED APPLICATION ENVIRONMENTS (not active)")
    if staged.get("configuration_error"):
        print(f"! {staged['configuration_error']}")
    else:
        for item in staged.get("components", []):
            binding = item.get("staged")
            if binding is not None:
                print(f"  {item['component_id']}: {binding['interpreter']} — inspect explicitly; activation pending")
        if not any(item.get("staged") for item in staged.get("components", [])):
            print("  None staged; existing host runtime unchanged.")

    print("\nBROWSER ASSETS")
    for item in report["assets"]:
        mark = _status_mark(item["ok"], optional=not item["required"])
        if item["ok"]:
            print(f"{mark} {item['owner']}: {item['label']}")
        elif item.get("source_error"):
            print(f"{mark} {item['owner']}: {item['label']} — {item['source_error']}")
        elif not item["script_present"]:
            print(f"{mark} {item['owner']}: {item['label']} — provisioning script missing ({item['script']})")
        else:
            print(f"{mark} {item['owner']}: {item['label']} — missing local asset")

    print("\nMANAGED MODULE REVISIONS")
    version_items = report.get("component_versions") or []
    if not version_items:
        detail = report.get("component_versions_error") or "revision status unavailable"
        print(f"! {detail}")
    for item in version_items:
        status = item.get("status", "remote_unknown")
        mark = "✓" if status == "current" else "!"
        pinned = item.get("pinned_short") or "—"
        checked = item.get("checked_out_short") or "—"
        remote = item.get("remote_head_short") or "—"
        print(f"{mark} {item['label']} — {item.get('status_label', status)}; pinned={pinned}, checked-out={checked}, remote={remote}")
    print("  Remote values are cached; use the Component Versions panel or an explicit git fetch to refresh them.")

    print("\nOPTIONAL / SYSTEM TOOLS")
    for item in report["tools"]:
        mark = _status_mark(item["ok"], optional=not item["required"])
        suffix = item["path"] if item["ok"] else f"not installed; affects {item['affects']}"
        if not item["ok"] and item.get("auto_install"):
            suffix += "; setup can install this automatically"
        print(f"{mark} {item['label']} — {suffix}")

    if report["ok"]:
        print("\n✓ PAH required components are ready.")
    else:
        print("\n✗ PAH has missing required components.")
        print("  Repair: ./scripts/setup.sh")
        print("  Module source updates are managed in standalone sibling repositories, not PAH submodules.")
        print("  Browser assets only: python3 scripts/vendor_assets.py")


# ---------------------------------------------------------------------------
# Developer Git lifecycle
# ---------------------------------------------------------------------------

def _git_output(repo: Path, args: Sequence[str], *, check: bool = True) -> str:
    result = _run(["git", *args], cwd=repo, check=check, capture=True)
    return (result.stdout or "").strip()


def _is_git_repo(repo: Path) -> bool:
    if not repo.is_dir() or shutil.which("git") is None:
        return False
    result = _run(["git", "rev-parse", "--is-inside-work-tree"], cwd=repo, check=False, capture=True)
    return result.returncode == 0 and result.stdout.strip() == "true"


def git_component_snapshot(root: Path, component: GitComponent) -> dict:
    component = resolved_git_component(root, component)
    repo = (root / component.path).resolve()
    if not _is_git_repo(repo) or _git_output(repo, ["rev-parse", "--show-toplevel"], check=False) != str(repo):
        return {
            "key": component.key,
            "label": component.label,
            "path": component.path,
            "ok": False,
            "reason": "not a Git repository",
        }
    porcelain = _git_output(repo, ["status", "--porcelain=v1", "--untracked-files=all"], check=False)
    conflicts = _git_output(repo, ["diff", "--name-only", "--diff-filter=U"], check=False).splitlines()
    branch_result = _run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=repo, check=False, capture=True)
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
    head = _git_output(repo, ["rev-parse", "HEAD"], check=False)
    remote_result = _run(["git", "remote", "get-url", component.remote], cwd=repo, check=False, capture=True)
    remote_url = remote_result.stdout.strip() if remote_result.returncode == 0 else None
    upstream_result = _run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
        cwd=repo,
        check=False,
        capture=True,
    )
    upstream = upstream_result.stdout.strip() if upstream_result.returncode == 0 else None
    return {
        "key": component.key,
        "label": component.label,
        "path": component.path,
        "ok": True,
        "repo": str(repo),
        "head": head,
        "branch": branch,
        "detached": branch is None,
        "dirty": bool(porcelain),
        "changes": porcelain.splitlines() if porcelain else [],
        "conflicts": [line for line in conflicts if line],
        "remote": component.remote,
        "remote_url": remote_url,
        "expected_remote_url": component.repository_url,
        "upstream": upstream,
        "target_branch": component.default_branch,
    }


def preflight_latest_modules(
    root: Path,
    components: Sequence[GitComponent] = GIT_COMPONENTS,
) -> list[dict]:
    """Validate every managed module before the first repository is changed."""
    problems: list[str] = []
    snapshots: list[dict] = []
    for original in components:
        component = resolved_git_component(root, original)
        snap = git_component_snapshot(root, component)
        snapshots.append(snap)
        if not snap["ok"]:
            if component.required:
                problems.append(f"{component.label}: {snap['reason']} at {component.path}")
            continue
        if snap["conflicts"]:
            problems.append(f"{component.label}: unresolved conflicts: {', '.join(snap['conflicts'])}")
        if snap["dirty"]:
            preview = "; ".join(snap["changes"][:4])
            problems.append(f"{component.label}: working tree is dirty ({preview})")
        if snap["branch"] is None:
            problems.append(f"{component.label}: detached HEAD; update this repository manually first")
        elif not snap.get("upstream"):
            problems.append(f"{component.label}: no upstream tracking branch; configure it in the standalone repository")
        else:
            tracking_remote = snap["upstream"].split("/", 1)[0]
            repo = (root / component.path).resolve()
            if not _git_output(repo, ["remote", "get-url", tracking_remote], check=False):
                problems.append(f"{component.label}: remote '{tracking_remote}' is not configured")
    if problems:
        joined = "\n  - ".join(problems)
        raise LifecycleError(
            "Latest-module update preflight failed. No module branches were changed:\n  - " + joined
        )
    return snapshots


def _checkout_development_branch(repo: Path, component: GitComponent) -> None:
    branch = component.default_branch
    remote_ref = f"{component.remote}/{branch}"
    local_exists = _run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=repo,
        check=False,
    ).returncode == 0
    if local_exists:
        _run(["git", "checkout", branch], cwd=repo)
    else:
        _run(["git", "checkout", "-b", branch, "--track", remote_ref], cwd=repo)


def _advance_one_git_component(root: Path, component: GitComponent) -> dict:
    """Fast-forward the current tracked branch without switching branches."""
    repo = (root / component.path).resolve()
    before = _git_output(repo, ["rev-parse", "HEAD"])
    current_branch = _git_output(repo, ["symbolic-ref", "--short", "HEAD"], check=False)
    upstream = _git_output(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], check=False)
    if not current_branch or not upstream or "/" not in upstream:
        raise LifecycleError(f"{component.label}: no checked-out branch with a remote upstream; refusing to change it.")
    remote, remote_branch = upstream.split("/", 1)
    print(f"\n-- {component.label} --")
    print(f"Path: {repo}")
    print(f"Fetching configured upstream {upstream}")
    _run(["git", "fetch", "--prune", remote, remote_branch], cwd=repo)
    # A branch or upstream changed during fetch is a race; refuse to merge.
    now = _git_output(repo, ["symbolic-ref", "--short", "HEAD"], check=False)
    tracking = _git_output(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], check=False)
    if now != current_branch or tracking != upstream:
        raise LifecycleError(f"{component.label}: branch/upstream changed during fetch; refusing to merge.")
    _run(["git", "merge", "--ff-only", upstream], cwd=repo)
    after = _git_output(repo, ["rev-parse", "HEAD"])
    return {
        "key": component.key,
        "label": component.label,
        "path": component.path,
        "branch": current_branch,
        "upstream": upstream,
        "old": before,
        "new": after,
        "changed": before != after,
    }


def _pointer_change_lines(repo: Path) -> list[str]:
    if not _is_git_repo(repo):
        return []
    output = _git_output(repo, ["status", "--short"], check=False)
    return [line for line in output.splitlines() if line.strip()]


def advance_latest_modules(
    root: Path,
    components: Sequence[GitComponent] = GIT_COMPONENTS,
) -> dict:
    """Advance managed module development branches without committing pointers."""
    preflight_latest_modules(root, components)
    print("\n== Latest managed modules ==")
    print("All managed repositories passed local-state preflight.")
    results: list[dict] = []
    for component in sorted((resolved_git_component(root, item) for item in components), key=lambda item: item.path.count("/")):
        results.append(_advance_one_git_component(root, component))

    parent_changes: dict[str, list[str]] = {}
    root_changes = _pointer_change_lines(root)
    if root_changes:
        parent_changes["PAH host"] = root_changes
    # Nested module checkouts are not development roots or update targets.
    # Do not inspect or mutate Reference Manager's companion submodules here.
    print("\n== Module revision summary ==")
    for item in results:
        old = item["old"][:10]
        new = item["new"][:10]
        marker = "updated" if item["changed"] else "already current"
        print(f"{item['label']:<22} {old} -> {new}  {marker}")
    if parent_changes:
        print("\nSubmodule pointer changes are intentionally left uncommitted for review:")
        for parent, lines in parent_changes.items():
            print(f"  {parent}")
            for line in lines:
                print(f"    {line}")
    else:
        print("\nNo parent submodule pointer changes were produced.")
    return {"components": results, "parent_changes": parent_changes}


def ensure_compatibility_test_dependencies(root: Path, python: Path) -> None:
    """Ensure the developer-only test runner exists before compatibility checks.

    Normal PAH setup installs runtime dependencies only. ``--latest-modules`` is
    explicitly a developer workflow, so it may install the host ``dev`` extra on
    demand rather than making pytest a runtime requirement for every PAH user.
    """
    probe = _run([python, "-c", "import pytest"], cwd=root, check=False, capture=True)
    if probe.returncode == 0:
        return
    print("\n== Compatibility test dependencies ==")
    print("pytest is not installed in the PAH environment; installing the host dev extra.")
    result = _run(_editable_install_command(python, ".[dev]"), cwd=root, check=False)
    if result.returncode != 0:
        raise LifecycleError(
            "Unable to install compatibility-test dependencies. "
            "Check local build tools and the dev dependency; retry with "
            "'.venv/bin/python -m pip install --no-build-isolation -e .[dev]'."
        )
    verify = _run([python, "-c", "import pytest"], cwd=root, check=False, capture=True)
    if verify.returncode != 0:
        raise LifecycleError("pytest is still unavailable after installing the host dev extra.")


def run_component_tests(root: Path, python: Path) -> dict:
    """Run the test suites that are present in the host and managed modules."""
    ensure_compatibility_test_dependencies(root, python)
    print("\n== Compatibility tests ==")
    targets = [("PAH host", root, ("tests",))]
    results: list[dict] = []
    ok = True
    for component in PYTHON_COMPONENTS:
        if component.key == "pah":
            continue
        observation = resolve_source(root, component.key)
        if not observation.standalone_eligible:
            absent = observation.status == "missing" and observation.origin == "default"
            results.append({"label": component.label, "status": "skipped" if absent else "blocked",
                            "reason": observation.diagnostic, "source_observation": observation.to_dict()})
            ok = ok and absent
            print(f"- {component.label}: {results[-1]['status']} ({observation.diagnostic})")
            continue
        targets.append((component.label, Path(observation.resolved_path), component.compatibility_tests))
    for label, repo, configured_targets in targets:
        if any(not (repo / target).resolve().is_relative_to(repo.resolve()) for target in configured_targets):
            results.append({"label": label, "status": "blocked", "reason": "compatibility target escapes source owner"})
            ok = False
            continue
        test_targets = [repo / target for target in configured_targets if (repo / target).exists()]
        if not test_targets:
            results.append({"label": label, "status": "skipped", "reason": "no compatibility tests present"})
            print(f"- {label}: skipped (no compatibility tests present)")
            continue
        display_targets = " ".join(str(target.relative_to(repo)) for target in test_targets)
        print(f"- {label}: pytest -q {display_targets}")
        result = _run(
            [python, "-m", "pytest", "-q", *(str(target.relative_to(repo)) for target in test_targets)],
            cwd=repo,
            check=False,
        )
        passed = result.returncode == 0
        ok = ok and passed
        results.append({
            "label": label,
            "status": "passed" if passed else "failed",
            "returncode": result.returncode,
            "targets": [str(target.relative_to(repo)) for target in test_targets],
        })
        print(f"  {'✓ passed' if passed else '✗ failed'}")
    return {"ok": ok, "results": results}


def _host_dirty(root: Path) -> list[str]:
    if not _is_git_repo(root):
        return []
    # Untracked files (for example a downloaded .patch next to the checkout) do
    # not affect submodule gitlinks and are left untouched. Tracked host edits or
    # already-modified submodule pointers still block the developer update.
    # Embedded gitlink worktrees are not source owners. Their dirty state must
    # not block an explicit operation on independent standalone repositories.
    output = _git_output(root, ["status", "--porcelain=v1", "--untracked-files=no",
                                "--ignore-submodules=all"], check=False)
    return output.splitlines() if output else []


def _host_untracked(root: Path) -> list[str]:
    if not _is_git_repo(root):
        return []
    output = _git_output(
        root,
        ["ls-files", "--others", "--exclude-standard"],
        check=False,
    )
    return output.splitlines() if output else []


def setup(
    root: Path,
    *,
    skip_submodules: bool = False,
    skip_assets: bool = True,
    force_assets: bool = False,
    skip_system_tools: bool = True,
    clone_missing: bool = False,
    allow_network: bool = False,
    profile: str | None = None,
    components: Sequence[str] = (),
) -> int:
    if not _python_ok():
        raise LifecycleError(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer is required; found {sys.version.split()[0]}."
        )
    print(f"PAH setup: {root}")
    plan = _setup_plan(profile, components)
    from .offline_source_builds import offline_requested
    if (not skip_assets or force_assets or not skip_system_tools) and offline_requested() and os.environ.get("PAH_CLONE_DRY_RUN") != "1":
        raise LifecycleError("Offline setup cannot provision browser assets or system tools automatically.")
    clone_failures: list[str] = []
    if clone_missing:
        keys = tuple(key for key in plan["component_order"] if key != "pah")
        if os.environ.get("PAH_CLONE_DRY_RUN") == "1":
            clone_failures = clone_missing_sources(root, allow_network=allow_network, keys=keys)
            return 1 if clone_failures else 0
        preflight_standalone_sources(root, profile=profile, components=components, allow_missing=True)
        clone_failures = clone_missing_sources(root, allow_network=allow_network, keys=keys)
    selection = preflight_standalone_sources(root, profile=profile, components=components)
    print(f"Installation selection: {profile or 'available standalone sources (legacy)'}")
    python = ensure_venv(root)
    outcome = install_python_components(root, python, selection=selection)
    if not skip_assets or force_assets:
        asset_selection = replace(selection, observations=tuple(o for o in selection.observations
                                  if o.component_id in outcome["pip_completed"]))
        failures = provision_assets(root, python, force=force_assets, selection=asset_selection)
        if failures:
            print("\nAsset provisioning reported problems; optional features may be unavailable.")
    else:
        print("\n== Browser assets ==\nOptional provisioning skipped (use --with-assets).")
    if not skip_system_tools:
        provision_system_tools(root)
    else:
        print("\n== System tools ==\nOptional installation skipped (use --with-system-tools).")
    print("\n== Readiness ==")
    report = doctor_report(root, selection=selection)
    print_doctor(report)
    incomplete = list(outcome["failures"]) + clone_failures
    incomplete.extend(f"{item['key']}: runtime readiness check failed" for item in report.get("components", []) if not item["ok"])
    if not report.get("shared", {}).get("ok", False):
        incomplete.append("pah_shared: installed readiness not verified")
    if incomplete or not report["ok"]:
        print("\nSetup incomplete (source checkouts preserved):")
        for message in incomplete:
            print(f"! {message}")
        return 1
    print("\nSelected source installation checks passed; full environment/asset parity remains pending.")
    print("Start PAH with:")
    print("  source .venv/bin/activate")
    print("  python run.py /path/to/project")
    return 0



def advance_shared_checkout(root: Path) -> None:
    """Explicitly fast-forward a local PAH_Shared Git checkout.

    This is only called by ``update --latest-shared``. Setup and --no-pull
    never use network, and we never fetch an arbitrary PAH_SHARED_SOURCE path
    or rewrite a dirty/detached checkout.
    """
    if os.environ.get("PAH_SHARED_SOURCE") or os.environ.get("PAH_SOURCE_PAH_SHARED"):
        raise LifecycleError(
            "--latest-shared does not pull PAH_SHARED_SOURCE overrides; "
            "update that explicitly selected checkout yourself."
        )
    sources = (source_path(root, "pah_shared"),)
    checkout = next((p for p in sources if _source_version(p) is not None), None)
    if checkout is None or not _is_git_repo(checkout):
        raise LifecycleError(
            "--latest-shared needs an existing PAH_Shared Git checkout (usually ../PAH_Shared). "
            "Clone it locally first, or use PAH_SHARED_SOURCE for offline setup."
        )
    top_level = _git_output(checkout, ["rev-parse", "--show-toplevel"], check=False)
    if not top_level or Path(top_level).resolve() != checkout.resolve():
        raise LifecycleError(f"PAH_Shared source is not its own Git checkout: {checkout}")
    if _git_output(checkout, ["status", "--porcelain"], check=False):
        raise LifecycleError(f"PAH_Shared checkout is dirty: {checkout}; commit or stash changes first.")
    branch = _git_output(checkout, ["symbolic-ref", "--short", "HEAD"], check=False)
    if not branch:
        raise LifecycleError(f"PAH_Shared checkout is detached: {checkout}; refusing to advance it.")
    tracking = _git_output(checkout, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], check=False)
    if not tracking:
        raise LifecycleError(f"PAH_Shared checkout has no upstream: {checkout}; configure its tracking branch.")
    print(f"\n== PAH_Shared checkout ==\nFast-forwarding {checkout} ({branch} from {tracking})")
    _run(["git", "pull", "--ff-only"], cwd=checkout)


def _reenter_update(
    root: Path,
    *,
    latest_modules: bool,
    latest_shared: bool,
    skip_assets: bool,
    skip_tests: bool,
    skip_system_tools: bool,
) -> int:
    command = [
        sys.executable,
        "-m",
        "pah.lifecycle",
        "--root",
        str(root),
        "update",
        "--no-pull",
    ]
    if latest_modules:
        command.append("--latest-modules")
    if latest_shared:
        command.append("--latest-shared")
    if skip_assets:
        command.append("--skip-assets")
    if skip_tests:
        command.append("--skip-tests")
    if skip_system_tools:
        command.append("--skip-system-tools")
    return _run(command, cwd=root, check=False).returncode


def update(
    root: Path,
    *,
    no_pull: bool = False,
    skip_assets: bool = False,
    latest_modules: bool = False,
    latest_shared: bool = False,
    skip_tests: bool = False,
    skip_system_tools: bool = False,
) -> int:
    if shutil.which("git") is None:
        raise LifecycleError("Git is required for PAH update.")
    if not (root / ".git").exists():
        raise LifecycleError("PAH update must be run from a Git checkout.")
    from .offline_source_builds import offline_requested
    if offline_requested() and (not no_pull or latest_modules or latest_shared):
        raise LifecycleError("Offline mode prohibits repository updates; use --no-pull without latest flags.")
    if latest_shared and no_pull:
        raise LifecycleError("--latest-shared requires a pull-enabled update; omit --no-pull.")

    print(f"PAH compatible update: {root}")
    if not no_pull:
        if latest_modules:
            dirty = _host_dirty(root)
            if dirty:
                preview = "; ".join(dirty[:6])
                raise LifecycleError(
                    "--latest-modules requires clean tracked PAH host state before updating "
                    f"({preview}). Commit or stash host changes first."
                )
            untracked = _host_untracked(root)
            if untracked:
                preview = ", ".join(untracked[:6])
                print(f"Untracked host files will be left untouched: {preview}")
        print("\n== Host repository ==")
        # Host Git pull must not recurse into PAH's legacy embedded submodules.
        _run(["git", "-c", "submodule.recurse=false", "pull", "--ff-only"], cwd=root)
        if latest_shared:
            advance_shared_checkout(root)
        # Re-enter after pulling so newly updated lifecycle code is used.
        return _reenter_update(
            root,
            latest_modules=latest_modules,
            latest_shared=False,  # already fast-forwarded before re-entry
            skip_assets=skip_assets,
            skip_tests=skip_tests,
            skip_system_tools=skip_system_tools,
        )

    # Embedded module snapshots are deployment history only, never updated here.
    if latest_modules:
        advance_latest_modules(root)

    setup_command = [
        sys.executable,
        "-m",
        "pah.lifecycle",
        "--root",
        str(root),
        "setup",
        "--skip-submodules",
    ]
    if skip_assets:
        setup_command.append("--skip-assets")
    if skip_system_tools:
        setup_command.append("--skip-system-tools")
    setup_result = _run(setup_command, cwd=root, check=False)
    if setup_result.returncode != 0:
        return setup_result.returncode

    if latest_modules and not skip_tests:
        python = _venv_python(root)
        test_report = run_component_tests(root, python)
        if not test_report["ok"]:
            print("\n✗ One or more compatibility test suites failed. Review standalone sources before continuing.")
            return 1
        print("\n✓ Compatibility tests passed. Standalone source history remains independently owned.")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PAH component lifecycle")
    parser.add_argument("--root", type=Path, default=ROOT, help="PAH repository root")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("profiles", help="List declared installation profiles (JSON; read-only)")
    plan_parser = sub.add_parser("plan", help="Resolve an installation profile (JSON; never installs)")
    plan_parser.add_argument("--profile", default="core", help="Profile ID or custom")
    plan_parser.add_argument("--component", action="append", default=[], help="Component ID (repeat for custom profile)")

    setup_parser = sub.add_parser("setup", help="Install sibling source repositories, assets, and readiness")
    setup_parser.add_argument("--profile", help="Installation profile; omit for legacy available-source setup")
    setup_parser.add_argument("--component", action="append", default=[], help="Component ID (repeat for custom profile)")
    setup_parser.add_argument("--skip-submodules", action="store_true", help="Compatibility flag; submodule sync never runs")
    setup_parser.add_argument(
        "--force-download", "--clone-missing", dest="clone_missing", action="store_true",
        help="Legacy bulk acquisition of explicitly configured missing Git sources before setup",
    )
    setup_parser.add_argument("--allow-network", action="store_true", help="Authorize network Git acquisition with --clone-missing (not other setup operations)")
    setup_parser.add_argument("--skip-assets", action="store_true", help="Compatibility flag; assets are skipped by default")
    setup_parser.add_argument("--with-assets", action="store_true", help="Opt in to browser asset provisioning")
    setup_parser.add_argument("--force-assets", action="store_true", help="Reprovision browser assets; implies --with-assets")
    setup_parser.add_argument("--with-system-tools", action="store_true", help="Opt in to Graphviz/Quarto system installation")
    setup_parser.add_argument(
        "--skip-system-tools",
        action="store_true",
        help="Do not attempt automatic installation of recommended Graphviz/Quarto tools",
    )

    update_parser = sub.add_parser("update", help="Update PAH and install sibling sources without touching embedded modules")
    update_parser.add_argument("--no-pull", action="store_true", help="Do not contact the PAH remote; reconcile the current checkout only")
    update_parser.add_argument("--skip-assets", action="store_true")
    update_parser.add_argument(
        "--latest-modules",
        action="store_true",
        help="Explicit developer mode: advance clean standalone repository branches only",
    )
    update_parser.add_argument(
        "--latest-shared", action="store_true",
        help="Explicitly fast-forward a clean, tracking PAH_Shared checkout before local reinstall",
    )
    update_parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="With --latest-modules, skip host/module compatibility test suites",
    )
    update_parser.add_argument(
        "--skip-system-tools",
        action="store_true",
        help="Do not attempt recommended system-tool installation while reconciling setup",
    )

    assets_parser = sub.add_parser("assets", help="Provision all missing local browser assets")
    assets_parser.add_argument("--force", action="store_true")

    sub.add_parser("system-tools", help="Attempt installation of recommended Graphviz and Quarto tools")

    test_parser = sub.add_parser("test", help="Run host and available module compatibility tests")
    test_parser.add_argument("--json", action="store_true", dest="json_output")

    doctor_parser = sub.add_parser("doctor", help="Report missing modules, Python packages, browser assets, and optional tools")
    doctor_parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command in {"profiles", "plan"}:
        from dataclasses import asdict
        from .installation_profiles import ProfileError, installation_profiles, plan_installation
        try:
            if args.command == "profiles":
                report = {"profiles": [asdict(p) for p in installation_profiles()], "custom_supported": True}
                print(json.dumps(report, indent=2, sort_keys=True))
                return 0
            report = plan_installation(args.profile, components=args.component)
            print(json.dumps(report, indent=2, sort_keys=True))
            return 1 if report["declaration_status"] == "blocked" else 0
        except ProfileError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    root = args.root.expanduser().resolve()
    try:
        if args.command == "setup":
            return setup(
                root,
                skip_submodules=args.skip_submodules,
                skip_assets=args.skip_assets or not (args.with_assets or args.force_assets),
                force_assets=args.force_assets,
                skip_system_tools=args.skip_system_tools or not args.with_system_tools,
                clone_missing=args.clone_missing,
                allow_network=args.allow_network,
                profile=args.profile,
                components=args.component,
            )
        if args.command == "update":
            return update(
                root,
                no_pull=args.no_pull,
                skip_assets=args.skip_assets,
                latest_modules=args.latest_modules,
                latest_shared=args.latest_shared,
                skip_tests=args.skip_tests,
                skip_system_tools=args.skip_system_tools,
            )
        if args.command == "assets":
            python = _venv_python(root)
            if not python.is_file():
                python = Path(sys.executable)
            failures = provision_assets(root, python, force=args.force)
            return 1 if failures else 0
        if args.command == "system-tools":
            failures = provision_system_tools(root)
            return 1 if failures else 0
        if args.command == "test":
            python = _venv_python(root)
            if not python.is_file():
                raise LifecycleError("Run ./scripts/setup.sh before lifecycle tests so .venv is available.")
            report = run_component_tests(root, python)
            if args.json_output:
                print(json.dumps(report, indent=2, sort_keys=True))
            return 0 if report["ok"] else 1
        if args.command == "doctor":
            report = doctor_report(root)
            if args.json_output:
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                print_doctor(report)
            return 0 if report["ok"] else 1
    except (LifecycleError, SourceLocationError, SharedBootstrapError, subprocess.CalledProcessError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
