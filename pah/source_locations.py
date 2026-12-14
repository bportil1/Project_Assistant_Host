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
from .source_classification import SourceObservation, inspect_source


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
    if not path.exists() and not path.is_symlink():
        return {}
    if not path.is_file():
        raise SourceLocationError(f"Source-location config is not a readable file: {path}")
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate configuration key: {key}")
            result[key] = value
        return result

    try:
        raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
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
        # Keep the original path, even if stale, nested, or a symlink. The
        # canonical classifier, not metadata discovery, decides eligibility.
        return Path(unquote(url.path))
    except (metadata.PackageNotFoundError, OSError, ValueError, TypeError, AttributeError):
        return None


def _source_candidate(root: Path, key: str, fallback: str | Path | None = None) -> tuple[Path, str]:
    """Select exactly one candidate; never substitute a lower-priority source
    after an invalid selection. Fallback is a legacy path-projection argument.
    """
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
    # Existing invalid files and dangling symlinks are evidence, not absence.
    if default.exists() or default.is_symlink():
        return default, "default"
    editable = _editable_install_path(root, key)
    return (editable, "editable_metadata") if editable is not None else (default, "default")


def source_path(root: Path, key: str, fallback: str | Path | None = None) -> Path:
    """Legacy location projection ONLY; not a validation or execution gate.

    Existing consumers migrate in 03B/03C/05. New consumers must use
    resolve_source and require_source rather than checking Path.exists().
    """
    candidate, origin = _source_candidate(root.resolve(), key, fallback)
    # Discovery now retains invalid editable candidates for diagnostics. Do not
    # expose those newly retained paths to legacy install/update consumers.
    if origin == "editable_metadata":
        observation = inspect_source(root, key, candidate, origin=origin)
        if not observation.standalone_eligible:
            raise SourceLocationError(f"{key}: {observation.diagnostic}")
    return candidate.resolve()


def resolve_source(root: Path, key: str) -> SourceObservation:
    """Resolve and classify the manifest-owned candidate without side effects.

    Unlike source_path, unknown IDs fail closed and caller-specific fallback
    paths cannot override the canonical manifest location.
    """
    try:
        component = ECOSYSTEM.component(key)
    except KeyError as exc:
        raise SourceLocationError(f"Unknown component: {key!r}") from exc
    if component.role == "companion":
        return inspect_source(root, component.key, None, origin="unresolved")
    try:
        path, origin = _source_candidate(root.resolve(), component.key)
    except (OSError, RuntimeError, ValueError) as exc:
        return SourceObservation(component.key, "resolution_error", None, None,
                                 "unknown", "unverified", str(exc),
                                 component.package.distribution if component.package else None)
    return inspect_source(root, component.key, path, origin=origin)


def inspect_resolved_source(root: Path, key: str) -> SourceObservation:
    """Compatibility name for the canonical validated resolver."""
    return resolve_source(root, key)


def require_source(root: Path, key: str, *, git_only: bool = False) -> Path:
    """Require a fresh eligible standalone observation, optionally Git-only.

    This verifies location and static identity, not provenance, dependency
    readiness or authorization. Mutation callers must recheck their own
    operation-specific preconditions immediately before executing.
    """
    observation = resolve_source(root, key)
    if not observation.standalone_eligible or observation.resolved_path is None:
        raise SourceLocationError(f"{observation.component_id}: {observation.status} ({observation.origin}): {observation.diagnostic}")
    if git_only and observation.source_kind != "git":
        raise SourceLocationError(f"{observation.component_id}: independent Git checkout required; found {observation.source_kind}.")
    return Path(observation.resolved_path)


def source_snapshot(root: Path) -> dict:
    """Read-only per-component observations; not a transactional filesystem lock."""
    observations = [resolve_source(root, key).to_dict() for key in ECOSYSTEM.components]
    return {"schema": "pah-source-snapshot@1", "host_root": str(root.resolve()),
            "components": observations, "installation_verified": False,
            "execution_authorized": False}


