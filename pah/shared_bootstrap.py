"""Local-first, source-aware installation of the standalone PAH_Shared package.

Compatible version metadata is not sufficient: static assets may have changed
without a version bump. PAH setup/update prefers a local checkout and installs
it into the PAH venv. No network access is performed by this module.
"""
from __future__ import annotations

from importlib import metadata
import os
import json
from pathlib import Path
import re
import subprocess
from typing import Callable

from .source_locations import resolve_source, require_source, SourceLocationError


class SharedBootstrapError(RuntimeError):
    """An explicit PAH_Shared requirement cannot be satisfied locally."""


_REQUIREMENT = re.compile(r"pah[-_]shared\s*((?:(?:>=|<=|==|!=|~=|>|<)\s*[0-9.*]+\s*,?\s*)*)", re.I)
_CONSTRAINT = re.compile(r"^(>=|<=|==|!=|>|<)\s*(\d+(?:\.\d+){0,3})$")
_VERSION = re.compile(r"^\d+(?:\.\d+){0,3}$")


def declared_constraints(root: Path, *, source_paths: dict[str, Path] | None = None) -> tuple[str, ...]:
    """Read PAH and checked-out module constraints without importing packages.

    An explicit setup selection uses only installed default extras and active
    markers in the lifecycle interpreter. The unscoped historical diagnostic
    projection still scans the available source texts (including requirements.txt).
    """
    constraints: list[str] = []
    # The standalone repositories own constraints. Never take requirements
    # from pinned or dirty PAH module snapshots.
    from .components import PYTHON_COMPONENTS
    if source_paths is None:
        observations = (resolve_source(root, component.key) for component in PYTHON_COMPONENTS
                        if component.key != "pah")
        sources = {o.component_id: Path(o.resolved_path) for o in observations if o.standalone_eligible}
    else:
        sources = {key: path for key, path in source_paths.items() if key not in {"pah", "pah_shared"}}
        for key, path in sources.items():
            try:
                if require_source(root, key) != path.resolve():
                    raise SharedBootstrapError(f"{key}: source changed before shared constraint inspection")
            except SourceLocationError as exc:
                raise SharedBootstrapError(str(exc)) from exc
    if source_paths is not None:
        # The selected setup recipe installs declared package metadata, not every
        # development/capability extra mentioned in a source file. The lifecycle
        # command normally runs in the host venv (or its base Python on first setup).
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
        from .components import ECOSYSTEM
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        for key, location in {"pah": root, **sources}.items():
            path = location / "pyproject.toml"
            if not path.is_file():
                continue
            if not path.resolve().is_relative_to(location.resolve()):
                raise SharedBootstrapError(f"Dependency metadata escapes its source directory: {path}")
            try:
                with path.open("rb") as stream:
                    project = tomllib.load(stream).get("project", {})
                extra = ECOSYSTEM.component(key).package.default_extra
                groups = [(project.get("dependencies", []), "")]
                if extra:
                    groups.append((project.get("optional-dependencies", {}).get(extra, []), extra))
                for requirements, selected_extra in groups:
                    for raw in requirements:
                        req = Requirement(raw)
                        if canonicalize_name(req.name) != "pah-shared":
                            continue
                        if req.marker and not req.marker.evaluate({"extra": selected_extra}):
                            continue
                        if req.url:
                            raise SharedBootstrapError(f"{key}: direct PAH_Shared reference is not supported")
                        # Preserve conventional lower-bound-first order in diagnostics.
                        constraint = ",".join(str(spec) for spec in sorted(req.specifier, key=lambda spec: (not spec.operator.startswith(">"), str(spec))))
                        if constraint and constraint not in constraints:
                            constraints.append(constraint)
            except (OSError, ValueError, TypeError) as exc:
                raise SharedBootstrapError(f"{key}: invalid dependency metadata: {exc}") from exc
        return tuple(constraints)
    paths = [root / "pyproject.toml"]
    paths += [location / "pyproject.toml" for location in sources.values()]
    if "code_analyzer" in sources:
        paths.append(sources["code_analyzer"] / "requirements.txt")
    for path in paths:
        if not path.is_file():
            continue
        if not path.resolve().is_relative_to(path.parent.resolve()):
            raise SharedBootstrapError(f"Dependency metadata escapes its source directory: {path}")
        text = path.read_text(encoding="utf-8")
        for match in _REQUIREMENT.finditer(text):
            constraint = match.group(1).strip().rstrip(",")
            if constraint and constraint not in constraints:
                constraints.append(constraint)
    return tuple(constraints)


def _numbers(value: str) -> tuple[int, ...]:
    if not _VERSION.fullmatch(value):
        raise SharedBootstrapError(f"Unsupported PAH_Shared version {value!r}; expected a stable numeric version.")
    parts = [int(n) for n in value.split(".")]
    return tuple((parts + [0] * 4)[:4])


