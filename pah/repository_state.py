"""Read-only standalone repository observations for lifecycle decisions.

No fetch, checkout, merge, package import or permission to update. Cached
tracking refs are evidence of local state only. 05B owns mutation policy.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

from .components import ECOSYSTEM
from .source_locations import resolve_source


class RepositoryInspectionError(RuntimeError):
    pass


def _git(repo: Path, *args: str, allowed=(0,)) -> tuple[int, str]:
    # Ignore inherited Git directory/index/config injection and prohibit *all*
    # transport, including lazy partial-clone object retrieval. Preserve normal
    # repository configuration for branch/upstream and ignore-rule semantics.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
             "-C", str(repo), *args], env=env, capture_output=True, check=False,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise RepositoryInspectionError(f"Git unavailable ({type(exc).__name__}).") from exc
    if result.returncode not in allowed:
        # Git diagnostics/config may contain remote URLs or credentials.
        raise RepositoryInspectionError(f"Git {args[0]} failed (exit {result.returncode}).")
    return result.returncode, result.stdout.decode("utf-8", errors="surrogateescape")


def _value(repo: Path, *args: str, allowed=(0,)) -> str | None:
    rc, output = _git(repo, *args, allowed=allowed)
    return output.rstrip("\n") if rc == 0 else None


def _commit(repo: Path, ref: str) -> str | None:
    return _value(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}", allowed=(0, 1))


def _branch(repo: Path) -> str | None:
    return _value(repo, "symbolic-ref", "--quiet", "HEAD", allowed=(0, 1))


def _config(repo: Path, key: str) -> list[str]:
    rc, output = _git(repo, "config", "--null", "--get-all", key, allowed=(0, 1))
    return output.rstrip("\0").split("\0") if rc == 0 else []


def _operations(repo: Path) -> list[str]:
    markers = {"MERGE_HEAD": "merge", "CHERRY_PICK_HEAD": "cherry_pick",
               "REVERT_HEAD": "revert", "rebase-merge": "rebase", "rebase-apply": "rebase_or_am",
               "sequencer": "sequencer", "BISECT_START": "bisect", "index.lock": "index_locked"}
    result = []
    for marker, name in markers.items():
        path = Path(_value(repo, "rev-parse", "--git-path", marker))
        if not path.is_absolute():
            path = repo / path
        if path.exists() or path.is_symlink():
            result.append(name)
    return result


def _changes(repo: Path) -> list[dict]:
    # NUL records preserve unusual filenames and rename/copy source paths.
    _, output = _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all",
                     "--ignore-submodules=all", "--no-renames")
    if output and not output.endswith("\0"):
        raise RepositoryInspectionError("Incomplete Git status output.")
    changes = []
    for entry in output.split("\0")[:-1]:
        if len(entry) < 4 or entry[2] != " ":
            raise RepositoryInspectionError("Unexpected Git status output.")
        xy = entry[:2]
        changes.append({"xy": xy, "path": entry[3:],
                        "conflict": xy in {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}})
    return changes


def _tracking(repo: Path, branch_ref: str, head: str) -> dict:
    branch = branch_ref.removeprefix("refs/heads/")
    remotes = _config(repo, f"branch.{branch}.remote")
    merges = _config(repo, f"branch.{branch}.merge")
    tracking = {"remote": None, "remote_branch_ref": None, "upstream_ref": None,
                "upstream": None, "remote_configured": False, "remote_head": None,
                "remote_known": False, "ahead": None, "behind": None,
                "relation": "no_upstream"}
    if not remotes and not merges:
        return tracking
    if len(remotes) != 1 or len(merges) != 1 or not merges[0].startswith("refs/heads/"):
        tracking["relation"] = "ambiguous_upstream"
        return tracking
    remote, merge = remotes[0], merges[0]
    tracking.update(remote=remote, remote_branch_ref=merge)
    if remote == ".":
        tracking["relation"] = "local_upstream"
        return tracking
    # Do not expose remote URLs. Ref mapping comes from Git itself,
    # not a split of the short upstream name or a manifest branch hint.
    if remote not in (_value(repo, "remote") or "").splitlines() or not _config(repo, f"remote.{remote}.url"):
        tracking["relation"] = "remote_missing"
        return tracking
    tracking["remote_configured"] = True
    output = _value(repo, "for-each-ref", "--format=%(refname)%00%(upstream)%00%(upstream:short)", branch_ref) or ""
    rows = [line.split("\0") for line in output.splitlines()]
    rows = [row for row in rows if len(row) == 3 and row[0] == branch_ref]
    if len(rows) != 1 or not rows[0][1].startswith("refs/remotes/"):
        tracking["relation"] = "tracking_ref_unmapped"
        return tracking
    ref, short = rows[0][1:]
    tracking.update(upstream_ref=ref, upstream=short)
    remote_head = _commit(repo, ref)
    if not remote_head:
        tracking["relation"] = "tracking_ref_missing"
        return tracking
    tracking.update(remote_head=remote_head, remote_known=True)
    if _value(repo, "rev-parse", "--is-shallow-repository") == "true":
        tracking["relation"] = "shallow_history"
        return tracking
    # An unrelated history is not an ordinary diverged branch.
    if _value(repo, "merge-base", head, remote_head, allowed=(0, 1)) is None:
        tracking["relation"] = "unrelated_history"
        return tracking
    counts = (_value(repo, "rev-list", "--left-right", "--count", f"{head}...{remote_head}") or "").split()
    if len(counts) != 2 or not all(count.isdecimal() for count in counts):
        raise RepositoryInspectionError("Git divergence comparison returned invalid counts.")
    ahead, behind = map(int, counts)
    tracking.update(ahead=ahead, behind=behind,
                    relation="diverged" if ahead and behind else "ahead_local" if ahead else
                    "update_available" if behind else "current")
    if _commit(repo, ref) != remote_head:
        raise RepositoryInspectionError("Cached upstream changed during inspection; retry.")
    return tracking


_LABELS = {
    "current": "Matches cached upstream", "update_available": "Behind cached upstream",
    "ahead_local": "Ahead of cached upstream", "diverged": "Diverged from cached upstream",
    "modified_worktree": "Modified working tree", "conflict": "Unresolved conflicts",
    "source_only": "Source available (no Git)", "detached": "Detached HEAD",
    "unborn": "No committed HEAD", "operation_in_progress": "Git operation in progress",
    "remote_unknown": "Cached upstream unavailable", "inspection_error": "Repository inspection incomplete",
    "invalid": "Invalid source", "missing": "Source not found", "unverified": "Source unverified",
    "worktree_unverified": "Worktree contains unverified entries",
}


def inspect_repository(root: Path, key: str) -> dict:
    owner = ECOSYSTEM.component(key)
    source = resolve_source(root, owner.key)
    result = {"schema": "pah-repository-state@1", "observed_at": datetime.now(timezone.utc).isoformat(),
              "key": owner.key, "label": owner.label, "required": owner.required_in_all_profiles,
              "path": source.candidate, "resolved_path": source.resolved_path,
              "source_observation": source.to_dict(), "source_available": source.standalone_eligible,
              "git_available": False, "ok": False, "head": None, "checked_out": None,
              "checked_out_short": None, "branch": None, "branch_ref": None, "detached": None,
              "dirty": None, "changes": [], "change_records": [], "conflicts": [],
              "operations": [], "remote": None, "remote_url": None, "expected_remote_url": None,
              "remote_branch_ref": None, "remote_configured": False, "upstream": None, "upstream_ref": None,
              "remote_head": None, "remote_head_short": None, "remote_known": False,
              "ahead": None, "behind": None, "relation": "unknown", "pinned": None,
              "pinned_short": None, "owner_repo": None, "owner_relative_path": None,
              "recordable": False, "restorable": False,
              "local_update_candidate": False, "update_blockers": [],
              "remote_contacted": False, "remote_freshness": "not_checked", "execution_authorized": False}

    def finish(status: str, blockers: list[str], diagnostic: str | None = None) -> dict:
        result.update(status=status, status_label=_LABELS.get(status, status.replace("_", " ")),
                      update_blockers=blockers, local_update_candidate=not blockers,
                      diagnostic=diagnostic)
        return result

    if not source.standalone_eligible or not source.resolved_path:
        return finish(source.status, ["source_ineligible"], source.diagnostic)
    if source.source_kind != "git":
        return finish("source_only", ["git_checkout_required"], source.diagnostic)
    repo = Path(source.resolved_path)
    result.update(git_available=True, repo=str(repo))
    try:
        top = _value(repo, "rev-parse", "--show-toplevel")
        if not top or Path(top).resolve() != repo:
            raise RepositoryInspectionError("Git checkout ownership changed.")
        branch_ref, head = _branch(repo), _commit(repo, "HEAD")
        if branch_ref and not branch_ref.startswith("refs/heads/"):
            raise RepositoryInspectionError("HEAD does not reference a local branch.")
        result.update(head=head, checked_out=head, checked_out_short=head[:10] if head else None,
                      branch_ref=branch_ref, branch=branch_ref.removeprefix("refs/heads/") if branch_ref else None,
                      detached=branch_ref is None, operations=_operations(repo))
        # git status may execute clean/process filters. Do not execute arbitrary
        # checkout helpers during inspection; refuse ambiguous status instead.
        rc, _ = _git(repo, "config", "--name-only", "--get-regexp", r"^filter\..*\.(clean|process)$", allowed=(0, 1))
        if rc == 0:
            raise RepositoryInspectionError("External Git clean/process filters configured; worktree status not evaluated.")
        _, index = _git(repo, "ls-files", "--stage", "-z")
        gitlinks = any(line.startswith("160000 ") for line in index.split("\0"))
        _, flags = _git(repo, "ls-files", "-v", "-z")
        hidden = any(line and (line[0].islower() or line[0] == "S") for line in flags.split("\0"))
        changes = _changes(repo)
        result.update(dirty=bool(changes), change_records=changes,
                      changes=[f"{item['xy']} {item['path']}" for item in changes],
                      conflicts=[item["path"] for item in changes if item["conflict"]],
                      gitlinks_present=gitlinks, hidden_index_entries=hidden)
        if branch_ref and head:
            result.update(_tracking(repo, branch_ref, head))
        if _branch(repo) != branch_ref or _commit(repo, "HEAD") != head or _operations(repo) != result["operations"]:
            raise RepositoryInspectionError("Repository state changed during inspection; retry.")
        result.update(ok=True, remote_head_short=result["remote_head"][:10] if result["remote_head"] else None)
    except (RepositoryInspectionError, OSError, ValueError, RuntimeError) as exc:
        result.update(ok=False, ahead=None, behind=None, relation="unknown")
        return finish("inspection_error", ["inspection_incomplete"], str(exc))

    blockers = []
    if not head:
        blockers.append("unborn_head")
    if not branch_ref:
        blockers.append("detached_head")
    if result["operations"]:
        blockers.append("operation_in_progress")
    if result["conflicts"]:
        blockers.append("conflicts")
    if result["dirty"]:
        blockers.append("dirty_worktree")
    if gitlinks:
        blockers.append("nested_gitlinks")
    if hidden:
        blockers.append("hidden_index_entries")
    relation = result["relation"]
    if relation not in {"current", "update_available"}:
        blockers.append(relation)
    status = ("conflict" if result["conflicts"] else "operation_in_progress" if result["operations"] else
              "unborn" if not head else "detached" if not branch_ref else "modified_worktree" if result["dirty"] else
              "worktree_unverified" if gitlinks or hidden else
              relation if relation in {"current", "update_available", "ahead_local", "diverged"} else "remote_unknown")
    return finish(status, blockers)


def repository_snapshot(root: Path) -> dict:
    return {"schema": "pah-repository-snapshot@1", "host_root": str(root.resolve()),
            "remote_contacted": False, "execution_authorized": False,
            "components": [inspect_repository(root, key) for key in ECOSYSTEM.components]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("component", nargs="?", choices=tuple(ECOSYSTEM.components))
    args = parser.parse_args(argv)
    report = inspect_repository(args.root, args.component) if args.component else repository_snapshot(args.root)
    print(json.dumps(report, indent=2))
    return 0  # Observations (including unavailable sources) are not update execution.


if __name__ == "__main__":
    raise SystemExit(main())