def validate_editable_entry_point(root: Path, entry_point) -> None:
    """Check known owner editable metadata before loading its entry point.

    Wheels, non-editable installs and third-party extension distributions are
    not required to have standalone sources. This is not an import sandbox.
    """
    from urllib.parse import unquote, urlparse
    from .source_classification import _canonical_distribution
    distribution = getattr(entry_point, "dist", None)
    if distribution is None:
        return
    name = distribution.metadata.get("Name")
    if not isinstance(name, str):
        return
    component = next((c for c in _SOURCE_COMPONENTS
                      if _canonical_distribution(c.package.distribution) == _canonical_distribution(name)), None)
    if component is None:
        return
    try:
        raw = distribution.read_text("direct_url.json")
        if raw is None:
            return
        info = json.loads(raw)
        if not isinstance(info, dict) or not isinstance(info.get("dir_info", {}), dict):
            raise ValueError("invalid direct_url.json")
        editable = info.get("dir_info", {}).get("editable", False)
        if not isinstance(editable, bool):
            raise ValueError("invalid editable indicator")
        if not editable:
            return
        url = urlparse(info.get("url", ""))
        if url.scheme != "file" or url.netloc not in {"", "localhost"} or url.query or url.fragment:
            raise ValueError("editable install must identify a local directory")
        observation = inspect_source(root, component.key, Path(unquote(url.path)), origin="installed_editable")
        if not observation.standalone_eligible:
            raise SourceLocationError(observation.diagnostic)
        # Explicit source precedence matters even when another valid editable
        # checkout remains installed. Never load the wrong checkout silently.
        if require_source(root, component.key) != Path(observation.resolved_path):
            raise SourceLocationError("installed editable source differs from selected source")
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        raise SourceLocationError(f"{component.key}: editable entry point blocked: {exc}") from exc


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
    _write_settings(root, settings)
    return selected


def _write_settings(root: Path, settings: dict[str, str]) -> None:
    """Publish the existing version-one registry without rewriting source trees."""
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


def source_configuration(root: Path) -> dict:
    """Read-only configuration view; source validity is not runtime readiness."""
    try:
        saved = _settings(root)
        error = None
    except SourceLocationError as exc:
        saved, error = {}, str(exc)
    records = []
    for key, component in ECOSYSTEM.components.items():
        observation = resolve_source(root, key).to_dict()
        override = _env_override(key) if key in KNOWN_KEYS else None
        records.append({**observation, "label": component.label,
                        "saved_path": saved.get(key), "environment_override": override,
                        "editable": key in KNOWN_KEYS and not override and error is None})
    return {"schema": "pah-source-configuration@1", "host_root": str(root.resolve()),
            "config_path": str(config_file(root)), "configuration_error": error,
            "components": records, "installation_verified": False,
            "execution_authorized": False}


def _portable_base(base: Path) -> Path:
    base = base.expanduser()
    if not base.is_absolute() or not base.is_dir():
        raise SourceLocationError("Provide an existing absolute portable base directory.")
    return base.resolve()


def _portable_relative(key: str, raw: str) -> str:
    if (key not in KNOWN_KEYS or not isinstance(raw, str) or not raw
            or any(part in {"", ".", ".."} for part in raw.split("/"))
            or "\\" in raw or ":" in raw or any(ord(char) < 32 for char in raw)):
        raise SourceLocationError(f"Invalid portable relative mapping for {key!r}.")
    return raw


def export_portable_sources(root: Path, base: Path) -> dict:
    """Export saved mappings only; never capture environment or inferred paths."""
    base = _portable_base(base)
    mappings = {}
    for key, raw in sorted(_settings(root).items()):
        path = validate_source_path(root, key, raw)
        if path == base or not path.is_relative_to(base):
            raise SourceLocationError(f"{key}: saved source must be a strict descendant of the portable base.")
        mappings[key] = _portable_relative(key, path.relative_to(base).as_posix())
    return {"schema": "pah-portable-sources@1", "sources": mappings}


