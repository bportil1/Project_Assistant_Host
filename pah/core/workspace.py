from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any, Iterator
from uuid import uuid4

from .file_locking import interprocess_lock


class WorkspaceError(ValueError):
    pass


RESOURCE_ROLES = (
    "repository",
    "documents",
    "papers",
    "bibliography",
    "datasets",
    "assets",
    "notes",
    "outputs",
    "archive",
)

SYNC_POLICIES = (
    "externally_managed",
    "local_only",
    "generated",
    "excluded",
)


def _clean_id(value: str, *, field_name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", str(value or "").strip().lower()).strip("-._")
    if not cleaned:
        raise WorkspaceError(f"{field_name} must not be empty.")
    return cleaned


def _clean_module_id(value: str) -> str:
    module_id = str(value or "").strip()
    if not module_id:
        raise WorkspaceError("module id must not be empty.")
    return module_id


def _relative_resource_path(value: str | Path | None) -> str:
    raw = str(value or "").strip()
    if not raw or raw == ".":
        return ""
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise WorkspaceError("Workspace resource subpaths must stay relative to their registered root.")
    return candidate.as_posix().strip("/")


class WorkspaceManager:
    """Persist PAH research-workspace state outside user projects.

    PAH historically treated a workspace as one physical directory.  The
    research-workspace model keeps that interface working while adding a
    logical layer:

        research workspace -> resource role -> registered root -> local path

    Workspace definitions therefore keep stable logical root identifiers while
    each PAH installation stores its own local filesystem mapping for those
    roots.  Existing callers may continue to use ``root``/``open``; ``root`` is
    the active workspace's repository resource when one is configured.
    """

    schema_version = 4

    def __init__(
        self,
        state_dir: str | Path | None = None,
        *,
        persist_active_workspace: bool = True,
        initial_workspace_id: str | None = None,
    ) -> None:
        default_dir = Path.home() / ".local" / "share" / "pah"
        self.state_dir = Path(state_dir or os.environ.get("PAH_STATE_DIR", default_dir)).expanduser()
        self.state_file = self.state_dir / "state.json"
        self._catalog_lock_file = self.state_dir / "state.json.lock"
        self._lock = RLock()
        self._available_module_ids: tuple[str, ...] = ()
        self._persist_active_workspace = bool(persist_active_workspace)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._state = self._load()
        persisted_active = self._state.get("active_workspace_id")
        selected = str(initial_workspace_id).strip() if initial_workspace_id else persisted_active
        self._active_workspace_id = str(selected) if selected else None
        self._current_root = self._state.get("current_root")
        self._host_project: tuple[str, str, Path] | None = None
        if initial_workspace_id and str(initial_workspace_id).strip() != str(persisted_active or ""):
            repository = self.resolve_resource("repository", workspace_id=self._active_workspace_id)
            self._current_root = str(repository) if repository else None

    @classmethod
    def _empty_state(cls) -> dict[str, Any]:
        return {
            "schema_version": cls.schema_version,
            "current_root": None,
            "recent_roots": [],
            "environments": {},
            "active_workspace_id": None,
            "research_workspaces": {},
            "shared_roots": {},
        }

    def _load(self, *, strict: bool = False) -> dict[str, Any]:
        if not self.state_file.exists():
            return self._empty_state()
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            if strict:
                raise WorkspaceError(f"Cannot modify an unreadable workspace catalog: {self.state_file}") from exc
            return self._empty_state()
        defaults = self._empty_state()
        for key, value in defaults.items():
            data.setdefault(key, value)
        data["schema_version"] = self.schema_version
        if not isinstance(data.get("research_workspaces"), dict):
            data["research_workspaces"] = {}
        if not isinstance(data.get("shared_roots"), dict):
            data["shared_roots"] = {}
        # Preserve legacy role-based resource bindings exactly. A repository
        # role is not silently reinterpreted as a preferred/primary project.
        for workspace in data["research_workspaces"].values():
            if isinstance(workspace, dict) and not isinstance(workspace.get("projects"), list):
                workspace["projects"] = []
        return data

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        """Read-modify-write under one lock shared by *all* PAH processes.

        A process-local RLock cannot protect a catalog loaded by another PAH
        host.  Always reload inside the advisory file lock before applying an
        update; the active workspace selection stays local when persistence
        is disabled for this host instance.
        """
        with self._lock:
            with interprocess_lock(self._catalog_lock_file):
                self._state = self._load(strict=True)
                yield

    def _save(self) -> None:
        """Atomically commit state while the caller holds _transaction()."""
        payload = json.dumps(self._state, indent=2).encode("utf-8")
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=".state-", suffix=".tmp", dir=self.state_dir, delete=False
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.state_file)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _workspace(self, workspace_id: str | None = None) -> dict[str, Any] | None:
        selected = workspace_id or self._active_workspace_id
        if not selected:
            return None
        return self._state.get("research_workspaces", {}).get(str(selected))

    def _require_workspace(self, workspace_id: str | None = None) -> dict[str, Any]:
        workspace = self._workspace(workspace_id)
        if workspace is None:
            requested = workspace_id or self._active_workspace_id or "<active>"
            raise WorkspaceError(f"Unknown research workspace: {requested}")
        return workspace

    def _unique_workspace_id(self, preferred: str) -> str:
        base = _clean_id(preferred, field_name="workspace id")
        existing = self._state.get("research_workspaces", {})
        if base not in existing:
            return base
        for _ in range(100):
            candidate = f"{base}-{uuid4().hex[:6]}"
            if candidate not in existing:
                return candidate
        raise WorkspaceError("Could not allocate a unique workspace id.")

    @property
    def active_workspace_id(self) -> str | None:
        return str(self._active_workspace_id) if self._active_workspace_id else None

    def _select_active_workspace(self, workspace_id: str | None, current_root: Path | None) -> None:
        """Change this manager's active workspace without requiring global singleton state.

        Direct ``WorkspaceManager`` users keep the legacy persisted selection by
        default. PAH runtime instances opt out so two processes can select
        different workspaces while sharing the same durable workspace catalog.
        """
        self._host_project = None
        self._active_workspace_id = str(workspace_id) if workspace_id else None
        self._current_root = str(current_root) if current_root else None
        if self._persist_active_workspace:
            self._state["active_workspace_id"] = self._active_workspace_id
            self._state["current_root"] = self._current_root

    @property
    def active_workspace_name(self) -> str | None:
        workspace = self._workspace()
        return str(workspace.get("name")) if workspace else None

    def configure_available_modules(self, module_ids) -> tuple[str, ...]:
        """Bind the host's installed module catalog to workspace defaults.

        Workspace persistence intentionally does not import the module registry.
        The host supplies installed module identifiers after discovery. Existing
        pre-Sprint-1 workspaces are migrated once to enable every module that is
        installed at migration time; later installs do not silently change an
        explicitly stored workspace profile.
        """
        normalized = tuple(dict.fromkeys(
            _clean_module_id(value) for value in (module_ids or ())
        ))
        with self._transaction():
            self._available_module_ids = normalized
            changed = False
            for workspace in self._state.get("research_workspaces", {}).values():
                if not isinstance(workspace.get("enabled_modules"), list):
                    workspace["enabled_modules"] = list(normalized)
                    changed = True
            if changed:
                self._save()
        return normalized

    def enabled_modules(self, workspace_id: str | None = None) -> tuple[str, ...]:
        workspace = self._workspace(workspace_id)
        if workspace is None:
            return self._available_module_ids
        raw = workspace.get("enabled_modules")
        if not isinstance(raw, list):
            # Defensive compatibility for callers that inspect a manager before
            # the host has had a chance to run configure_available_modules().
            return self._available_module_ids
        return tuple(str(value) for value in raw if str(value).strip())

    def is_module_enabled(self, module_id: str, *, workspace_id: str | None = None) -> bool:
        module_id = _clean_module_id(module_id)
        return module_id in self.enabled_modules(workspace_id)

    def set_enabled_modules(self, workspace_id: str, module_ids) -> dict[str, Any]:
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        normalized = list(dict.fromkeys(
            _clean_module_id(value) for value in (module_ids or ())
        ))
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            workspace["enabled_modules"] = normalized
            self._save()
        return self.workspace_snapshot(workspace_id)

    def set_module_enabled(self, workspace_id: str, module_id: str, enabled: bool) -> dict[str, Any]:
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        module_id = _clean_module_id(module_id)
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            current = list(self.enabled_modules(workspace_id))
            if enabled and module_id not in current:
                current.append(module_id)
            elif not enabled:
                current = [value for value in current if value != module_id]
            workspace["enabled_modules"] = current
            self._save()
        return self.workspace_snapshot(workspace_id)

    def _resolved_resource(self, role: str, workspace_id: str | None = None) -> dict[str, Any] | None:
        role = str(role or "").strip().lower()
        if role not in RESOURCE_ROLES:
            raise WorkspaceError(f"Unknown workspace resource role: {role}")
        workspace = self._workspace(workspace_id)
        if workspace is None:
            return None
        binding = dict(workspace.get("resources", {}).get(role) or {})
        root_id = binding.get("root_id")
        if not root_id:
            return None
        registered = self._state.get("shared_roots", {}).get(root_id)
        if not isinstance(registered, dict):
            return {
                "role": role,
                "root_id": root_id,
                "relative_path": binding.get("relative_path", ""),
                "path": None,
                "available": False,
                "status": "unmapped_root",
            }
        raw_local = str(registered.get("local_path") or "").strip()
        if not raw_local:
            resolved = None
        else:
            base = Path(raw_local).expanduser()
            relative = _relative_resource_path(binding.get("relative_path"))
            resolved = (base / relative).resolve() if relative else base.resolve()
        available = bool(resolved and resolved.exists() and resolved.is_dir())
        return {
            "role": role,
            "root_id": root_id,
            "root_name": registered.get("name") or root_id,
            "relative_path": binding.get("relative_path", ""),
            "path": str(resolved) if resolved else None,
            "available": available,
            "status": "available" if available else "unavailable",
            "sync_policy": registered.get("sync_policy", "externally_managed"),
            "transport_hint": registered.get("transport_hint"),
        }

    def select_host_project(self, workspace_id: str, project_id: str, *, expected_root: Path) -> None:
        """Explicit instance-local selection; never rewrite catalog resource mappings."""
        with self._transaction():
            project = self.require_project(workspace_id, project_id)
            if not project['available'] or Path(project['path']) != expected_root:
                raise WorkspaceError('Selected project changed; review the workspace and retry.')
            self._active_workspace_id = workspace_id
            self._host_project = (workspace_id, project['id'], expected_root)
            self._current_root = None

    @property
    def selected_workspace_project_id(self) -> str | None:
        return self._host_project[1] if self._host_project else None

    def _host_project_resource(self) -> dict[str, Any] | None:
        if not self._host_project:
            return None
        workspace_id, project_id, root = self._host_project
        try:
            project = self.require_project(workspace_id, project_id)
        except WorkspaceError:
            return None
        if not project['available'] or Path(project['path']) != root:
            return None
        return {**project, 'role': 'repository'}

    def effective_resources(self) -> dict[str, Any]:
        if self._host_project:
            resource = self._host_project_resource()
            return {'repository': resource} if resource else {}
        return self.workspace_snapshot().get('resources', {})

    def resolve_resource(self, role: str, *, workspace_id: str | None = None) -> Path | None:
        if self._host_project and workspace_id is None:
            if role not in RESOURCE_ROLES:
                raise WorkspaceError(f"Unknown workspace resource role: {role}")
            # Project-specific selection must not inherit another project's
            # workspace-wide document, output or other resource locations.
            resource = self._host_project_resource() if role == 'repository' else None
        else:
            resource = self._resolved_resource(role, workspace_id)
        if not resource or not resource.get("available") or not resource.get("path"):
            return None
        return Path(resource["path"])

    def require_resource(self, role: str, *, workspace_id: str | None = None) -> Path:
        path = self.resolve_resource(role, workspace_id=workspace_id)
        if path is None:
            raise WorkspaceError(f"Workspace resource {role!r} is not mapped to an available directory.")
        return path

    def resolved_resources(self, *, workspace_id: str | None = None) -> dict[str, Path]:
        result: dict[str, Path] = {}
        for role in RESOURCE_ROLES:
            path = self.resolve_resource(role, workspace_id=workspace_id)
            if path is not None:
                result[role] = path
        return result

    @property
    def root(self) -> Path | None:
        repository = self.resolve_resource("repository")
        if repository is not None:
            return repository
        if self._host_project:
            return None  # Never fall back after the selected project disappears.
        raw = self._current_root
        if not raw:
            return None
        path = Path(raw)
        return path.resolve() if path.is_dir() else None

    def require_root(self) -> Path:
        root = self.root
        if root is None:
            raise WorkspaceError("No repository root is available for the active workspace.")
        return root

    def register_root(
        self,
        root_id: str,
        *,
        name: str | None = None,
        role: str | None = None,
        path: str | Path | None = None,
        sync_policy: str = "externally_managed",
        transport_hint: str | None = None,
    ) -> dict[str, Any]:
        root_id = _clean_id(root_id, field_name="root id")
        normalized_role = str(role or "").strip().lower() or None
        if normalized_role is not None and normalized_role not in RESOURCE_ROLES:
            raise WorkspaceError(f"Unknown workspace resource role: {normalized_role}")
        normalized_policy = str(sync_policy or "externally_managed").strip().lower()
        if normalized_policy not in SYNC_POLICIES:
            raise WorkspaceError(f"Unknown sync policy: {normalized_policy}")
        local_path = None
        if path is not None and str(path).strip():
            candidate = Path(path).expanduser()
            if candidate.exists() and not candidate.is_dir():
                raise WorkspaceError(f"Registered root is not a directory: {candidate}")
            local_path = str(candidate.resolve())
        with self._transaction():
            roots = self._state.setdefault("shared_roots", {})
            existing = dict(roots.get(root_id) or {})
            roots[root_id] = {
                "id": root_id,
                "name": str(name or existing.get("name") or root_id).strip(),
                "role": normalized_role if normalized_role is not None else existing.get("role"),
                "local_path": local_path if path is not None else existing.get("local_path"),
                "sync_policy": normalized_policy,
                "transport_hint": (
                    str(transport_hint).strip() if transport_hint is not None and str(transport_hint).strip() else None
                ),
            }
            self._save()
        return self.shared_root(root_id)

    def shared_root(self, root_id: str) -> dict[str, Any]:
        root_id = _clean_id(root_id, field_name="root id")
        raw = self._state.get("shared_roots", {}).get(root_id)
        if not isinstance(raw, dict):
            raise WorkspaceError(f"Unknown registered root: {root_id}")
        local_path = raw.get("local_path")
        candidate = Path(local_path).expanduser() if local_path else None
        return {
            **raw,
            "available": bool(candidate and candidate.exists() and candidate.is_dir()),
        }

    def create_workspace(
        self,
        name: str,
        *,
        workspace_id: str | None = None,
        activate: bool = False,
        enabled_modules=None,
        resources: dict[str, Any] | None = None,
        projects: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a research workspace, optionally with its initial resource map.

        ``resources`` uses the same logical bindings as :meth:`set_resource`::

            {"documents": {"root_id": "writing", "relative_path": "paper"}}

        Every binding is validated before state is mutated so the initialization
        UI cannot leave a half-created workspace when one resource is invalid.
        Availability of a registered root is deliberately a host/UI concern: a
        portable workspace may legitimately reference a root that is unmapped on
        another machine.
        """
        display_name = str(name or "").strip()
        if not display_name:
            raise WorkspaceError("Workspace name must not be empty.")
        if resources is not None and not isinstance(resources, dict):
            raise WorkspaceError("Workspace resources must be a mapping by resource role.")

        with self._transaction():
            selected_id = _clean_id(workspace_id, field_name="workspace id") if workspace_id else self._unique_workspace_id(display_name)
            if selected_id in self._state.get("research_workspaces", {}):
                raise WorkspaceError(f"Research workspace already exists: {selected_id}")

            resource_bindings: dict[str, dict[str, str]] = {}
            for raw_role, raw_binding in (resources or {}).items():
                role = str(raw_role or "").strip().lower()
                if role not in RESOURCE_ROLES:
                    raise WorkspaceError(f"Unknown workspace resource role: {role}")
                if raw_binding in (None, ""):
                    continue
                if not isinstance(raw_binding, dict):
                    raise WorkspaceError(f"Resource mapping for {role} must be an object.")
                root_id = _clean_id(raw_binding.get("root_id", ""), field_name="root id")
                if root_id not in self._state.get("shared_roots", {}):
                    raise WorkspaceError(f"Unknown registered root: {root_id}")
                resource_bindings[role] = {
                    "root_id": root_id,
                    "relative_path": _relative_resource_path(raw_binding.get("relative_path")),
                }

            # Validate every first-class project before committing any workspace.
            if projects is not None and not isinstance(projects, list):
                raise WorkspaceError("Initial projects must be a list.")
            project_bindings = []
            seen_ids, seen_paths = set(), set()
            for item in projects or []:
                if not isinstance(item, dict):
                    raise WorkspaceError("Each initial project must be an object.")
                project_name = str(item.get("name") or "").strip()
                if not project_name:
                    raise WorkspaceError("Project name must not be empty.")
                project_id = _clean_id(item.get("id") or project_name, field_name="project id")
                root_id = _clean_id(item.get("root_id"), field_name="root id")
                if root_id not in self._state.get("shared_roots", {}):
                    raise WorkspaceError(f"Unknown registered root: {root_id}")
                binding = {"id": project_id, "name": project_name, "root_id": root_id,
                           "relative_path": _relative_resource_path(item.get("relative_path"))}
                snapshot = self._project_snapshot(binding)
                if not snapshot["available"]:
                    raise WorkspaceError(f"Project {project_name!r} is not available: {snapshot['status']}")
                if project_id in seen_ids or snapshot["path"] in seen_paths:
                    raise WorkspaceError("Initial project identities and resolved paths must be distinct.")
                seen_ids.add(project_id)
                seen_paths.add(snapshot["path"])
                project_bindings.append(binding)

            default_modules = self._available_module_ids if enabled_modules is None else enabled_modules
            module_profile = list(dict.fromkeys(
                _clean_module_id(value) for value in (default_modules or ())
            ))
            self._state.setdefault("research_workspaces", {})[selected_id] = {
                "id": selected_id,
                "name": display_name,
                "resources": resource_bindings,
                "enabled_modules": module_profile,
                "projects": project_bindings,
            }
            if activate:
                repository = self.resolve_resource("repository", workspace_id=selected_id)
                self._select_active_workspace(selected_id, repository)
                if repository:
                    recent = [p for p in self._state.get("recent_roots", []) if p != str(repository)]
                    recent.insert(0, str(repository))
                    self._state["recent_roots"] = recent[:12]
            self._save()
        return self.workspace_snapshot(selected_id)

    def _project_snapshot(self, project: dict[str, Any]) -> dict[str, Any]:
        """Resolve a project binding read-only, without selecting a workspace.

        Project roots are registered local sources, not paths supplied by an
        arbitrary module instance or a browser URL. Symlink escapes are not
        considered valid registered-root descendants.
        """
        root_id = str(project["root_id"])
        root = self._state.get("shared_roots", {}).get(root_id)
        relative = str(project.get("relative_path") or "")
        resolved = None
        available = False
        status = "unmapped_root"
        if isinstance(root, dict) and root.get("local_path"):
            base = Path(str(root["local_path"])).expanduser().resolve()
            candidate = (base / relative).resolve()
            if candidate.is_relative_to(base):
                resolved = candidate
                available = candidate.is_dir()
                status = "available" if available else "unavailable"
            else:
                status = "outside_root"
        return {
            "id": project["id"], "name": project["name"],
            "root_id": root_id, "relative_path": relative,
            "path": str(resolved) if resolved is not None else None,
            "available": available, "status": status,
        }

    def projects(self, workspace_id: str) -> list[dict[str, Any]]:
        """Return every first-class project of one workspace, with no primary."""
        workspace = self._require_workspace(workspace_id)
        return [self._project_snapshot(project) for project in workspace.get("projects", [])]

    def require_project(self, workspace_id: str, project_id: str) -> dict[str, Any]:
        normalized = _clean_id(project_id, field_name="project id")
        for project in self.projects(workspace_id):
            if project["id"] == normalized:
                return project
        raise WorkspaceError(f"Unknown project {normalized!r} in workspace {workspace_id!r}")

    def add_project(
        self, workspace_id: str, name: str, *, root_id: str,
        relative_path: str | Path | None = None, project_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a first-class project, with no implicit active/primary project.

        A source root can be referenced by multiple workspaces. No filesystem
        data is copied or modified and no running module is retargeted.
        """
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        display_name = str(name or "").strip()
        if not display_name:
            raise WorkspaceError("Project name must not be empty.")
        root_id = _clean_id(root_id, field_name="root id")
        relative = _relative_resource_path(relative_path)
        normalized_id = _clean_id(project_id or display_name, field_name="project id")
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            registered = self._state.get("shared_roots", {}).get(root_id)
            if not isinstance(registered, dict):
                raise WorkspaceError(f"Unknown registered root: {root_id}")
            # Never store a symlink escape even if it currently exists; the
            # resolved path must remain inside the registered source tree.
            if registered.get("local_path"):
                base = Path(str(registered["local_path"])).expanduser().resolve()
                candidate = (base / relative).resolve()
                if not candidate.is_relative_to(base):
                    raise WorkspaceError("Project subpath escapes its registered root.")
            entries = workspace.setdefault("projects", [])
            if any(item.get("id") == normalized_id for item in entries):
                raise WorkspaceError(f"Project already exists in workspace: {normalized_id}")
            if any(item.get("root_id") == root_id and item.get("relative_path", "") == relative for item in entries):
                raise WorkspaceError("This source path is already a project in the workspace.")
            entries.append({
                "id": normalized_id, "name": display_name,
                "root_id": root_id, "relative_path": relative,
            })
            self._save()
        return self.require_project(workspace_id, normalized_id)

    def associate_legacy_repository(self, workspace_id: str, *, expected_path: str) -> dict[str, Any]:
        """Explicitly associate the currently mapped legacy repository, without activation.

        The reviewed path is checked inside the catalog transaction. Existing
        first-class projects remain unchanged; no data is copied or scanned.
        """
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            resource = self._resolved_resource("repository", workspace_id)
            if not resource or not resource["available"] or resource["path"] != expected_path:
                raise WorkspaceError("Legacy repository is unavailable or changed; reload the workspace and review its directory.")
            entries = workspace.setdefault("projects", [])
            name = str(workspace.get("name") or workspace_id)
            candidate = {"id": workspace_id, "name": name, "root_id": resource["root_id"],
                         "relative_path": resource["relative_path"]}
            snapshot = self._project_snapshot(candidate)
            if not snapshot["available"] or snapshot["path"] != expected_path:
                raise WorkspaceError("Legacy repository is not a valid project inside its registered root.")
            for item in entries:
                existing = self._project_snapshot(item)
                if existing["path"] == expected_path:
                    return existing
            ids = {item["id"] for item in entries}
            suffix = 2
            while candidate["id"] in ids:
                candidate["id"] = f"{workspace_id}-{suffix}"
                suffix += 1
            entries.append(candidate)
            self._save()
            return self._project_snapshot(candidate)

    def activate(self, workspace_id: str) -> dict[str, Any]:
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        with self._transaction():
            self._require_workspace(workspace_id)
            repository = self.resolve_resource("repository", workspace_id=workspace_id)
            self._select_active_workspace(workspace_id, repository)
            if repository:
                recent = [p for p in self._state.get("recent_roots", []) if p != str(repository)]
                recent.insert(0, str(repository))
                self._state["recent_roots"] = recent[:12]
            self._save()
        return self.workspace_snapshot(workspace_id)

    def set_resource(
        self,
        workspace_id: str,
        role: str,
        *,
        root_id: str,
        relative_path: str | Path | None = None,
    ) -> dict[str, Any]:
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        role = str(role or "").strip().lower()
        if role not in RESOURCE_ROLES:
            raise WorkspaceError(f"Unknown workspace resource role: {role}")
        root_id = _clean_id(root_id, field_name="root id")
        relative = _relative_resource_path(relative_path)
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            if root_id not in self._state.get("shared_roots", {}):
                raise WorkspaceError(f"Unknown registered root: {root_id}")
            workspace.setdefault("resources", {})[role] = {
                "root_id": root_id,
                "relative_path": relative,
            }
            if workspace_id == self.active_workspace_id and role == "repository":
                self._host_project = None
                repository = self.resolve_resource("repository", workspace_id=workspace_id)
                self._current_root = str(repository) if repository else None
                if self._persist_active_workspace:
                    self._state["current_root"] = self._current_root
            self._save()
        return self.workspace_snapshot(workspace_id)

    def remove_resource(self, workspace_id: str, role: str) -> dict[str, Any]:
        workspace_id = _clean_id(workspace_id, field_name="workspace id")
        role = str(role or "").strip().lower()
        if role not in RESOURCE_ROLES:
            raise WorkspaceError(f"Unknown workspace resource role: {role}")
        with self._transaction():
            workspace = self._require_workspace(workspace_id)
            workspace.setdefault("resources", {}).pop(role, None)
            if workspace_id == self.active_workspace_id and role == "repository":
                self._host_project = None
                self._current_root = None
                if self._persist_active_workspace:
                    self._state["current_root"] = None
            self._save()
        return self.workspace_snapshot(workspace_id)

    def open(self, path: str | Path) -> Path:
        """Open a directory through the legacy UI and promote it to a workspace.

        This keeps the existing PAH interaction intact while ensuring every new
        directory-based session also has a logical research-workspace identity.
        """
        candidate = Path(path).expanduser().resolve()
        if not candidate.exists():
            raise WorkspaceError(f"Workspace does not exist: {candidate}")
        if not candidate.is_dir():
            raise WorkspaceError(f"Workspace is not a directory: {candidate}")
        with self._transaction():
            matched_id = None
            for workspace_id in self._state.get("research_workspaces", {}):
                repository = self.resolve_resource("repository", workspace_id=workspace_id)
                if repository == candidate:
                    matched_id = workspace_id
                    break
            if matched_id is None:
                matched_id = self._unique_workspace_id(candidate.name or "workspace")
                root_id = self._unique_root_id(f"{matched_id}-repository")
                self._state.setdefault("shared_roots", {})[root_id] = {
                    "id": root_id,
                    "name": f"{candidate.name or matched_id} Repository",
                    "role": "repository",
                    "local_path": str(candidate),
                    "sync_policy": "externally_managed",
                    "transport_hint": "git",
                }
                self._state.setdefault("research_workspaces", {})[matched_id] = {
                    "id": matched_id,
                    "name": candidate.name or matched_id,
                    "resources": {
                        "repository": {"root_id": root_id, "relative_path": ""},
                    },
                    "enabled_modules": list(self._available_module_ids),
                    "projects": [],
                }
            self._select_active_workspace(matched_id, candidate)
            recent = [p for p in self._state.get("recent_roots", []) if p != str(candidate)]
            recent.insert(0, str(candidate))
            self._state["recent_roots"] = recent[:12]
            self._save()
        return candidate

    def _unique_root_id(self, preferred: str) -> str:
        base = _clean_id(preferred, field_name="root id")
        existing = self._state.get("shared_roots", {})
        if base not in existing:
            return base
        for _ in range(100):
            candidate = f"{base}-{uuid4().hex[:6]}"
            if candidate not in existing:
                return candidate
        raise WorkspaceError("Could not allocate a unique registered-root id.")

    def current_environment(self) -> str | None:
        root = self.root
        if root is None:
            return None
        return self._state.get("environments", {}).get(str(root))

    def set_environment(self, path: str | Path | None) -> str | None:
        root = self.require_root()
        with self._transaction():
            envs = self._state.setdefault("environments", {})
            if path is None:
                envs.pop(str(root), None)
                selected = None
            else:
                candidate = Path(path).expanduser()
                if not candidate.is_absolute():
                    candidate = root / candidate
                candidate = candidate.resolve()
                if not candidate.exists() or not candidate.is_dir():
                    raise WorkspaceError(f"Environment directory does not exist: {candidate}")
                envs[str(root)] = str(candidate)
                selected = str(candidate)
            self._save()
        return selected

    def workspace_snapshot(self, workspace_id: str | None = None) -> dict[str, Any]:
        workspace = self._workspace(workspace_id)
        if workspace is None:
            return {}
        selected_id = str(workspace["id"])
        resources: dict[str, Any] = {}
        for role in RESOURCE_ROLES:
            resolved = self._resolved_resource(role, selected_id)
            if resolved is not None:
                resources[role] = resolved
        return {
            "id": selected_id,
            "name": workspace.get("name") or selected_id,
            "active": selected_id == self.active_workspace_id,
            "resources": resources,
            "enabled_modules": list(self.enabled_modules(selected_id)),
            "projects": self.projects(selected_id),
        }

    def catalog_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._state = self._load(strict=True)
        workspaces = [
            self.workspace_snapshot(workspace_id)
            for workspace_id in sorted(self._state.get("research_workspaces", {}))
        ]
        roots = [
            self.shared_root(root_id)
            for root_id in sorted(self._state.get("shared_roots", {}))
        ]
        return {
            "schema_version": self.schema_version,
            "resource_roles": list(RESOURCE_ROLES),
            "sync_policies": list(SYNC_POLICIES),
            "active_workspace_id": self.active_workspace_id,
            "workspaces": workspaces,
            "shared_roots": roots,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._state = self._load(strict=True)
        root = self.root
        return {
            "root": str(root) if root else None,
            "recent": list(self._state.get("recent_roots", [])),
            "environment": self.current_environment(),
            "workspace_id": self.active_workspace_id,
            "workspace_name": self.active_workspace_name,
            "resources": self.effective_resources(),
            "workspace_project_id": self.selected_workspace_project_id,
            "enabled_modules": list(self.enabled_modules()),
        }
