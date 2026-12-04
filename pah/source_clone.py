"""Explicit, best-effort Git bootstrap of missing *standalone* PAH sources.

This temporary setup convenience never runs during ordinary setup, doctor or
component discovery. It never touches existing sources, Git histories, or the
PAH/modules installation tree. No remote is contacted without --force-download.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from .components import GIT_COMPONENTS
from .source_locations import (
    SOURCE_NAMES, _git_top, _not_embedded, source_path, validate_source_path,
    SourceLocationError,
)


class CloneError(RuntimeError):
    """The opt-in clone preflight could not run safely."""


# Only two remote URLs are present in the inspected PAH source registry. The
# same-account fallback below is a convenience assumption, NOT verification
# that each other remote exists or is accessible. Override individual URLs via
# PAH_CLONE_URL_<KEY> or the GitHub owner via PAH_CLONE_OWNER.
_DEFAULT_OWNER = "bportil1"


def _clone_url(key: str) -> tuple[str, str]:
    override = os.environ.get(f"PAH_CLONE_URL_{key.upper()}", "").strip()
    if override:
        return override, "explicit URL override"
    component = next((c for c in GIT_COMPONENTS if c.key == key), None)
    # If caller requests a different GitHub owner, use it for *all* repositories.
    # Never silently combine one user's explicit owner with another's URLs.
    owner = os.environ.get("PAH_CLONE_OWNER", _DEFAULT_OWNER).strip()
    if not owner or "/" in owner or ":" in owner or "@" in owner or " " in owner:
        raise CloneError("PAH_CLONE_OWNER must be a simple GitHub account/organization name.")
    if component is not None and component.repository_url and "PAH_CLONE_OWNER" not in os.environ:
        return component.repository_url, "repository URL declared by PAH"
    return f"git@github.com:{owner}/{SOURCE_NAMES[key]}.git", "inferred same-account URL (verify before use)"


def clone_missing_sources(root: Path) -> list[str]:
    """Attempt all missing sources; return visible failures and leave others intact.

    Caller is responsible for explicitly requesting network access. Never
    remove a destination, reset an existing checkout, or run git pull/fetch.
    An existing non-installable folder is a blocker to inspect, not to delete.
    """
    root = root.resolve()
    if shutil.which("git") is None:
        raise CloneError("Git is required for --force-download.")
    if os.environ.get("PIP_NO_INDEX") == "1" or os.environ.get("PAH_LOCAL_ONLY") == "1":
        raise CloneError("--force-download conflicts with PIP_NO_INDEX=1 or PAH_LOCAL_ONLY=1; unset offline mode explicitly.")

    keys = ["pah_shared", *(component.key for component in GIT_COMPONENTS)]
    failures: list[str] = []
    dry_run = os.environ.get("PAH_CLONE_DRY_RUN") == "1"
    print("\n== Missing standalone repositories (explicit network clone) ==")
    if dry_run:
        print("DRY RUN: showing targets only; no Git command or filesystem modification.")

    for key in keys:
        target = source_path(root, key)
        if not _not_embedded(root, target):
            failure = f"{key}: unsafe target inside PAH/modules: {target}"
            failures.append(failure)
            print(f"! {failure}")
            continue
        if target.exists() or target.is_symlink():
            if target.is_dir() and ((target / "pyproject.toml").is_file() or (target / "setup.py").is_file()):
                try:
                    validate_source_path(root, key, str(target))
                    print(f"✓ {key}: existing standalone source preserved at {target}")
                except SourceLocationError as exc:
                    failures.append(f"{key}: {exc}")
                    print(f"! {key}: existing source cannot be used: {exc}")
            else:
                failure = f"{key}: path already exists but is not installable: {target} (will not overwrite)"
                failures.append(failure)
                print(f"! {failure}")
            continue
        try:
            url, url_source = _clone_url(key)
        except CloneError as exc:
            failures.append(f"{key}: {exc}")
            print(f"! {key}: {exc}")
            continue
        # Prevent cloning inside an *unrelated* source checkout, including a
        # checkout that is itself a sibling of PAH.
        ancestor = next((p for p in (target.parent, *target.parent.parents) if p.exists()), None)
        if ancestor is not None and _git_top(ancestor) is not None:
            failure = f"{key}: destination is nested in a Git checkout: {target}"
            failures.append(failure)
            print(f"! {failure}")
            continue
        print(f"→ {key}: {url_source}; destination {target}")
        if dry_run:
            print(f"  proposed remote: {url}")
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            command = ["git", "clone"]
            branch_override = os.environ.get(f"PAH_CLONE_BRANCH_{key.upper()}", "").strip()
            component = next((item for item in GIT_COMPONENTS if item.key == key), None)
            branch = branch_override or (component.default_branch if component and key == "hsqa_dbn" else "")
            if branch:
                if branch.startswith("-") or any(c.isspace() for c in branch):
                    raise CloneError(f"Invalid clone branch name for {key}.")
                command.extend(["--branch", branch])
            command.extend(["--", url, str(target)])
            completed = subprocess.run(command, cwd=root, check=False)
            if completed.returncode != 0:
                raise CloneError(f"git clone returned {completed.returncode}")
            validate_source_path(root, key, str(target))
            print(f"✓ {key}: cloned and validated at {target}")
        except (OSError, SourceLocationError, CloneError) as exc:
            failure = f"{key}: {exc}; destination (if created) left unchanged for inspection: {target}"
            failures.append(failure)
            print(f"! {failure}")
    if failures:
        print("\nRepository bootstrap had problems; continuing local installation of available sources.")
        for item in failures:
            print(f"  ! {item}")
    return failures