def satisfies_all(version: str, constraints: tuple[str, ...]) -> bool:
    """Evaluate the stable numeric version comparisons used by PAH packaging."""
    actual = _numbers(version)
    for spec in constraints:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            match = _CONSTRAINT.fullmatch(item)
            if match is None:
                raise SharedBootstrapError(
                    f"Unsupported pah-shared requirement {spec!r}; refusing to guess a compatible version."
                )
            op, expected_str = match.groups()
            expected = _numbers(expected_str)
            matched = {
                ">=": actual >= expected,
                "<=": actual <= expected,
                "==": actual == expected,
                "!=": actual != expected,
                ">": actual > expected,
                "<": actual < expected,
            }[op]
            if not matched:
                return False
    return True


def _source_version(source: Path) -> str | None:
    project_file = source / "pyproject.toml"
    if not project_file.is_file():
        return None
    in_project = False
    name: str | None = None
    version: str | None = None
    for raw in project_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_project = line == "[project]"
            continue
        if not in_project:
            continue
        match = re.fullmatch(r"(name|version)\s*=\s*['\"]([^'\"]+)['\"](?:\s*#.*)?", line)
        if match:
            if match.group(1) == "name":
                name = match.group(2)
            else:
                version = match.group(2)
    if name is None or name.lower().replace("_", "-") != "pah-shared":
        return None
    return version


def _sources(root: Path) -> tuple[Path, ...]:
    # Fail closed rather than using PAH-owned vendored copies.
    observation = resolve_source(root, "pah_shared")
    if observation.status == "missing":
        return ()
    try:
        return (require_source(root, "pah_shared"),)
    except SourceLocationError as exc:
        raise SharedBootstrapError(str(exc)) from exc


