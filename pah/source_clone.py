"""Release-registry and explicit-override acquisition; no implicit network permission."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import unquote, urlsplit

from .external_policy import require_external, ExternalPolicyError
from .source_acquisition import AcquisitionError, _destination, _prepare_destination, _publish_new
from .source_locations import (KNOWN_KEYS, SourceLocationError,
                               _source_candidate, configure_source,
                               inspect_resolved_source)
from .source_classification import inspect_source


class CloneError(SourceLocationError):
    """Explicit Git acquisition could not run safely."""


def _clone_url(key: str) -> tuple[str, str]:
    if key not in KNOWN_KEYS:
        raise CloneError(f"Unknown standalone component: {key}")
    override = os.environ.get(f"PAH_CLONE_URL_{key.upper()}", "").strip()
    if override:
        return override, "explicit URL override"
    from .components import ECOSYSTEM
    declared = ECOSYSTEM.component(key).acquisition_repository
    if declared is None:
        raise CloneError(f"{key}: no release repository or explicit remote configured; provide an acquisition override.")
    return declared.repository_url, "release repository registry"


def _transport(remote: str) -> tuple[str, str]:
    """Allow explicit local paths/file URLs, HTTPS and SSH only; no helper URLs."""
    if not remote or remote.startswith("-") or any(ord(c) < 32 or ord(c) == 127 for c in remote):
        raise CloneError("Remote must be an explicit path or supported URL without whitespace/control characters.")
    path = Path(remote).expanduser()
    if path.is_absolute():
        return "file", str(path.resolve())
    if any(c.isspace() for c in remote):
        raise CloneError("Remote URLs must not contain whitespace.")
    try:
        url = urlsplit(remote)
        if url.scheme == "file":
            if url.netloc not in {"", "localhost"} or url.query or url.fragment:
                raise CloneError("Only local file URLs without query or fragment are supported.")
            path = Path(unquote(url.path))
            if not path.is_absolute() or any(ord(c) < 32 or ord(c) == 127 for c in str(path)):
                raise CloneError("File URL must resolve to an absolute local path.")
            return "file", str(path.resolve())
        if url.scheme in {"https", "ssh"} and "://" in remote:
            if not url.hostname or url.hostname.startswith("-") or not url.path or url.query or url.fragment or url.password is not None or (url.scheme == "https" and url.username is not None):
                raise CloneError("Remote must have a host and repository path, without embedded credentials, query or fragment.")
            _ = url.port  # validate port syntax
            return url.scheme, remote
    except ValueError as exc:
        raise CloneError("Invalid remote URL.") from exc
    if "://" not in remote and re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9.-]*:[A-Za-z0-9_./~+-]+", remote):
        return "ssh", remote
    raise CloneError("Unsupported remote: use absolute local path, file://, https://, ssh:// or explicit SSH scp syntax.")


def _validate_branch(branch: str | None) -> None:
    if branch is not None and (not branch or branch.startswith("-") or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in branch)):
        raise CloneError("Invalid requested branch/tag.")


def _remote_selection(root: Path, key: str, *, remote: str | None = None,
                      branch: str | None = None, settings: dict | None = None) -> dict:
    if key not in KNOWN_KEYS:
        raise CloneError(f"Unknown standalone component: {key}")
    saved_branch = None
    if remote is None:
        override = os.environ.get(f"PAH_CLONE_URL_{key.upper()}", "").strip()
        if override:
            remote, origin = _clone_url(key)
        else:
            from .acquisition_settings import read_settings
            saved = (read_settings(root) if settings is None else settings).get(key)
            if saved is None:
                remote, origin = _clone_url(key)
                from .components import ECOSYSTEM
                declared = ECOSYSTEM.component(key).acquisition_repository
                saved_branch = declared.default_branch if declared else None
            else:
                remote, origin = saved["remote"], "saved acquisition settings"
                saved_branch = saved["branch"]
    else:
        origin = "explicit command argument"
    transport, url = _transport(remote)
    if branch is None:
        branch = os.environ.get(f"PAH_CLONE_BRANCH_{key.upper()}") or saved_branch
    _validate_branch(branch)
    return {"remote": url, "remote_origin": origin, "transport": transport,
            "requested_branch_or_tag": branch}


def _plan_selected(root: Path, key: str, selection: dict, destination: Path | None,
                   *, register_preview: bool = False) -> dict:
    if destination is None:
        candidate, _ = _source_candidate(root.resolve(), key)
    else:
        candidate = destination
    target = _destination(root, key, candidate)
    return {"schema": "pah-git-acquisition-plan@1", "component_id": key,
            **selection, "destination": str(target),
            "network_required": selection["transport"] != "file", "execution_authorized": False,
            "provenance_verified": False, "installation_verified": False}


def plan_clone(root: Path, key: str, *, remote: str | None = None,
               branch: str | None = None, destination: Path | None = None,
               register_preview: bool = False) -> dict:
    selection = _remote_selection(root, key, remote=remote, branch=branch)
    return _plan_selected(root, key, selection, destination, register_preview=register_preview)


def local_seed_details(path: Path) -> dict:
    """Inspect an explicitly chosen clean checkout; no fetch or remote contact."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ALLOW_PROTOCOL="file", GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    def query(*args, optional=False):
        result = subprocess.run(["git", "-C", str(path), *args], env=env,
                                capture_output=True, text=True, check=False)
        if result.returncode and not optional:
            raise CloneError("Cannot verify local seed checkout: " + " ".join(args))
        return result.stdout.strip() if result.returncode == 0 else None
    if query("-c", "core.fsmonitor=false", "status", "--porcelain", "--untracked-files=normal"):
        raise CloneError("Local seed has uncommitted or untracked files. Preserve or commit them before cloning; no files were moved.")
    branch = query("symbolic-ref", "--short", "HEAD")
    commit = query("rev-parse", "--verify", "HEAD")
    origin = query("config", "--local", "--get", "remote.origin.url", optional=True)
    if origin:
        _, origin = _transport(origin)
    return {"branch": branch, "commit": commit, "origin": origin}


