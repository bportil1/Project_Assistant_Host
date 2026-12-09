"""Local standalone source locations shared by PAH setup, diagnostics, and Git UI.

No discovery invokes Git remotes, downloads source, or modifies module checkouts.
Locations are saved in PAH's ignored .pah/ state directory, never in modules/.
"""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile

from .components import ECOSYSTEM, GitComponent, PythonComponent


class SourceLocationError(ValueError):
    pass


# Preserve standalone registry semantics: host and unresolved companion are
# not configurable application source paths. All names come from the manifest.
_SOURCE_COMPONENTS = tuple(c for role in ("application", "infrastructure")
                           for c in ECOSYSTEM.components.values() if c.role == role)
KNOWN_KEYS = frozenset(c.key for c in _SOURCE_COMPONENTS)
SOURCE_NAMES = {c.key: c.repository_name for c in _SOURCE_COMPONENTS}
DISTRIBUTIONS = {c.key: c.package.distribution for c in _SOURCE_COMPONENTS}


def config_file(root: Path) -> Path:
    return root.resolve() / ".pah" / "source_locations.json"


def _settings(root: Path) -> dict[str, str]:
    path = config_file(root)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceLocationError(f"Invalid PAH source-location config at {path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("sources"), dict):
        raise SourceLocationError(f"Invalid source-location config format: {path}")
    items = raw["sources"]
    if any(key not in KNOWN_KEYS or not isinstance(value, str) or not value.strip() for key, value in items.items()):
        raise SourceLocationError(f"Invalid source-location mapping in {path}")
    return items


def _env_override(key: str) -> str | None:
    if key == "pah_shared":
        return os.environ.get("PAH_SHARED_SOURCE") or os.environ.get("PAH_SOURCE_PAH_SHARED")
    return os.environ.get("PAH_SOURCE_" + key.upper())


def _editable_install_path(root: Path, key: str) -> Path | None:
    """Find a matching local editable install via PEP 610 metadata only.

    Wheel installs do not identify a source checkout; do not invent one. The
    current process must use the PAH Python environment for accurate lookup.
    """
    from importlib import metadata
    from urllib.parse import unquote, urlparse
    dist_name = DISTRIBUTIONS.get(key)
    if not dist_name:
        return None
    try:
        record = metadata.distribution(dist_name).read_text("direct_url.json")
        if not record:
            return None
        info = json.loads(record)
        if info.get("dir_info", {}).get("editable") is not True:
            return None
        url = urlparse(info.get("url", ""))
        if url.scheme != "file" or url.netloc not in {"", "localhost"}:
            return None
        candidate = Path(unquote(url.path)).resolve()
        if not _not_embedded(root, candidate):
            return None
        if not candidate.is_dir() or not ((candidate / "pyproject.toml").is_file() or (candidate / "setup.py").is_file()):
            return None
        git_top = _git_top(candidate)
        if git_top is not None and git_top != candidate:
            return None
        return candidate
    except (metadata.PackageNotFoundError, OSError, ValueError, TypeError, AttributeError):
        return None


def _source_candidate(root: Path, key: str, fallback: str | Path | None = None) -> tuple[Path, str]:
    """Select a candidate using the existing precedence, retaining its origin."""
    if key not in KNOWN_KEYS:
        return (root / fallback if fallback is not None else root).expanduser(), "host_or_fallback"
    override = _env_override(key)
    if override:
        return Path(override).expanduser(), "environment"
    specified = _settings(root).get(key)
    if specified:
        return Path(specified).expanduser(), "saved"
    if fallback is None:
        fallback = root.parent / SOURCE_NAMES[key]
    default = (root / fallback).expanduser()
    if default.is_dir():
        return default, "default"
    editable = _editable_install_path(root, key)
    return (editable, "editable_metadata") if editable is not None else (default, "default")


def source_path(root: Path, key: str, fallback: str | Path | None = None) -> Path:
    """Resolve a configured source, or an adjacent default. Never scan user files."""
    return _source_candidate(root.resolve(), key, fallback)[0].resolve()


def inspect_resolved_source(root: Path, key: str):
    """Read-only classification of the same candidate used by legacy resolution.

    Registration/installer enforcement is migrated separately in 02B/03A.
    """
    from .source_classification import inspect_source
    component = ECOSYSTEM.component(key)
    if component.role == "companion":
        return inspect_source(root, component.key, None, origin="unresolved")
    path, origin = _source_candidate(root.resolve(), component.key)
    return inspect_source(root, component.key, path, origin=origin)


def _not_embedded(root: Path, path: Path) -> bool:
    resolved_root = root.resolve()
    return path != resolved_root and resolved_root not in path.parents and "modules" not in path.parts


def _git_top(path: Path) -> Path | None:
    import subprocess
    try:
        result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True, check=False)
    except (OSError, ValueError):
        return None
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 and result.stdout.strip() else None


def validate_source_path(root: Path, key: str, raw_path: str) -> Path:
    """Require the canonical static identity and standalone ownership observation."""
    from .source_classification import inspect_source
    if key not in KNOWN_KEYS:
        raise SourceLocationError(f"Unrecognized standalone component: {key}")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise SourceLocationError("Provide a nonempty absolute source directory.")
    observation = inspect_source(root, key, raw_path)
    if observation.source_kind == "prohibited":
        raise SourceLocationError("Source must be outside PAH and outside embedded modules/: " + observation.diagnostic)
    if not observation.standalone_eligible:
        raise SourceLocationError(observation.diagnostic)
    return Path(observation.resolved_path)


