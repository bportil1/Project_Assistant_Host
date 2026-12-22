"""Refresh an extracted managed source from a local ZIP, retaining the old tree.

This operation never updates Git checkouts or installs packages. Stop PAH and
its applications first. A subsequent managed setup reconciles the environment.
"""
import argparse
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from .core.file_locking import interprocess_lock
from .managed_installation_state import _publish, read_state
from .managed_lifecycle import installation_lock
from .source_acquisition import acquire_zip, _publish_new
from .source_classification import inspect_source, managed_source_path
from .source_locations import KNOWN_KEYS, resolve_source, SourceLocationError


def refresh_zip(root, key, archive):
    root = Path(root).resolve()
    archive = Path(archive).expanduser().resolve(strict=True)
    if key not in KNOWN_KEYS:
        raise SourceLocationError("Unknown managed source.")
    with installation_lock(root), interprocess_lock(root / ".pah" / "acquisition-execution.lock"):
        current = resolve_source(root, key)
        if not current.standalone_eligible or current.source_kind != "extracted":
            raise SourceLocationError("Refresh requires an existing extracted source. Use managed Git updates for Git checkouts.")
        state = read_state(root)
        target = managed_source_path(root, key)
        if target.is_symlink() or (target / ".git").exists() or (target / ".git").is_symlink():
            raise SourceLocationError("Refusing to replace a linked or Git source.")
        # Validate the complete archive independently before touching the current
        # source. No project code is executed during extraction.
        with tempfile.TemporaryDirectory(prefix="pah-zip-validation-") as scratch:
            temporary_root = Path(scratch)
            extracted = managed_source_path(temporary_root, key)
            acquire_zip(temporary_root, key, archive, extracted)
            with tempfile.TemporaryDirectory(prefix=".pah-acquire-", dir=target.parent) as stage_dir:
                stage = Path(stage_dir) / "source"
                shutil.copytree(extracted, stage)
                check = inspect_source(root, key, stage, managed_staging=True)
                if not check.standalone_eligible:
                    raise SourceLocationError(check.diagnostic)
                if resolve_source(root, key) != current:
                    raise SourceLocationError("Current source identity changed during validation.")
                backups = target.parent / ".pah-source-backups"
                if backups.is_symlink() or (backups.exists() and not backups.is_dir()):
                    raise SourceLocationError("Invalid source backup directory.")
                backups.mkdir(mode=0o700, exist_ok=True)
                backup = backups / (key + "-" + uuid4().hex)
                os.rename(target, backup)
                try:
                    _publish_new(stage, target)
                except BaseException:
                    # Do not overwrite a destination created concurrently.
                    if not target.exists() and not target.is_symlink():
                        os.rename(backup, target)
                    raise
        if key == "pah_shared":
            state["receipts"].clear()
        else:
            for owner in (key, "pah"):
                state["receipts"].pop(owner, None)
        _publish(root, state)
        return {"source": str(target), "backup": str(backup), "next": "Run managed setup to reconcile packages."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("component", choices=sorted(KNOWN_KEYS))
    parser.add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    try:
        result = refresh_zip(args.root, args.component, args.archive)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Source refresh failed: {exc}\n")
    for key, value in result.items():
        print(f"{key} {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
