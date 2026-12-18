"""Explicit upstream refresh and reviewed, local-only fast-forward execution.

Trusted local Git repositories only. No package installation, forced ref updates,
branch switching, stashing, submodule mutation or implicit network access.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

from .external_policy import require_external, ExternalPolicyError
from .components import ECOSYSTEM
from .repository_state import (inspect_repository, _git, _value, _config, _commit,
                               RepositoryInspectionError)
from .source_classification import _canonical_distribution
from .source_clone import _transport, CloneError


class RepositoryUpdateError(RuntimeError):
    pass


def _inspect(root: Path, key: str) -> dict:
    if key not in ECOSYSTEM.components:
        raise RepositoryUpdateError("Only canonical standalone components can be updated.")
    state = inspect_repository(root, key)
    if not state["local_update_candidate"]:
        raise RepositoryUpdateError(f"{key}: update blocked: {', '.join(state['update_blockers'])}.")
    return state


def _safe_configuration(repo: Path) -> None:
    # Reject external helpers and URL aliases, including locally included config.
    # Other execution-sensitive options are explicitly overridden below.
    rc, _ = _git(repo, "config", "--name-only", "--get-regexp",
                 r"^(filter\.|url\..*\.insteadof$|core\.sparsecheckout$|remote\..*\.promisor$|extensions\.partialclone$|core\.alternateobjectdirectories$|core\.ignorestat$|branch\..*\.mergeoptions$)",
                 allowed=(0, 1))
    if rc == 0:
        raise RepositoryUpdateError("Unsupported Git filters, URL rewriting, sparse/partial checkout or index configuration; update manually.")


def _token(state: dict, repo: Path) -> str:
    if _git(repo, "symbolic-ref", "--quiet", state["upstream_ref"], allowed=(0, 1))[0] == 0:
        raise RepositoryUpdateError("Symbolic tracking references are not supported; update manually.")
    for ref in (state["branch_ref"], state["remote_branch_ref"], state["upstream_ref"]):
        _git(repo, "check-ref-format", ref)
    if _value(repo, "rev-parse", "--verify", state["upstream_ref"]) != state["remote_head"]:
        raise RepositoryUpdateError("Tracking reference is not the observed direct commit; retry or review manually.")
    fields = {k: state[k] for k in ("key", "resolved_path", "head", "branch_ref", "remote",
                                     "remote_branch_ref", "upstream_ref", "remote_head")}
    # Bind the plan to the actual configured endpoint without exposing it.
    fields["remote_urls"] = _config(repo, f"remote.{state['remote']}.url")
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _target_checks(repo: Path, key: str, state: dict) -> None:
    target = state["remote_head"]
    if key == "pah" and _value(repo, "ls-tree", state["head"], "--", "modules"):
        raise RepositoryUpdateError("Current host tracks embedded module files; migrate manually before updating.")
    _, tree = _git(repo, "ls-tree", "-r", "-z", target)
    paths = set()
    project_blob = None
    for row in tree.split("\0"):
        if not row:
            continue
        metadata, path = row.split("\t", 1)
        mode, kind, oid = metadata.split(" ")
        if mode == "160000" or kind == "commit" or (key == "pah" and (path == "modules" or path.startswith("modules/"))):
            raise RepositoryUpdateError("Target contains nested Git links or embedded host module files; standalone update refused.")
        paths.add(path)
        if path == "pyproject.toml" and mode in {"100644", "100755"}:
            project_blob = oid
    if not project_blob:
        raise RepositoryUpdateError("Target has no regular static project metadata.")
    try:
        try:
            import tomllib as parser
        except ImportError:
            import tomli as parser
        _, raw = _git(repo, "cat-file", "blob", project_blob)
        name = parser.loads(raw)["project"]["name"]
        expected = ECOSYSTEM.component(key).package.distribution
        if not isinstance(name, str) or _canonical_distribution(name) != _canonical_distribution(expected):
            raise ValueError("identity mismatch")
    except (ImportError, KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise RepositoryUpdateError("Target static distribution identity could not be verified.") from exc
    # Detect ignored file/directory collisions, including target file replacing
    # an ignored directory or a target child below an ignored file.
    _, ignored = _git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    target_parents = {str(parent) for path in paths for parent in PurePosixPath(path).parents}
    for raw in ignored.split("\0"):
        path = raw.rstrip("/")
        if path and (path in paths or path in target_parents or
                     any(str(parent) in paths for parent in PurePosixPath(path).parents)):
            raise RepositoryUpdateError("Target overlaps ignored local files; move or protect them manually before updating.")


def plan_update(root: Path, key: str) -> dict:
    state = _inspect(root, key)
    repo = Path(state["resolved_path"])
    _safe_configuration(repo)
    _target_checks(repo, key, state)
    token = _token(state, repo)
    fresh = _inspect(root, key)
    if _token(fresh, Path(fresh["resolved_path"])) != token:
        raise RepositoryUpdateError("Repository changed during planning; retry.")
    return {"schema": "pah-repository-update-plan@1", "key": key,
            "path": str(repo), "branch": state["branch"], "branch_ref": state["branch_ref"],
            "upstream_ref": state["upstream_ref"], "old": state["head"], "target": state["remote_head"],
            "ahead": state["ahead"], "behind": state["behind"], "plan_token": token,
            "remote_contacted": False, "remote_freshness": "not_checked",
            "execution_authorized": False, "package_installation": False}


def review_refresh(root: Path, key: str) -> dict:
    """Read-only transport/policy observation bound to a local update plan."""
    from .external_policy import external_decision
    plan = plan_update(root, key)
    state = _inspect(root, key)
    repo = Path(state['resolved_path'])
    if _token(state, repo) != plan['plan_token']:
        raise RepositoryUpdateError('Repository changed during refresh review.')
    urls = _config(repo, f"remote.{state['remote']}.url")
    if len(urls) != 1:
        raise RepositoryUpdateError('Exactly one explicit configured remote URL is required.')
    try:
        transport, _ = _transport(urls[0])
    except CloneError as exc:
        raise RepositoryUpdateError('Configured remote is unsupported or contains credentials.') from exc
    restriction = os.environ.get('GIT_ALLOW_PROTOCOL')
    if transport == 'file' and restriction is not None and transport not in restriction.split(':'):
        raise RepositoryUpdateError('Configured local transport prohibited by GIT_ALLOW_PROTOCOL.')
    decision = external_decision(root, 'git_refresh', transport=transport) if transport != 'file' else None
    return {'update': plan, 'transport': transport, 'network_policy': decision}


@contextmanager
def _operation_lock(repo: Path):
    from .core.file_locking import interprocess_lock
    common = Path(_value(repo, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = repo / common
    legacy = common / "pah-repository-update.lock"
    if legacy.exists() or legacy.is_symlink():
        raise RepositoryUpdateError("Legacy repository update lock exists; verify no older operation is running before removing it.")
    # Advisory OS locks are released on normal exit and process death. Keep
    # the lock file; unlinking a held lock would permit another inode/owner.
    lock = common / "pah-repository-update.advisory.lock"
    if lock.is_symlink() or (lock.exists() and not lock.is_file()):
        raise RepositoryUpdateError("Invalid repository update lock path.")
    with interprocess_lock(lock):
        yield


def _execute_git(repo: Path, *args: str, transport: str = "") -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(LC_ALL="C", GIT_ALLOW_PROTOCOL=transport, GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -o BatchMode=yes", GIT_ASKPASS="",
               GIT_EDITOR="true", GIT_SEQUENCE_EDITOR="true")
    command = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
               "-c", "core.untrackedCache=false", "-c", "submodule.recurse=false",
               "-c", "maintenance.auto=false", "-c", "gc.auto=0", "-c", "credential.helper=",
               "-c", "core.askpass=", "-c", "http.followRedirects=false", "-c", "fetch.recurseSubmodules=false",
               "-c", "fetch.prune=false", "-c", "fetch.pruneTags=false", "-c", "fetch.writeCommitGraph=false",
               "-C", str(repo), *args]
    try:
        result = subprocess.run(command, env=env, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    except OSError as exc:
        raise RepositoryUpdateError(f"Git execution unavailable ({type(exc).__name__}).") from exc
    if result.returncode:
        # Never expose raw remote errors, configuration or potential credentials.
        detail = result.stderr.lower()
        reason = ("authentication/access denied" if any(s in detail for s in
                  (b"authentication", b"permission denied", b"access denied", b"could not read username"))
                  else "operation rejected or unavailable")
        raise RepositoryUpdateError(f"Git {args[0]} failed (exit {result.returncode}): {reason}. Inspect repository state before retrying.")
    return result.stdout.decode("utf-8", errors="surrogateescape").strip()


_FETCH_FLAGS = ("--no-tags", "--no-prune", "--no-prune-tags", "--no-recurse-submodules",
                "--no-auto-maintenance", "--no-write-commit-graph", "--no-write-fetch-head", "--refmap=")


def refresh_upstream(root: Path, key: str, *, allow_network: bool = False, plan_token: str | None = None) -> dict:
    state = _inspect(root, key)
    repo = Path(state["resolved_path"])
    _safe_configuration(repo)
    token = _token(state, repo)
    if plan_token is not None and plan_token != token:
        raise RepositoryUpdateError("Reviewed refresh no longer matches; review again.")
    urls = _config(repo, f"remote.{state['remote']}.url")
    if len(urls) != 1:
        raise RepositoryUpdateError("Exactly one explicit configured remote URL is required.")
    try:
        transport, endpoint = _transport(urls[0])
    except CloneError as exc:
        raise RepositoryUpdateError("Configured remote is unsupported or contains credentials.") from exc
    # The persisted host policy is the only network permission; the legacy
    # allow_network argument cannot grant or revoke it.
    def check_policy():
        if transport != "file":
            try:
                require_external(root, "git_refresh", transport=transport)
            except ExternalPolicyError as exc:
                raise RepositoryUpdateError(f"Host external communication policy: {exc}") from exc
    check_policy()
    restriction = os.environ.get("GIT_ALLOW_PROTOCOL")
    if restriction is not None and transport not in restriction.split(":"):
        raise RepositoryUpdateError("Configured transport prohibited by GIT_ALLOW_PROTOCOL.")
    with _operation_lock(repo):
        if _token(_inspect(root, key), repo) != token:
            raise RepositoryUpdateError("Repository changed before refresh; retry.")
        # Fetch into a disposable bare repository first. The actual checkout's
        # refs are untouched until a non-rewinding target is independently checked.
        with tempfile.TemporaryDirectory(prefix="pah-upstream-") as scratch:
            stage = Path(scratch)
            fmt = _value(repo, "rev-parse", "--show-object-format")
            _execute_git(stage, "init", "--bare", "--template=", f"--object-format={fmt}")
            check_policy()
            _execute_git(stage, "fetch", *_FETCH_FLAGS, "--", endpoint,
                         state["remote_branch_ref"] + ":refs/heads/pah-target", transport=transport)
            target = _commit(stage, "refs/heads/pah-target")
            if not target:
                raise RepositoryUpdateError("Remote branch did not resolve to a commit.")
            fresh = _inspect(root, key)
            if _token(fresh, Path(fresh["resolved_path"])) != token:
                raise RepositoryUpdateError("Repository changed during remote refresh; tracking ref preserved.")
            _safe_configuration(repo)
            # Import objects only; explicit empty refmap and no FETCH_HEAD.
            _execute_git(repo, "fetch", *_FETCH_FLAGS, "--", str(stage), "refs/heads/pah-target", transport="file")
            if _git(repo, "merge-base", "--is-ancestor", state["remote_head"], target, allowed=(0, 1))[0] != 0:
                raise RepositoryUpdateError("Remote tracking history was rewritten; existing ref preserved. Review manually.")
            fresh = _inspect(root, key)
            if _token(fresh, Path(fresh["resolved_path"])) != token:
                raise RepositoryUpdateError("Repository changed before tracking publication; retry.")
            _execute_git(repo, "update-ref", "--no-deref", state["upstream_ref"], target, state["remote_head"])
    return {"schema": "pah-upstream-refresh@1", "key": key, "status": "fetched", "old": state["remote_head"],
            "new": target, "network_contacted": transport != "file", "upstream_ref": state["upstream_ref"],
            "branch_changed": False, "package_installation": False}


def apply_update(root: Path, key: str, *, plan_token: str) -> dict:
    plan = plan_update(root, key)
    if not isinstance(plan_token, str) or plan["plan_token"] != plan_token:
        raise RepositoryUpdateError("Reviewed plan no longer matches; obtain a fresh plan before updating.")
    repo = Path(plan["path"])
    with _operation_lock(repo):
        fresh = plan_update(root, key)
        if fresh["plan_token"] != plan_token:
            raise RepositoryUpdateError("Repository changed before update; review a fresh plan.")
        if plan["old"] != plan["target"]:
            _execute_git(repo, "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore",
                         "--no-edit", "--no-stat", "--no-verify", plan["target"])
        state = inspect_repository(root, key)
        if (state["head"] != plan["target"] or state["branch_ref"] != plan["branch_ref"] or
                state["resolved_path"] != plan["path"] or not state["local_update_candidate"]):
            raise RepositoryUpdateError("Post-update verification failed; inspect the checkout. No automatic rollback performed.")
    return {"schema": "pah-repository-update@1", "key": key, "path": plan["path"], "branch": plan["branch"],
            "old": plan["old"], "new": plan["target"], "changed": plan["old"] != plan["target"],
            "remote_contacted": False, "package_installation": False, "installation_reverification_required": plan["old"] != plan["target"]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="operation", required=True)
    for name in ("plan", "refresh", "apply"):
        command = sub.add_parser(name)
        command.add_argument("component", choices=tuple(ECOSYSTEM.components))
        if name == "refresh":
            command.add_argument("--allow-network", action="store_true", help="Deprecated; host external policy controls permission")
        if name == "apply":
            command.add_argument("--plan-token", required=True)
    args = parser.parse_args(argv)
    try:
        if args.operation == "plan":
            report = plan_update(args.root, args.component)
        elif args.operation == "refresh":
            report = refresh_upstream(args.root, args.component, allow_network=args.allow_network)
        else:
            report = apply_update(args.root, args.component, plan_token=args.plan_token)
        print(json.dumps(report, indent=2))
        return 0
    except (RepositoryUpdateError, RepositoryInspectionError, OSError, ValueError) as exc:
        import sys
        print(f"Repository operation refused/failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