def configure_source(root: Path, key: str, path: str | None) -> Path | None:
    """Persist or clear one location atomically. No files outside host state change."""
    if key not in KNOWN_KEYS:
        raise SourceLocationError(f"Unrecognized standalone component: {key}")
    if _env_override(key):
        raise SourceLocationError(f"Environment override for {key} is active; remove it before editing the saved location.")
    selected = validate_source_path(root, key, path) if path is not None else None
    settings = dict(_settings(root))
    if selected is not None:
        settings[key] = str(selected)
    else:
        settings.pop(key, None)
    output = config_file(root)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, prefix=".source-locations-", delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            json.dump({"version": 1, "sources": settings}, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return selected


def resolved_python_component(root: Path, component: PythonComponent) -> PythonComponent:
    if component.key == "pah" or component.key not in KNOWN_KEYS:
        return component
    actual = source_path(root, component.key, component.path)
    if actual == (root / component.path).resolve():
        return component
    extras = component.install_spec[len(component.path):] if component.install_spec.startswith(component.path) else ""
    return replace(component, path=str(actual), install_spec=str(actual) + extras)


def resolved_git_component(root: Path, component: GitComponent) -> GitComponent:
    if component.key not in KNOWN_KEYS:
        return component
    actual = source_path(root, component.key, component.path)
    if actual == (root / component.path).resolve():
        return component
    return replace(component, path=str(actual))


def main(argv: list[str] | None = None) -> int:
    """Offline CLI for configuring source locations before the PAH UI is usable."""
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="PAH standalone source locations and explicit acquisition")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="PAH source checkout")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="Show resolved source directories")
    inspect_parser = actions.add_parser("inspect", help="Classify a source without modifying it (JSON)")
    inspect_parser.add_argument("key", choices=sorted(set(ECOSYSTEM.components) | set(ECOSYSTEM.aliases)))
    inspect_parser.add_argument("--path", type=Path, help="Inspect an explicit candidate instead of resolving it")
    inspect_parser.add_argument("--bundle-root", type=Path, help="Proposed bundle context; never grants install eligibility")
    set_parser = actions.add_parser("set", help="Choose an existing standalone source (ZIP or Git)")
    set_parser.add_argument("key", choices=sorted(KNOWN_KEYS))
    set_parser.add_argument("path")
    archive_parser = actions.add_parser("acquire-zip", help="Validate and extract a local ZIP into a new standalone directory")
    archive_parser.add_argument("key", choices=sorted(KNOWN_KEYS))
    archive_parser.add_argument("archive", type=Path)
    archive_parser.add_argument("--destination", type=Path, required=True)
    archive_parser.add_argument("--register", action="store_true", help="Also save the validated new source location")
    for action in ("plan-clone", "acquire-git"):
        git_parser = actions.add_parser(action, help="Plan or explicitly acquire one Git source")
        git_parser.add_argument("key", choices=sorted(KNOWN_KEYS))
        git_parser.add_argument("--remote", help="Explicit remote; alternatively use PAH_CLONE_URL_<KEY>")
        git_parser.add_argument("--branch", help="Requested branch/tag; otherwise use remote HEAD")
        git_parser.add_argument("--destination", type=Path, help="New absolute destination; defaults to resolved candidate")
        if action == "acquire-git":
            git_parser.add_argument("--allow-network", action="store_true")
            git_parser.add_argument("--register", action="store_true")
    reset_parser = actions.add_parser("reset", help="Remove a saved source location")
    reset_parser.add_argument("key", choices=sorted(KNOWN_KEYS))
    args = parser.parse_args(argv)
    try:
        if args.action == "inspect":
            from .source_classification import inspect_source
            if args.bundle_root is not None and args.path is None:
                parser.error("--bundle-root requires --path")
            observation = (inspect_source(args.root, args.key, args.path, bundle_root=args.bundle_root)
                           if args.path is not None else inspect_resolved_source(args.root, args.key))
            print(json.dumps(observation.to_dict(), indent=2, sort_keys=True))
        elif args.action in {"plan-clone", "acquire-git"}:
            from .source_clone import plan_clone, acquire_git
            options = dict(remote=args.remote, branch=args.branch, destination=args.destination)
            result = (plan_clone(args.root, args.key, **options) if args.action == "plan-clone"
                      else acquire_git(args.root, args.key, **options, allow_network=args.allow_network, register=args.register))
            print(json.dumps(result, indent=2, sort_keys=True))
        elif args.action == "acquire-zip":
            from .source_acquisition import acquire_zip
            result = acquire_zip(args.root, args.key, args.archive, args.destination, register=args.register)
            print(json.dumps(result, indent=2, sort_keys=True))
        elif args.action == "set":
            selected = configure_source(args.root, args.key, args.path)
            print(f"{args.key}: {selected} (configuration saved; source unchanged)")
        elif args.action == "reset":
            configure_source(args.root, args.key, None)
            print(f"{args.key}: reset to the sibling default (source unchanged)")
        else:
            for key in sorted(KNOWN_KEYS):
                observation = inspect_resolved_source(args.root, key)
                print(f"{key:<19} {observation.source_kind + ' / ' + observation.status:<28} {observation.resolved_path or observation.candidate or '—'}")
                if not observation.standalone_eligible:
                    print(f"  {observation.diagnostic}")
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