def _read_portable(path: Path) -> dict:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SourceLocationError(f"Duplicate portable key: {key}")
            result[key] = value
        return result
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except (OSError, ValueError) as exc:
        raise SourceLocationError(f"Invalid portable source document: {exc}") from exc


def import_portable_sources(root: Path, document: dict, base: Path, *, apply: bool = False) -> dict:
    """Preview or merge validated relative mappings into the existing registry.

    No source directories are created or moved. Unlisted mappings are preserved.
    """
    base = _portable_base(base)
    if (not isinstance(document, dict) or set(document) != {"schema", "sources"}
            or document["schema"] != "pah-portable-sources@1"
            or not isinstance(document["sources"], dict)):
        raise SourceLocationError("Invalid portable source schema.")
    settings = dict(_settings(root))
    changes = []
    for key, raw in sorted(document["sources"].items()):
        _portable_relative(key, raw)
        if _env_override(key):
            raise SourceLocationError(f"Environment override for {key} is active; remove it before importing.")
        candidate = base / raw
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise SourceLocationError(f"{key}: portable mapping cannot be resolved: {exc}") from exc
        if resolved == base or not resolved.is_relative_to(base):
            raise SourceLocationError(f"{key}: portable mapping escapes the selected base.")
        selected = validate_source_path(root, key, str(candidate))
        if selected != resolved or not selected.is_relative_to(base):
            raise SourceLocationError(f"{key}: source changed during portable mapping validation.")
        changes.append({"component_id": key, "previous_path": settings.get(key), "selected_path": str(selected)})
        settings[key] = str(selected)
    if apply and changes:
        _write_settings(root, settings)
    return {"schema": "pah-portable-source-import@1", "base": str(base),
            "applied": bool(apply), "changes": changes, "installation_verified": False}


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
    actions.add_parser("snapshot", help="Observe all declared component sources (JSON)")
    actions.add_parser("configuration", help="Show saved and effective source locations (JSON)")
    export_parser = actions.add_parser("export-portable", help="Export saved mappings relative to an explicit base")
    export_parser.add_argument("--base", type=Path, required=True)
    import_parser = actions.add_parser("import-portable", help="Preview or merge portable mappings")
    import_parser.add_argument("document", type=Path)
    import_parser.add_argument("--base", type=Path, required=True)
    import_parser.add_argument("--apply", action="store_true", help="Save all validated mappings; default is preview")
    required_parser = actions.add_parser("require", help="Print a validated standalone source path, or fail")
    required_parser.add_argument("key", choices=sorted(set(ECOSYSTEM.components) | set(ECOSYSTEM.aliases)))
    required_parser.add_argument("--git-only", action="store_true", help="Require an independent Git checkout")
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
            git_parser.add_argument("--allow-network", action="store_true", help="Deprecated; host external policy controls permission")
            git_parser.add_argument("--register", action="store_true")
    reset_parser = actions.add_parser("reset", help="Remove a saved source location")
    reset_parser.add_argument("key", choices=sorted(KNOWN_KEYS))
    args = parser.parse_args(argv)
    try:
        if args.action == "configuration":
            print(json.dumps(source_configuration(args.root), indent=2, sort_keys=True))
        elif args.action == "export-portable":
            print(json.dumps(export_portable_sources(args.root, args.base), indent=2, sort_keys=True))
        elif args.action == "import-portable":
            print(json.dumps(import_portable_sources(args.root, _read_portable(args.document), args.base, apply=args.apply), indent=2, sort_keys=True))
        elif args.action == "snapshot":
            print(json.dumps(source_snapshot(args.root), indent=2, sort_keys=True))
        elif args.action == "require":
            print(require_source(args.root, args.key, git_only=args.git_only))
        elif args.action == "inspect":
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
            print(f"{args.key}: saved mapping cleared; normal discovery resumes (source unchanged)")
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
