"""INT-01-03D host-owned process policy binding and read-only diagnostics.

Environment values are a launch-time snapshot, not a security sandbox. The
canonical file path lets future owner integrations re-read the live revision.
Existing isolated launch recipes are intentionally always offline.
"""
from __future__ import annotations

import os
from pathlib import Path

from .external_policy import policy_path, policy_snapshot

HOST_ROOT = Path(__file__).resolve().parents[1]
OFFLINE_KEYS = ("PAH_LOCAL_ONLY", "PIP_NO_INDEX")


def _offline(value: str) -> bool:
    return value.strip().lower() not in ("", "0", "false", "no", "off")


def bind_runtime_policy(root: Path, environment: dict[str, str], *, isolated: bool) -> dict:
    """Mutate only the new child environment, after adapter overrides.

    Parent or adapter hard restrictions may narrow, never widen, permission.
    The fixed isolated recipe is a separate hard restriction, not a second
    user-configurable policy. A missing or corrupt policy denies by default.
    """
    parent = os.environ
    snapshot = policy_snapshot(root)
    hard = [key for key in OFFLINE_KEYS if _offline(parent.get(key, ""))
            or _offline(environment.get(key, ""))]
    permitted = bool(snapshot["base_external_permitted"] and not hard and not isolated)
    if not permitted:
        environment.update(PAH_LOCAL_ONLY="1", PIP_NO_INDEX="1")
    # Never broaden the parent's Git transport allowlist, even if the adapter
    # requests a wider one or the isolated recipe would ordinarily allow file.
    allowed = {"file", "ssh", "https"} if permitted else {"file"}
    for source in (parent, environment):
        if "GIT_ALLOW_PROTOCOL" in source:
            limit = set(source["GIT_ALLOW_PROTOCOL"].split(":")) - {""}
            allowed &= limit
    environment["GIT_ALLOW_PROTOCOL"] = ":".join(sorted(allowed))
    environment.update({
        "PAH_EXTERNAL_POLICY_FILE": str(policy_path(root)),
        "PAH_EXTERNAL_POLICY_REVISION": snapshot["revision"] or "invalid",
        "PAH_EXTERNAL_POLICY_ALLOW": "1" if permitted else "0",
    })
    return {"revision": snapshot["revision"], "valid": snapshot["valid"],
            "launch_external_permitted": permitted, "isolated_offline": isolated,
            "hard_offline_overrides": hard, "owner_enforcement_verified": False}


def runtime_policy_diagnostic(launch: dict, current: dict) -> dict:
    """A live file binding does not prove that an owner consumed an update."""
    changed = (launch["revision"] != current["revision"] or
               not launch["valid"] or not current["valid"] or
               (launch["launch_external_permitted"] and not current["base_external_permitted"]))
    return {**launch, "current_revision": current["revision"],
            "current_host_external_permitted": current["base_external_permitted"],
            "policy_changed_since_launch": changed,
            "restart_required_to_refresh_launch_environment": changed,
            "live_owner_enforcement_verified": False}
