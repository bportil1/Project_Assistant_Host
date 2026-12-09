"""Explicit, local-only ZIP acquisition. Never execute archived project code."""
from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import zipfile
import zlib

from .source_classification import _git_root, inspect_source
from .source_locations import (KNOWN_KEYS, SourceLocationError, _env_override,
                               _settings, configure_source, validate_source_path)


class AcquisitionError(SourceLocationError):
    """Local acquisition refused or failed."""


def _destination(root: Path, destination: Path) -> Path:
    raw = destination.expanduser()
    if not raw.is_absolute():
        raise AcquisitionError("Destination must be an absolute path.")
    if raw.exists() or raw.is_symlink():
        raise AcquisitionError(f"Destination already exists; will not overwrite: {raw}")
    try:
        target = raw.resolve()
        host = root.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise AcquisitionError(f"Cannot resolve destination: {exc}") from exc
    if "modules" in raw.parts or "modules" in target.parts or target == host or host in target.parents or raw == host or host in raw.parents:
        raise AcquisitionError("Destination must be outside PAH and embedded modules/.")
    if not target.parent.is_dir():
        raise AcquisitionError("Destination parent must be an existing directory.")
    state, _, detail = _git_root(target.parent)
    if state != "non_git":
        raise AcquisitionError("Destination parent is inside a Git checkout or ownership is unverified: " + detail)
    return target


def _members(archive: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]]:
    """Validate the entire name/type graph before writing any archive member."""
    result = []
    # Include implicit parents so file/directory and case aliases cannot collide.
    nodes: dict[tuple[str, ...], tuple[tuple[str, ...], bool]] = {}
    explicit: set[tuple[str, ...]] = set()
    for info in archive.infolist():
        name = info.orig_filename
        is_dir = info.is_dir()
        parts = tuple(name.removesuffix("/").split("/"))
        if (not name or "\x00" in name or "\\" in name or
                any(not p or p in {".", ".."} or p.endswith((".", " ")) or
                    any(ord(c) < 32 or c in ':<>"|?*' for c in p) or
                    p.casefold() == ".git" or
                    re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", p.split(".")[0])
                    for p in parts)):
            raise AcquisitionError(f"Unsafe ZIP member path: {name!r}")
        mode = (info.external_attr >> 16) & 0xFFFF
        kind = stat.S_IFMT(mode)
        if kind not in {0, stat.S_IFDIR if is_dir else stat.S_IFREG}:
            raise AcquisitionError(f"Unsupported ZIP member type (links/devices prohibited): {name!r}")
        if info.flag_bits & 1:
            raise AcquisitionError(f"Encrypted ZIP member is unsupported: {name!r}")
        if is_dir and info.file_size:
            raise AcquisitionError(f"Directory member contains data: {name!r}")
        key = tuple(p.casefold() for p in parts)
        if key in explicit:
            raise AcquisitionError(f"Duplicate or case-aliased ZIP member: {name!r}")
        explicit.add(key)
        for n in range(1, len(parts) + 1):
            prefix = parts[:n]
            folded = key[:n]
            node = (prefix, is_dir or n < len(parts))
            if folded in nodes and nodes[folded] != node:
                raise AcquisitionError(f"ZIP path collision: {name!r}")
            nodes[folded] = node
        result.append((info, parts, is_dir))
    if not result:
        raise AcquisitionError("ZIP archive is empty.")
    return result


def _publish_new(source: Path, target: Path) -> None:
    """Atomic same-filesystem rename, refusing even a concurrently created empty target.

    Fail closed if the platform/filesystem lacks a no-replace rename primitive.
    """
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, "renameat2", None)
        if rename is None:
            raise AcquisitionError("Atomic no-replace directory publication is unavailable on this system.")
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1) != 0:
            code = ctypes.get_errno()
            if code == errno.EEXIST:
                raise AcquisitionError(f"Destination already exists; will not overwrite: {target}")
            raise AcquisitionError(f"No-replace publication failed: {os.strerror(code)}")
    elif os.name == "nt":
        # Windows os.rename fails if destination exists.
        os.rename(source, target)
    else:
        raise AcquisitionError("Atomic no-replace directory publication is unsupported on this platform.")


def acquire_zip(root: Path, key: str, archive: Path, destination: Path, *, register: bool = False) -> dict:
    """Extract one component to a *new* directory; registration is explicit.

    Assumes a user-controlled destination parent (not a hostile concurrently
    modified shared directory). No arbitrary member-count or byte-size caps.
    Publication never replaces a destination, and source/configuration are not
    modified if archive validation fails. Registration failure after publication
    leaves the validated source intact and reports its path.
    """
    if key not in KNOWN_KEYS:
        raise AcquisitionError(f"Unrecognized standalone component: {key}")
    observation = inspect_source(root, key, archive)
    if observation.source_kind != "archive":
        raise AcquisitionError("Provide an existing absolute local ZIP candidate: " + observation.diagnostic)
    target = _destination(root, destination)
    if register:
        if _env_override(key):
            raise AcquisitionError(f"Environment override for {key} is active; registration would be ineffective.")
        _settings(root)  # reject malformed configuration before any extraction
    try:
        with zipfile.ZipFile(observation.resolved_path) as zf:
            members = _members(zf)
            # Source archives may be flat or contain one Git-host-style wrapper.
            if any(parts == ("pyproject.toml",) and not directory for _, parts, directory in members):
                wrapper = None
            else:
                roots = {parts[0] for _, parts, _ in members}
                if len(roots) != 1:
                    raise AcquisitionError("ZIP must contain one component at its root or in a single wrapper directory.")
                wrapper = next(iter(roots))
            with tempfile.TemporaryDirectory(prefix=".pah-acquire-", dir=target.parent) as staging:
                stage = Path(staging) / "source"
                stage.mkdir(mode=0o700)
                for info, parts, directory in members:
                    relative = parts[1:] if wrapper is not None else parts
                    if not relative:
                        if not directory:
                            raise AcquisitionError("ZIP wrapper must be a directory.")
                        continue
                    output = stage.joinpath(*relative)
                    if directory:
                        output.mkdir(parents=True, exist_ok=True)
                        continue
                    output.parent.mkdir(parents=True, exist_ok=True)
                    # Reading to EOF verifies CRC; exclusive creation avoids overwrite.
                    with zf.open(info) as reader, output.open("xb") as writer:
                        shutil.copyfileobj(reader, writer)
                    if info.create_system == 3 and (info.external_attr >> 16) & 0o111:
                        output.chmod(0o755)
                validate_source_path(root, key, str(stage))
                if _destination(root, destination) != target:
                    raise AcquisitionError("Destination changed during extraction.")
                _publish_new(stage, target)
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError, zlib.error) as exc:
        raise AcquisitionError(f"ZIP acquisition failed: {exc}") from exc
    if register:
        try:
            configure_source(root, key, str(target))
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise AcquisitionError(f"Source extracted at {target}; registration failed, source retained: {exc}") from exc
    return {"schema": "pah-local-acquisition@1", "component_id": key,
            "archive": observation.resolved_path, "destination": str(target),
            "source_kind": "extracted", "registered": register,
            "installation_verified": False, "execution_authorized": False}
