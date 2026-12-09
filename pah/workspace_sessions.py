"""Durable PAH workspace *interface session* receipts (UI-08B).

This ledger does not own scientific jobs or child processes. Sessions are
created on opening a workspace page and explicitly closed by the user; a page
being dismissed or a host crashing does not imply completion or cancellation.
Existing module jobs have no verified session association and are never
relabelled as session-owned by this code.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import RLock
import tempfile
from typing import Any, Mapping
from uuid import uuid4


class SessionLedgerError(ValueError):
    """Invalid or conflicting workspace-session operation."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkspaceSessionLedger:
    def __init__(self, state_dir: str | Path, *, host_instance_id: str):
        self._root = Path(state_dir).expanduser().resolve() / "workspace-sessions"
        self.host_instance_id = str(host_instance_id)
        self._lock = RLock()

    def _directory(self, workspace_id: str) -> Path:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise SessionLedgerError("Valid workspace identity required")
        # Workspace identifiers are not filesystem components.
        return self._root / sha256(workspace_id.encode("utf-8")).hexdigest()

    def _path(self, workspace_id: str, session_id: str) -> Path:
        if (not isinstance(session_id, str) or len(session_id) != 32
                or any(c not in "0123456789abcdef" for c in session_id)):
            raise SessionLedgerError("Invalid session identity")
        return self._directory(workspace_id) / f"{session_id}.json"

    @staticmethod
    def _store(path: Path, record: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        serialized = (json.dumps(dict(record), ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                      + "\n").encode("utf-8")
        fd, temp_name = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def open(self, workspace_id: str) -> dict[str, Any]:
        """Start a fresh explicit page session, never silently resume one."""
        with self._lock:
            identity = uuid4().hex
            record = {
                "schema": "pah.workspace-interactive-session@1",
                "session_id": identity,
                "workspace_id": workspace_id,
                "host_instance_id": self.host_instance_id,
                "state": "open",
                "opened_at": _now(),
                "closed_at": None,
                "closure_policy": None,
                "job_attribution": "not_available_without_explicit_session_binding",
            }
            self._store(self._path(workspace_id, identity), record)
            return dict(record)

    def _read(self, workspace_id: str, session_id: str) -> dict[str, Any]:
        try:
            record = json.loads(self._path(workspace_id, session_id).read_text(encoding="utf-8"))
        except SessionLedgerError:
            raise
        except FileNotFoundError as exc:
            raise SessionLedgerError("Unknown workspace session") from exc
        except (OSError, ValueError, TypeError) as exc:
            raise SessionLedgerError("Workspace session record unreadable") from exc
        if (not isinstance(record, dict) or record.get("workspace_id") != workspace_id
                or record.get("session_id") != session_id
                or record.get("schema") != "pah.workspace-interactive-session@1"):
            raise SessionLedgerError("Workspace session identity mismatch")
        return record

    @contextmanager
    def locked_session(self, workspace_id: str, session_id: str, *, require_open: bool = True):
        """Serialize session-bound launches with closure within this host process."""
        with self._lock:
            record = self._read(workspace_id, session_id)
            if record.get("host_instance_id") != self.host_instance_id:
                raise SessionLedgerError("Session belongs to another PAH host")
            if require_open and record.get("state") != "open":
                raise SessionLedgerError("Session is not open")
            yield dict(record)

    def close(self, workspace_id: str, session_id: str, *, observed_activity: Mapping[str, Any],
              policy: str = "keep_background",
              session_activity: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Archive the interface session; **never** stop/detach producer jobs.

        ``observed_activity`` is an observation of workspace-registered
        instances, NOT evidence that any job was started by this session.
        """
        if policy != "keep_background":
            raise SessionLedgerError("Only keep_background is safe until session-owned process binding exists")
        with self._lock:
            record = self._read(workspace_id, session_id)
            if record.get("host_instance_id") != self.host_instance_id:
                raise SessionLedgerError("Session belongs to another PAH host")
            if record.get("state") == "closed":
                return dict(record)  # A repeated POST cannot change archived evidence.
            if record.get("state") != "open":
                raise SessionLedgerError("Session cannot be closed from this state")
            record.update({
                "state": "closed", "closed_at": _now(), "closure_policy": policy,
                "close_semantics": "interactive view ended; no job shutdown, detachment or outcome inferred",
                "workspace_activity_observed_at_close": dict(observed_activity),
                "workspace_activity_scope": "registered workspace instances; NOT proven session-owned jobs",
            })
            if session_activity is not None:
                if session_activity.get("launch_session_id") != session_id:
                    raise SessionLedgerError("Session observation identity mismatch")
                record["launch_session_activity_observed_at_close"] = dict(session_activity)
                record["launch_session_activity_scope"] = "instances launched by session; job states observed, not job initiation proof"
            self._store(self._path(workspace_id, session_id), record)
            return dict(record)

    def history(self, workspace_id: str) -> dict[str, Any]:
        """Return durable summaries, including unconfirmed prior open views."""
        directory = self._directory(workspace_id)
        results: list[dict[str, Any]] = []
        unreadable = 0
        if directory.exists():
            for path in directory.glob("*.json"):
                try:
                    record = self._read(workspace_id, path.stem)
                except SessionLedgerError:
                    unreadable += 1
                    continue
                observation = record.get("workspace_activity_observed_at_close") or {}
                session_observation = record.get("launch_session_activity_observed_at_close") or {}
                results.append({
                    "session_id": record["session_id"],
                    "host_instance_id": record.get("host_instance_id"),
                    "workspace_id": workspace_id,
                    "state": record.get("state"),
                    "opened_at": record.get("opened_at"),
                    "closed_at": record.get("closed_at"),
                    "closure_policy": record.get("closure_policy"),
                    "observed_instance_count": observation.get("instance_count") if isinstance(observation, dict) else None,
                    "observed_job_count": observation.get("job_count") if isinstance(observation, dict) else None,
                    "session_instance_count": session_observation.get("instance_count") if isinstance(session_observation, dict) else None,
                    "session_job_count": session_observation.get("job_count") if isinstance(session_observation, dict) else None,
                    "unconfirmed_open": record.get("state") == "open",
                })
        results.sort(key=lambda item: (str(item.get("opened_at") or ""), item["session_id"]), reverse=True)
        return {"sessions": results, "count": len(results), "unreadable_records": unreadable,
                "scope": "workspace interactive session receipts; not scientific job ownership"}