def _installed_version(python: Path, root: Path) -> str | None:
    # Use the target venv, never the Python interpreter executing this setup.
    result = subprocess.run(
        [str(python), "-I", "-c", "from importlib.metadata import version, PackageNotFoundError; "
         "\ntry: print(version('pah-shared'))\nexcept PackageNotFoundError: pass"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SharedBootstrapError(
            "Cannot inspect pah-shared in the PAH virtual environment: " + result.stderr.strip()
        )
    return result.stdout.strip() or None



def installed_source_error(python: Path, root: Path, source: Path, version: str) -> str | None:
    """Verify the actual target interpreter, not the source pointer or host process."""
    from .offline_provisioning import _offline_env
    snippet = """import json
from importlib.metadata import distribution
from pathlib import Path
from urllib.parse import urlparse, unquote
import pah_shared
info = json.loads(distribution('pah-shared').read_text('direct_url.json') or '{}')
url = urlparse(info.get('url', ''))
path = str(Path(unquote(url.path)).resolve()) if url.scheme == 'file' and url.netloc in ('', 'localhost') else None
print(json.dumps({'editable': info.get('dir_info', {}).get('editable') is True, 'source': path,
                  'import': str(Path(pah_shared.__file__).resolve()),
                  'runtime': getattr(pah_shared, '__version__', None)}))
"""
    result = subprocess.run([str(python), "-I", "-c", snippet], cwd=root, env=_offline_env(),
                            capture_output=True, text=True, check=False)
    if result.returncode:
        return "Cannot import installed PAH_Shared in the configured interpreter; reinstall from managed source."
    try:
        data = json.loads(result.stdout)
        if (not data['editable'] or data['source'] != str(source.resolve())
                or not Path(data['import']).is_relative_to(source.resolve()) or data['runtime'] != version):
            return "Installed PAH_Shared does not match the managed source and runtime version; install / reconcile required infrastructure."
    except (ValueError, TypeError, KeyError, AttributeError):
        return "Cannot verify installed PAH_Shared source identity; reconcile installation."
    return None


# These two assets are the SU-02 interactive graph-view contract required by
# ML_Lab and pyPIQUE consumers of pah-shared 0.4.x. A version-only check could
# silently accept an old wheel without either file.
_GRAPH_ASSETS = ("interactive_graph_view.mjs", "interactive_graph_view.css")


def _graph_assets_required(version: str) -> bool:
    return _numbers(version) >= _numbers("0.4.0")


def _source_missing_graph_assets(source: Path) -> tuple[str, ...]:
    static = source / "src" / "pah_shared" / "static"
    return tuple(name for name in _GRAPH_ASSETS if not (static / name).is_file())


def _installed_missing_graph_assets(python: Path, root: Path) -> tuple[str, ...]:
    """Check graph assets and runtime policy capability against selected source.

    Works for legacy editable installs as well as wheels. Independent
    activation also checks installed RECORD fingerprints.
    """
    import hashlib
    from .offline_provisioning import _offline_env
    source = resolve_source(root, "pah_shared")
    expected = {}
    if source.standalone_eligible:
        static = Path(source.resolved_path) / "src/pah_shared/static"
        for name in _GRAPH_ASSETS:
            path = static / name
            expected[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    from .shared_policy_probe import CAPABILITY, PROBE, contract_expectation
    snippet = PROBE + """import hashlib,json,sys
from importlib.metadata import version
from pathlib import Path
from pah_shared import static_asset
names, expected, policy_expected, policy_hash, capability = json.loads(sys.argv[1])
missing = []
for name in names:
    try:
        data = static_asset(name).read_bytes()
        if not data or (name in expected and hashlib.sha256(data).hexdigest() != expected[name]):
            missing.append(name)
    except (OSError, ValueError):
        missing.append(name)
# Legacy graph-only callers can still inspect old versions. Supported
# host readiness separately rejects versions below 0.4.1.
if tuple(int(part) for part in version('pah-shared').split('.')) >= (0, 4, 1):
    try:
        path = Path(verify_runtime_policy(policy_expected))
        if policy_hash is not None and hashlib.sha256(path.read_bytes()).hexdigest() != policy_hash:
            raise ValueError('Stale runtime policy reader')
    except (ImportError, AttributeError, OSError, ValueError, TypeError, KeyError):
        missing.append(capability)
print(json.dumps(missing))
"""
    policy_hash = None
    if source.standalone_eligible:
        policy_file = Path(source.resolved_path) / 'src/pah_shared/runtime_policy.py'
        policy_hash = hashlib.sha256(policy_file.read_bytes()).hexdigest() if policy_file.is_file() else 'missing'
    result = subprocess.run([str(python), "-I", "-c", snippet, json.dumps([_GRAPH_ASSETS, expected, contract_expectation(), policy_hash, CAPABILITY])],
                            cwd=root, env=_offline_env(), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SharedBootstrapError(
            "Cannot inspect PAH_Shared graph assets and runtime policy in the PAH environment: " + result.stderr.strip()
        )
    try:
        missing = json.loads(result.stdout)
        if not isinstance(missing, list) or any(item not in (*_GRAPH_ASSETS, CAPABILITY) for item in missing):
            raise ValueError("invalid static asset probe")
    except (ValueError, TypeError) as exc:
        raise SharedBootstrapError("Invalid PAH_Shared static asset probe output") from exc
    return tuple(missing)

def bootstrap_pah_shared(
    root: Path,
    python: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]],
    source: Path | None = None,
    constraints: tuple[str, ...] | None = None,
) -> str | None:
    """Reconcile PAH_Shared with checked-out source, or validate installed wheel.

    PAH does not fetch private repositories here. Source sync is a separate
    explicit update action. Reinstalling a local editable checkout on each
    setup/update is intentional: a package can gain browser files with NO
    change to its Python distribution version, and pip's old wheel may be stale.
    """
    constraints = declared_constraints(root) if constraints is None else constraints
    if not constraints:
        return None
    installed = _installed_version(python, root)
    candidates: list[str] = []
    if source is not None:
        try:
            if require_source(root, "pah_shared") != source.resolve():
                raise SharedBootstrapError("PAH_Shared source changed before bootstrap")
        except SourceLocationError as exc:
            raise SharedBootstrapError(str(exc)) from exc
    for source in ((source,) if source is not None else _sources(root)):
        version = _source_version(source)
        if version is None:
            continue
        candidates.append(f"{source} ({version})")
        if not satisfies_all(version, constraints):
            continue
        if _graph_assets_required(version):
            missing = _source_missing_graph_assets(source)
            if missing:
                raise SharedBootstrapError(
                    f"Compatible PAH_Shared checkout {source} is incomplete: missing "
                    f"{', '.join(missing)}. Apply the SU-02 source update or pull "
                    "the completed PAH_Shared commit, then rerun setup/update."
                )
        print(f"Reconciling PAH_Shared {version} from local source: {source}")
        run(
            [python, "-m", "pip", "install", "--no-index", "--no-deps", "--no-build-isolation", "-e", source],
            cwd=root,
        )
        installed = _installed_version(python, root)
        if installed is None or installed != version or not satisfies_all(installed, constraints):
            raise SharedBootstrapError(
                "PAH_Shared installation did not satisfy the declared requirements: "
                f"{', '.join(constraints)}; found {installed or 'none'}."
            )
        problem = installed_source_error(python, root, source, version)
        if problem:
            raise SharedBootstrapError(problem)
        if _graph_assets_required(installed):
            missing = _installed_missing_graph_assets(python, root)
            if missing:
                raise SharedBootstrapError(
                    f"PAH environment has missing, stale or inaccessible shared capabilities: {', '.join(missing)}. "
                    "Check the installed pah_shared import path and rebuild the local distribution."
                )
        return installed

    # An installed wheel alone is not evidence of an up-to-date source checkout.
    # Refuse it rather than silently reusing potentially stale browser assets.
    available = ", ".join(candidates) if candidates else "no installable local source found"
    raise SharedBootstrapError(
        "PAH_Shared has no compatible local source satisfying PAH/pyPIQUE requirements. "
        f"Constraints: {', '.join(constraints)}. Available: {available}; "
        f"installed: {installed or 'none'}. "
        "Update or acquire the managed modules/PAH_Shared checkout, then reinstall. "
        "The vendored 0.3 snapshot cannot satisfy the 0.4 graph-view contract."
    )
