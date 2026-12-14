"""PAH-managed component revision status and safe update operations.

This service is deliberately host-owned.  Modules remain ordinary standalone Git
repositories; PAH only reports and coordinates their revision state.
Remote access is never implicit in a status read: callers must explicitly ask to
fetch or update.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess
import os
import threading
from typing import Iterable, Sequence

from .components import ECOSYSTEM, GIT_COMPONENTS, PYTHON_COMPONENTS, GitComponent, PythonComponent
from .source_locations import (
    source_path, configure_source, resolved_git_component, resolved_python_component,
    SourceLocationError, require_source, source_configuration,
)
from .lifecycle import (
    LifecycleError,
    _selected_component,
    _editable_install_command,
    _git_output,
    _is_git_repo,
    _run,
    _venv_python,
    ensure_compatibility_test_dependencies,
    git_component_snapshot,
)


class ComponentVersionError(RuntimeError):
    """Raised when a component-version action cannot be completed safely."""


_STATUS_LABELS = {
    "current": "Current",
    "update_available": "Update available",
    "ahead_local": "Ahead locally",
    "modified_worktree": "Modified working tree",
    "pinned_mismatch": "Pinned mismatch",
    "not_initialized": "Not initialized",
    "missing": "Source not found",
    "source_only": "Source available (no Git)",
    "conflict": "Conflict",
    "diverged": "Diverged",
    "remote_unknown": "Remote status unknown",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _repo_top_level(path: Path) -> Path | None:
    if not path.exists():
        return None
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=path,
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return Path(result.stdout.strip()).resolve()


def _gitlink_at_head(owner: Path, relative_path: str) -> str | None:
    result = subprocess.run(
        ["git", "ls-tree", "HEAD", "--", relative_path],
        cwd=owner,
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    line = result.stdout.strip()
    if not line:
        return None
    # Gitlink line: 160000 commit <sha>\t<path>
    left = line.split("\t", 1)[0].split()
    if len(left) >= 3 and left[0] == "160000" and left[1] == "commit":
        return left[2]
    return None


def _component_owner(root: Path, component: GitComponent) -> tuple[Path | None, str | None, str | None]:
    """Return (parent repo, path in parent, pinned commit) for a submodule.

    Looking at the component repository's parent directory correctly handles both
    PAH's direct submodules and nested repositories such as Research Search.
    """
    repo = (root / component.path).resolve()
    owner = _repo_top_level(repo.parent)
    if owner is None or owner == repo:
        return None, None, None
    try:
        relative = repo.relative_to(owner).as_posix()
    except ValueError:
        return None, None, None
    pinned = _gitlink_at_head(owner, relative)
    return owner, relative, pinned


def _remote_head(repo: Path, component: GitComponent, upstream: str | None = None) -> str | None:
    tracking = upstream or f"{component.remote}/{component.default_branch}"
    ref = f"refs/remotes/{tracking}"
    result = subprocess.run(
        ["git", "rev-parse", "--verify", ref],
        cwd=repo,
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _ahead_behind(repo: Path, head: str, remote_head: str) -> tuple[int, int]:
    result = subprocess.run(
        ["git", "rev-list", "--left-right", "--count", f"{head}...{remote_head}"],
        cwd=repo,
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return 0, 0
    parts = result.stdout.strip().split()
    if len(parts) != 2:
        return 0, 0
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return 0, 0


def _short(sha: str | None) -> str | None:
    return sha[:10] if sha else None


def _status_for(
    *,
    snapshot: dict,
    pinned: str | None,
    remote_head: str | None,
    ahead: int,
    behind: int,
) -> str:
    if snapshot.get("conflicts"):
        return "conflict"
    if snapshot.get("dirty"):
        return "modified_worktree"
    if not snapshot.get("ok"):
        return "missing"
    head = snapshot.get("head")
    if not pinned:
        # Standalone components have no parent gitlink by design.  Their
        # status is relative to the configured remote-tracking branch, not
        # whether a parent repository records their SHA.
        if remote_head is None:
            return "remote_unknown"
        if ahead > 0 and behind > 0:
            return "diverged"
        if behind > 0:
            return "update_available"
        if ahead > 0:
            return "ahead_local"
        return "current"
    if head != pinned:
        if remote_head and head == remote_head:
            return "pinned_mismatch"
        if ahead > 0 and behind == 0:
            return "ahead_local"
        if ahead > 0 and behind > 0:
            return "diverged"
        return "pinned_mismatch"
    if remote_head is None:
        return "remote_unknown"
    if behind > 0 and ahead == 0:
        return "update_available"
    if ahead > 0 and behind == 0:
        return "ahead_local"
    if ahead > 0 and behind > 0:
        return "diverged"
    return "current"


def component_version_snapshot(root: Path, component: GitComponent) -> dict:
    # Canonical components never use guessed remotes or parent gitlink state.
    # Custom legacy fixture/extension declarations retain the old projection
    # until update execution is migrated in REL-LC-05B.
    if component.key in ECOSYSTEM.components:
        from .repository_state import inspect_repository
        return inspect_repository(root, component.key)
    root = root.resolve()
    component = resolved_git_component(root, component)
    repo = (root / component.path).resolve()
    if not repo.exists():
        return {
            "key": component.key,
            "label": component.label,
            "path": component.path,
            "required": component.required,
            "source_available": False,
            "git_available": False,
            "resolved_path": str(repo),
            "status": "missing",
            "status_label": _STATUS_LABELS["missing"],
            "ok": False,
            "checked_out": None,
            "pinned": None,
            "remote_head": None,
            "remote_known": False,
            "dirty": False,
            "conflicts": [],
            "recordable": False,
            "restorable": False,
        }
    base = git_component_snapshot(root, component)
    if not base.get("ok"):
        source_available = repo.is_dir() and ((repo / "pyproject.toml").is_file() or (repo / "setup.py").is_file())
        state = "source_only" if source_available else "not_initialized" if repo.is_dir() else "missing"
        return {
            **base,
            "required": component.required,
            "source_available": source_available,
            "git_available": False,
            "resolved_path": str(repo),
            "status": state,
            "status_label": _STATUS_LABELS[state],
            "checked_out": None,
            "pinned": None,
            "remote_head": None,
            "remote_known": False,
            "recordable": False,
            "restorable": False,
        }

    owner, owner_relative, pinned = _component_owner(root, component)
    remote_head = _remote_head(repo, component, base.get("upstream"))
    head = base.get("head") or ""
    ahead, behind = (0, 0)
    if head and remote_head:
        ahead, behind = _ahead_behind(repo, head, remote_head)
    status = _status_for(
        snapshot=base,
        pinned=pinned,
        remote_head=remote_head,
        ahead=ahead,
        behind=behind,
    )
    return {
        **base,
        "required": component.required,
        "source_available": True,
        "git_available": True,
        "resolved_path": str(repo),
        "checked_out": head or None,
        "checked_out_short": _short(head),
        "pinned": pinned,
        "pinned_short": _short(pinned),
        "remote_head": remote_head,
        "remote_head_short": _short(remote_head),
        "remote_known": remote_head is not None,
        "ahead": ahead,
        "behind": behind,
        "owner_repo": str(owner) if owner else None,
        "owner_relative_path": owner_relative,
        "status": status,
        "status_label": _STATUS_LABELS[status],
        "recordable": bool(pinned and head and head != pinned and not base.get("dirty") and not base.get("conflicts")),
        "restorable": bool(pinned and head and head != pinned and not base.get("dirty") and not base.get("conflicts")),
    }


def _selected_components(keys: Iterable[str] | None) -> tuple[GitComponent, ...]:
    registry = {item.key: item for item in GIT_COMPONENTS}
    if keys is None:
        return tuple(GIT_COMPONENTS)
    normalized = []
    seen: set[str] = set()
    for raw in keys:
        key = str(raw).strip()
        if not key or key in seen:
            continue
        component = registry.get(key)
        if component is None:
            raise ComponentVersionError(f"Unknown managed component {key!r}.")
        seen.add(key)
        normalized.append(component)
    if not normalized:
        raise ComponentVersionError("Select at least one managed component.")
    return tuple(normalized)


def _python_components_for(keys: set[str]) -> tuple[PythonComponent, ...]:
    return tuple(item for item in PYTHON_COMPONENTS if item.key in keys and item.key != "pah")


def _install_selected(root: Path, components: Sequence[GitComponent]) -> list[dict]:
    keys = {item.key for item in components}
    selected_python = _python_components_for(keys)
    if not selected_python:
        return []
    python = _venv_python(root)
    if not python.is_file():
        raise ComponentVersionError("PAH .venv is missing. Run ./scripts/setup.sh first.")
    results: list[dict] = []
    for original in selected_python:
        try:
            path = require_source(root, original.key)
        except SourceLocationError as exc:
            raise ComponentVersionError(str(exc)) from exc
        component = _selected_component(root, original, path)
        result = _run(
            _editable_install_command(python, component.install_spec),
            cwd=root,
            check=False,
            capture=True,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "pip install failed").strip()
            raise ComponentVersionError(f"Failed to reinstall {component.label}: {detail}")
        results.append({"key": component.key, "status": "installed"})
    return results


def _test_targets(root: Path, components: Sequence[GitComponent]) -> list[tuple[str, Path]]:
    targets: list[tuple[str, Path]] = [("PAH host", root)]
    python_by_key = {item.key: item for item in PYTHON_COMPONENTS}
    for component in components:
        python_component = python_by_key.get(component.key)
        if python_component is None and component.key != "pah_shared":
            continue
        try:
            repo = require_source(root, component.key)
        except SourceLocationError as exc:
            raise ComponentVersionError(str(exc)) from exc
        if any(existing.resolve() == repo.resolve() for _, existing in targets):
            continue
        targets.append((python_component.label if python_component else component.label, repo))
    return targets


def run_selected_compatibility_tests(root: Path, components: Sequence[GitComponent]) -> dict:
    python = _venv_python(root)
    if not python.is_file():
        raise ComponentVersionError("PAH .venv is missing. Run ./scripts/setup.sh first.")
    targets = _test_targets(root, components)
    try:
        ensure_compatibility_test_dependencies(root, python)
    except LifecycleError as exc:
        raise ComponentVersionError(str(exc)) from exc

    results: list[dict] = []
    overall = True
    for label, repo in targets:
        if not (repo / "tests").resolve().is_relative_to(repo.resolve()):
            raise ComponentVersionError(f"{label}: test directory escapes source owner")
        if not (repo / "tests").is_dir():
            results.append({"label": label, "status": "skipped", "reason": "no tests directory"})
            continue
        result = _run([python, "-m", "pytest", "-q"], cwd=repo, check=False, capture=True)
        passed = result.returncode == 0
        overall = overall and passed
        results.append({
            "label": label,
            "status": "passed" if passed else "failed",
            "returncode": result.returncode,
            "stdout": (result.stdout or "")[-8000:],
            "stderr": (result.stderr or "")[-4000:],
        })
    return {"ok": overall, "results": results, "checked_at": _utc_now()}


def repository_request(operation: str, payload: object) -> dict:
    """Validate the exact HTTP mutation/plan contract before invoking Git."""
    required = {"plan": {"keys"}, "fetch": {"keys", "allow_network"},
                "apply": {"keys", "plan_tokens"}}[operation]
    if not isinstance(payload, dict) or set(payload) != required:
        raise ComponentVersionError("Provide an explicit repository selection and only the fields for this operation.")
    keys = payload["keys"]
    if (not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not k for k in keys)
            or len(set(keys)) != len(keys)):
        raise ComponentVersionError("Select distinct repository keys explicitly.")
    if operation == "fetch" and type(payload["allow_network"]) is not bool:
        raise ComponentVersionError("Network authorization must be an explicit boolean.")
    if operation == "apply":
        tokens = payload["plan_tokens"]
        if (not isinstance(tokens, dict) or set(tokens) != set(keys) or
                any(not isinstance(t, str) or len(t) != 64 or any(c not in "0123456789abcdef" for c in t) for t in tokens.values())):
            raise ComponentVersionError("One valid reviewed plan token is required for each selected repository.")
    return payload


class ComponentVersionManager:
    """Stateful coordinator used by the PAH version/dependency panel."""

    def __init__(self, root: str | Path, components: Sequence[GitComponent] | None = None):
        self.root = Path(root).resolve()
        self.components = tuple(components) if components is not None else (
            *GIT_COMPONENTS, *(GitComponent(key=c.key, label=c.label, path=c.legacy_path,
                                          required=c.required_in_all_profiles)
                               for c in (ECOSYSTEM.component("pah"), ECOSYSTEM.component("pah_shared")))
        )
        self._by_key = {item.key: item for item in self.components}
        self._lock = threading.RLock()
        self._last_fetch_at: str | None = None
        self._compatibility: dict = {"status": "unknown", "checked_at": None, "results": []}

    def configure_source_only(self, key: str, path: str | None) -> dict:
        """Configure an explicit standalone source path without touching its contents."""
        with self._lock:
            if key == "pah" or (key not in self._by_key and key != "pah_shared"):
                raise ComponentVersionError(f"Unknown managed component {key!r}.")
            try:
                configure_source(self.root, key, path)
            except (SourceLocationError, OSError) as exc:
                raise ComponentVersionError(str(exc)) from exc
            self._compatibility = {"status": "unknown", "checked_at": None, "results": []}
            return source_configuration(self.root)

    def source_configuration(self) -> dict:
        with self._lock:
            return source_configuration(self.root)

    def set_source_location(self, key: str, path: str | None) -> dict:
        # Preserve the legacy component-version response contract.
        with self._lock:
            self.configure_source_only(key, path)
            return self.snapshot()

    def _select(self, keys: Iterable[str] | None) -> tuple[GitComponent, ...]:
        if keys is None:
            return tuple(resolved_git_component(self.root, item) for item in self.components if item.key not in {"pah", "pah_shared"})
        normalized: list[GitComponent] = []
        seen: set[str] = set()
        for raw in keys:
            key = str(raw).strip()
            if not key or key in seen:
                continue
            component = self._by_key.get(key)
            if component is None:
                raise ComponentVersionError(f"Unknown managed component {key!r}.")
            seen.add(key)
            normalized.append(resolved_git_component(self.root, component))
        if not normalized:
            raise ComponentVersionError("Select at least one managed component.")
        return tuple(normalized)

    def snapshot(self) -> dict:
        from .external_policy import external_decision
        with self._lock:
            items = [component_version_snapshot(self.root, component) for component in self.components]
            counts: dict[str, int] = {}
            for item in items:
                counts[item["status"]] = counts.get(item["status"], 0) + 1
            actionable = sum(
                1 for item in items if item["status"] in {"update_available", "pinned_mismatch", "ahead_local", "diverged", "modified_worktree", "conflict",
                                         "detached", "unborn", "operation_in_progress", "inspection_error",
                                         "invalid", "unverified", "resolution_error", "remote_unknown", "worktree_unverified"}
            )
            return {
                "root": str(self.root),
                "git_available": bool(_is_git_repo(self.root)),
                "components": items,
                "summary": {
                    "total": len(items),
                    "actionable": actionable,
                    "counts": counts,
                },
                "last_fetch_at": self._last_fetch_at,
                "network_refresh_permitted": any(external_decision(self.root, "git_refresh", transport=t)["permitted"] for t in ("ssh", "https")),
                "compatibility": dict(self._compatibility),
            }

    def _update_keys(self, keys: Iterable[str] | None) -> tuple[str, ...]:
        if isinstance(keys, (str, bytes, dict)) or keys is None or not isinstance(keys, Iterable):
            raise ComponentVersionError("Explicitly select canonical standalone components.")
        selected = []
        for key in keys:
            if not isinstance(key, str) or key not in self._by_key:
                raise ComponentVersionError("Unknown managed component selection.")
            if key not in ECOSYSTEM.components:
                raise ComponentVersionError("Legacy embedded or custom repositories are not update targets.")
            if key not in selected:
                selected.append(key)
        if not selected:
            raise ComponentVersionError("Explicitly select canonical standalone components.")
        return tuple(selected)

    def plan_update(self, keys: Iterable[str]) -> dict:
        from .repository_updates import plan_update, RepositoryUpdateError, RepositoryInspectionError
        with self._lock:
            try:
                return {"plans": [plan_update(self.root, key) for key in self._update_keys(keys)]}
            except (RepositoryUpdateError, RepositoryInspectionError, OSError, ValueError) as exc:
                raise ComponentVersionError(str(exc)) from exc

    def fetch(self, keys: Iterable[str] | None = None, *, allow_network: bool = False) -> dict:
        from .repository_updates import refresh_upstream, RepositoryUpdateError, RepositoryInspectionError
        with self._lock:
            selected = self._update_keys(keys)
            fetched = []
            try:
                for key in selected:
                    fetched.append(refresh_upstream(self.root, key, allow_network=allow_network))
            except (RepositoryUpdateError, RepositoryInspectionError, OSError, ValueError) as exc:
                completed = ", ".join(item["key"] for item in fetched) or "none"
                raise ComponentVersionError(f"Refresh stopped; completed: {completed}. {exc}") from exc
            self._last_fetch_at = _utc_now()
            return {"fetched": fetched, **self.snapshot()}

    def update(self, keys: Iterable[str], *, run_tests: bool = False, plan_tokens: dict | None = None) -> dict:
        from .repository_updates import apply_update, plan_update, RepositoryUpdateError, RepositoryInspectionError
        with self._lock:
            selected = self._update_keys(keys)
            if run_tests:
                raise ComponentVersionError("Run compatibility tests separately after installation reconciliation.")
            if not isinstance(plan_tokens, dict) or set(plan_tokens) != set(selected):
                raise ComponentVersionError("Review exact update plans first; one plan token per selected component is required.")
            results = []
            try:
                # Preflight the whole selection before changing the first checkout.
                for key in selected:
                    if plan_update(self.root, key)["plan_token"] != plan_tokens[key]:
                        raise RepositoryUpdateError(f"{key}: reviewed plan is stale.")
                # A partial batch may change sources before a later failure.
                self._compatibility = {"status": "unknown", "checked_at": None, "results": []}
                for key in selected:
                    results.append(apply_update(self.root, key, plan_token=plan_tokens[key]))
            except (RepositoryUpdateError, RepositoryInspectionError, OSError, ValueError) as exc:
                completed = ", ".join(item["key"] for item in results) or "none"
                raise ComponentVersionError(f"Update stopped; completed: {completed}. {exc}") from exc
            self._compatibility = {"status": "unknown", "checked_at": None, "results": []}
            return {"updated": {"components": results, "parent_changes": {}},
                    "requested_keys": list(selected), "expanded_keys": list(selected),
                    "installs": [], "compatibility_run": None, **self.snapshot()}

    def restore_pinned(self, keys: Iterable[str]) -> dict:
        raise ComponentVersionError("A standalone repository has no parent-pinned revision to restore.")

    def test(self, keys: Iterable[str] | None = None) -> dict:
        with self._lock:
            selected = self._select(keys)
            report = run_selected_compatibility_tests(self.root, selected)
            self._compatibility = {
                "status": "passed" if report["ok"] else "failed",
                "checked_at": report["checked_at"],
                "results": report["results"],
            }
            return {"compatibility_run": report, **self.snapshot()}

    def record(self, keys: Iterable[str], *, message: str | None = None) -> dict:
        raise ComponentVersionError("A standalone repository owns its own Git history; parent gitlink recording is disabled.")
