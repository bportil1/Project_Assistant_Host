"""Explicit acquisition intent, never source ownership or network authorization.

No discovery scans the filesystem beyond the selected component candidates.
The source-location registry remains the sole persistent checkout mapping.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from .components import ECOSYSTEM
from .core.file_locking import interprocess_lock
from .source_classification import inspect_source
from .source_locations import KNOWN_KEYS, SOURCE_NAMES, SourceLocationError, resolve_source

SCHEMA = "pah-acquisition-settings@1"


def settings_path(root: Path) -> Path:
    return root.resolve() / ".pah" / "acquisition_settings.json"


def _key(key: str) -> None:
    if key not in KNOWN_KEYS:
        raise SourceLocationError("Only managed standalone application/infrastructure keys are configurable.")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SourceLocationError("Duplicate acquisition settings key.")
        result[key] = value
    return result


def _entry(remote, branch):
    from .source_clone import _transport, _validate_branch
    if not isinstance(remote, str) or (branch is not None and not isinstance(branch, str)):
        raise SourceLocationError("Provide an explicit remote string and optional branch/tag string.")
    _, normalized = _transport(remote)
    _validate_branch(branch)
    return {"remote": normalized, "branch": branch}


def read_settings(root: Path) -> dict:
    path = settings_path(root)
    if not path.exists() and not path.is_symlink():
        return {}
    try:
        if path.is_symlink() or not path.is_file():
            raise SourceLocationError("Acquisition settings must be a regular local file.")
        raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if not isinstance(raw, dict) or set(raw) != {"schema", "remotes"} or raw["schema"] != SCHEMA or not isinstance(raw["remotes"], dict):
            raise SourceLocationError("Unsupported acquisition settings format.")
        result = {}
        for key, entry in raw["remotes"].items():
            _key(key)
            if not isinstance(entry, dict) or set(entry) != {"remote", "branch"}:
                raise SourceLocationError("Invalid acquisition settings entry.")
            result[key] = _entry(entry["remote"], entry["branch"])
        return result
    except (OSError, ValueError, RuntimeError) as exc:
        # Do not echo malformed file contents (which may include credentials).
        raise SourceLocationError("Invalid acquisition settings; inspect or repair the local settings file before retrying.") from exc


def configure_remote(root: Path, key: str, remote: str | None, branch: str | None = None) -> dict:
    """Explicit save/clear only. Never test the remote or create a checkout."""
    _key(key)
    if remote is None and branch is not None:
        raise SourceLocationError("A branch cannot be saved without a remote.")
    entry = None if remote is None else _entry(remote, branch)
    path = settings_path(root)
    with interprocess_lock(path.with_suffix(".lock")):
        entries = read_settings(root)
        if entry is None:
            entries.pop(key, None)
        else:
            entries[key] = entry
        temp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".acquisition-", delete=False) as stream:
                temp = Path(stream.name)
                os.chmod(temp, 0o600)
                json.dump({"schema": SCHEMA, "remotes": entries}, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return {"component_id": key, "saved": entry, "execution_authorized": False}


def acquisition_configuration(root: Path) -> dict:
    """Describe saved intent and source eligibility without probing remotes."""
    from .source_clone import _remote_selection, _plan_selected
    entries = read_settings(root)
    rows = []
    for key in sorted(KNOWN_KEYS):
        observation = resolve_source(root, key)
        override = os.environ.get(f"PAH_CLONE_URL_{key.upper()}", "").strip()
        saved = entries.get(key)
        effective = None
        error = None
        try:
            if override or saved:
                effective = _remote_selection(root, key, settings=entries)
        except (SourceLocationError, OSError, RuntimeError):
            error = "Invalid effective remote or branch configuration."
        plan = None
        if not observation.standalone_eligible and observation.source_kind == "missing" and effective is not None:
            try:
                plan = _plan_selected(root, key, effective, None, register_preview=True)
            except (SourceLocationError, OSError, RuntimeError) as exc:
                error = str(exc)
        rows.append({"component_id": key, "label": ECOSYSTEM.component(key).label,
                     "saved": saved, "effective": effective, "source": observation.to_dict(),
                     "reuse_existing": observation.standalone_eligible, "plan": plan,
                     "diagnostic": error, "execution_authorized": False})
    return {"schema": SCHEMA, "components": rows, "execution_authorized": False}


def preview_clone(root: Path, payload: object) -> dict:
    """Strict browser-facing planning contract. No mutation or permission grant."""
    from .source_clone import plan_clone
    if (not isinstance(payload, dict) or set(payload) != {"key", "remote", "branch", "destination"}
            or not isinstance(payload["key"], str)
            or any(payload[field] is not None and not isinstance(payload[field], str)
                   for field in ("remote", "branch", "destination"))):
        raise SourceLocationError("Provide key, remote, branch and destination (null to use configured defaults).")
    key = payload["key"]
    _key(key)
    source = resolve_source(root, key)
    if source.standalone_eligible:
        raise SourceLocationError("Valid standalone source already available; reuse it instead of cloning.")
    if source.source_kind != "missing":
        raise SourceLocationError("Invalid selected source; resolve the source configuration before acquisition.")
    plan = plan_clone(root, key, remote=payload["remote"], branch=payload["branch"],
                      destination=Path(payload["destination"]) if payload["destination"] is not None else None,
                      register_preview=True)
    return plan


def discover_at(root: Path, base: Path) -> dict:
    """Inspect exact manifest-named children of one explicitly selected directory."""
    base = base.expanduser()
    if not base.is_absolute() or not base.is_dir():
        raise SourceLocationError("Discovery base must be an existing absolute directory.")
    base = base.resolve()
    rows = []
    for key in sorted(KNOWN_KEYS):
        candidate = base / SOURCE_NAMES[key]
        # Do not follow an arbitrary symlink outside the selected discovery base.
        try:
            contained = candidate.resolve().is_relative_to(base)
        except (OSError, RuntimeError, ValueError):
            contained = False
        if not contained:
            rows.append({"component_id": key, "candidate": str(candidate), "standalone_eligible": False,
                         "status": "invalid", "diagnostic": "Candidate escapes selected discovery base or cannot be resolved.", "execution_authorized": False})
        else:
            rows.append(inspect_source(root, key, candidate, origin="explicit_discovery").to_dict())
    return {"schema": "pah-acquisition-discovery@1", "base": str(base), "components": rows,
            "execution_authorized": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    save = sub.add_parser("set")
    save.add_argument("key", choices=sorted(KNOWN_KEYS))
    save.add_argument("remote")
    save.add_argument("--branch")
    clear = sub.add_parser("clear")
    clear.add_argument("key", choices=sorted(KNOWN_KEYS))
    discover = sub.add_parser("discover")
    discover.add_argument("--base", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            result = acquisition_configuration(args.root)
        elif args.action == "discover":
            result = discover_at(args.root, args.base)
        elif args.action == "set":
            result = configure_remote(args.root, args.key, args.remote, args.branch)
        else:
            result = configure_remote(args.root, args.key, None)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
