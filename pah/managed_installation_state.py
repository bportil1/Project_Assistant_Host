"""Crash-recoverable local journal and verification receipts for managed setup."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4

SCHEMA = "pah-managed-installation@1"


def _now():
    return datetime.now(timezone.utc).isoformat()


def state_path(root):
    return Path(root).resolve()/".pah"/"managed-installation.json"


def read_state(root):
    path = state_path(root)
    if not path.exists() and not path.is_symlink():
        return {"schema": SCHEMA, "run": None, "receipts": {}}
    if path.is_symlink() or not path.is_file():
        raise ValueError("Managed installation journal is not a regular local file.")
    def unique(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError("Duplicate installation journal field.")
            data[key] = value
        return data
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if (not isinstance(data, dict) or set(data) != {"schema", "run", "receipts"}
            or data.get("schema") != SCHEMA or not isinstance(data["receipts"], dict)
            or (data["run"] is not None and not isinstance(data["run"], dict))):
        raise ValueError("Managed installation journal is invalid; preserve the file and repair its local metadata.")
    return data


def _publish(root, data):
    path = state_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Invalid managed installation journal location.")
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".managed-installation-",
                                         encoding="utf-8", delete=False) as stream:
            temp = Path(stream.name)
            os.chmod(temp, 0o600)
            json.dump(data, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


class InstallationRun:
    """Caller owns the installation execution lock for the entire operation."""
    def __init__(self, root, keys, action):
        self.root = Path(root).resolve()
        self.data = read_state(self.root)
        previous = self.data["run"]
        self.data["run"] = {
            "id": uuid4().hex, "state": "running", "phase": "preflight", "started": _now(),
            "updated": _now(), "keys": list(keys), "source_action": action,
            "source_results": [], "error": None,
            "recovering_interrupted_run": previous.get("id") if previous and previous.get("state") == "running" else None,
        }
        self.write()

    def write(self):
        self.data["run"]["updated"] = _now()
        _publish(self.root, self.data)

    def phase(self, name):
        self.data["run"]["phase"] = name
        self.write()

    def source_result(self, result):
        self.data["run"]["source_results"].append(result)
        self.write()

    def invalidate_selected(self):
        # A single pip invocation can change dependencies used by unselected
        # applications too; their receipts are rechecked by dependency hash.
        for key in self.data["run"]["keys"]:
            self.data["receipts"].pop(key, None)
        self.phase("package_reconciliation")

    def complete(self, receipts):
        self.data["receipts"].update(receipts)
        self.data["run"].update(state="completed", phase="verified", error=None)
        self.write()

    def fail(self, message):
        self.data["run"].update(state="failed", error=str(message))
        self.write()