def acquire_git(root: Path, key: str, *, remote: str | None = None,
                branch: str | None = None, destination: Path | None = None,
                allow_network: bool = False, register: bool = False,
                expected_plan: dict | None = None, expected_commit: str | None = None,
                seed_origin: str | None = None) -> dict:
    plan = plan_clone(root, key, remote=remote, branch=branch, destination=destination)
    if expected_plan is not None and plan != expected_plan:
        raise CloneError("Git acquisition plan changed; review again.")
    transport = plan["transport"]
    # Legacy allow_network is accepted for compatibility, not authority.
    def check_policy():
        if plan["network_required"]:
            try:
                require_external(root, "git_acquisition", transport=transport)
            except ExternalPolicyError as exc:
                raise CloneError(f"Host external communication policy: {exc}") from exc
    check_policy()
    restricted = os.environ.get("GIT_ALLOW_PROTOCOL")
    if restricted is not None and transport not in restricted.split(":"):
        raise CloneError("Requested transport is prohibited by GIT_ALLOW_PROTOCOL.")
    target = Path(plan["destination"])
    if destination is None:
        raw_target, _ = _source_candidate(root.resolve(), key)
    else:
        raw_target = destination
    if _destination(root, key, raw_target) != target:
        raise CloneError("Destination changed after acquisition planning.")
    _prepare_destination(root, key, raw_target)
    # Avoid inherited repository state, URL rewriting, credential helpers,
    # templates, filters and recursive submodule network access. SSH agent and
    # ordinary OS SSH configuration remain available to the user's Git process.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ALLOW_PROTOCOL=transport, GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND="ssh -o BatchMode=yes", LC_ALL="C")
    try:
        with tempfile.TemporaryDirectory(prefix=".pah-clone-", dir=target.parent) as staging:
            stage = Path(staging) / "source"
            command = ["git", "-c", "http.followRedirects=false", "clone", "--no-local",
                       "--no-recurse-submodules", "--template="]
            if plan["requested_branch_or_tag"]:
                command += ["--branch", plan["requested_branch_or_tag"]]
            command += ["--", plan["remote"], str(stage)]
            check_policy()
            result = subprocess.run(command, cwd=staging, env=env, capture_output=True, text=True, errors="replace", check=False)
            if result.returncode:
                # Avoid echoing potentially credential-bearing remote diagnostics.
                detail = result.stderr.lower()
                category = ("authentication/access denied" if any(s in detail for s in ("authentication", "permission denied", "access denied", "could not read username", "403", "401"))
                            else "repository, transport or revision unavailable")
                raise CloneError(f"Git clone failed ({result.returncode}): {category}; destination not published.")
            observation = inspect_source(root, key, stage, managed_staging=True)
            if not observation.standalone_eligible or observation.source_kind != "git":
                raise CloneError(observation.diagnostic)
            revision = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=stage,
                                      env=env, capture_output=True, text=True, check=True).stdout.strip()
            if expected_commit is not None:
                if revision != expected_commit:
                    raise CloneError("Local seed revision changed during clone; destination not published.")
                # Preserve the seed's actual upstream, not a dependency on the seed directory.
                args = ["remote", "set-url", "origin", seed_origin] if seed_origin else ["remote", "remove", "origin"]
                subprocess.run(["git", *args], cwd=stage, env=env, capture_output=True, check=True)
            if _destination(root, key, raw_target) != target:
                raise CloneError("Destination changed during acquisition.")
            _publish_new(stage, target)
    except (OSError, subprocess.CalledProcessError, AcquisitionError) as exc:
        raise CloneError(f"Git acquisition failed: {exc}") from exc
    if register:
        try:
            configure_source(root, key, str(target))
        except (SourceLocationError, OSError, RuntimeError) as exc:
            raise CloneError(f"Source acquired at {target}; registration failed, source retained: {exc}") from exc
    return {**plan, "schema": "pah-git-acquisition@1", "observed_commit": revision,
            "registered": register, "acquired": True}


def clone_missing_sources(root: Path, *, allow_network: bool = False, dry_run: bool = False,
                          keys: tuple[str, ...] | None = None) -> list[str]:
    """Bulk missing-source acquisition uses the same release registry and overrides."""
    failures = []
    dry_run = dry_run or os.environ.get("PAH_CLONE_DRY_RUN") == "1"
    for key in sorted(KNOWN_KEYS if keys is None else keys):
        try:
            observation = inspect_resolved_source(root, key)
            if observation.standalone_eligible:
                print(f"{key}: existing standalone source preserved")
                continue
            if observation.source_kind != "missing":
                raise CloneError(f"Existing or invalid candidate; will not overwrite: {observation.diagnostic}")
            if dry_run:
                import json
                print(json.dumps(plan_clone(root, key), sort_keys=True))
            else:
                result = acquire_git(root, key, allow_network=allow_network)
                print(f"{key}: acquired {result['destination']}")
        except (SourceLocationError, OSError) as exc:
            failures.append(f"{key}: {exc}")
            print(f"! {failures[-1]}")
    return failures
