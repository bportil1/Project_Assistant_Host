"""Read-only workspace/host-scoped module instance and job summaries.

Only the exact registered module instance in the requested workspace may
contribute activity. Module-type-only and global host readers are deliberately
excluded because their individual jobs do not carry proved workspace identity.
No module process or workspace selection is changed by this view.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
import math

from .workspace_home import local_instance_url


# An unknown outcome is not evidence that a job is actively running.
REPORTED_ACTIVE_STATES = frozenset({"queued", "running", "paused", "completing"})


def _number(value: Any, *, minimum: float = 0.0, maximum: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < minimum or (maximum is not None and number > maximum):
        return None
    return number


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def instance_activity_for_workspace(
    routes: Iterable[Mapping[str, Any]],
    readers: Mapping[str, Any],
    *,
    workspace_id: str,
    host_instance_id: str,
    launch_session_id: str | None = None,
) -> dict[str, Any]:
    """Summarize registered instances and explicitly instance-addressed jobs.

    Instance ``host_project_id`` is a legacy path/context string, not a proven
    first-class workspace project ID. Only explicitly recorded
    workspace_project_id is reported as an association.
    """
    instances: list[dict[str, Any]] = []
    job_count = 0
    monitored_count = 0
    active_count = 0
    historical_count = 0
    for route in routes:
        if not isinstance(route, Mapping):
            continue
        if route.get("workspace_id") != workspace_id or route.get("owner_instance_id") != host_instance_id:
            continue
        if launch_session_id is not None and route.get("launch_session_id") != launch_session_id:
            continue
        identity = route.get("module_instance_id")
        module = route.get("module_id")
        if not isinstance(identity, str) or not identity or not isinstance(module, str) or not module:
            continue
        entry: dict[str, Any] = {
            "module_id": module,
            "module_instance_id": identity,
            "host_project_id": route.get("host_project_id") if isinstance(route.get("host_project_id"), str) else None,
            "workspace_project_id": route.get("workspace_project_id") if isinstance(route.get("workspace_project_id"), str) else None,
            "launch_session_id": route.get("launch_session_id") if isinstance(route.get("launch_session_id"), str) else None,
            "lifecycle": str(route.get("lifecycle") or "unreported"),
            "managed_process": route.get("managed_process") is True,
            "openable": local_instance_url(route) is not None,
            "monitoring": "not_attached",
            "jobs": [],
        }
        reader = readers.get(identity)
        if (getattr(reader, "module_instance_id", None) == identity
                and getattr(reader, "module_id", None) == module
                and callable(getattr(reader, "snapshot", None))):
            try:
                snapshot = reader.snapshot()
            except Exception:
                entry["monitoring"] = "unavailable"
            else:
                if (isinstance(snapshot, Mapping)
                        and snapshot.get("owner") == identity
                        and snapshot.get("module_id") == module
                        and snapshot.get("module_instance_id") == identity
                        and isinstance(snapshot.get("jobs"), list)):
                    entry["monitoring"] = "attached"
                    monitored_count += 1
                    for job in snapshot["jobs"]:
                        if not isinstance(job, Mapping) or job.get("owner") != identity:
                            continue
                        job_id = job.get("job_id")
                        if not isinstance(job_id, str) or not job_id:
                            continue
                        state = _text(job.get("state")) or "unknown"
                        active = state in REPORTED_ACTIVE_STATES
                        # This is only the producer's reported state, NOT a live
                        # PID or heartbeat verification and NOT a session proof.
                        active_count += int(active)
                        historical_count += int(not active)
                        progress = _number(job.get("progress"), maximum=1.0)
                        cpu = _number(job.get("cpu_seconds"))
                        memory = _number(job.get("rss_bytes"))
                        pid = job.get("pid")
                        entry["jobs"].append({
                            "job_id": job_id,
                            "label": _text(job.get("label")) or job_id,
                            "state": state,
                            "activity_group": "reported_active" if active else "recorded_other",
                            "reported_state": _text(job.get("reported_state")) or state,
                            "observation_status": _text(job.get("observation_status")) or "not_reported",
                            "updated_at": _text(job.get("updated_at")),
                            "started_at": _text(job.get("started_at")),
                            "last_output_at": _text(job.get("last_output_at")),
                            "progress": progress,
                            "cpu_seconds": cpu,
                            "rss_bytes": int(memory) if memory is not None else None,
                            "pid": pid if type(pid) is int and pid > 0 else None,
                            "liveness": _text(job.get("liveness")) or "not_reported",
                            "reason": _text(job.get("reason")),
                        })
                    entry["jobs"].sort(key=lambda j: (j["updated_at"], j["job_id"]), reverse=True)
                    job_count += len(entry["jobs"])
                else:
                    entry["monitoring"] = "unavailable"
        instances.append(entry)
    instances.sort(key=lambda item: (item["module_id"], item["module_instance_id"]))
    return {
        "instances": instances,
        "instance_count": len(instances),
        "monitored_instances": monitored_count,
        "job_count": job_count,
        "reported_active_count": active_count,
        "recorded_other_count": historical_count,
        "activity_semantics": "reported producer states, not a current-session or liveness guarantee",
        "launch_session_id": launch_session_id,
        "scope": ("instances launched by this session; exact instance-addressed job observations, not job initiation proof"
                  if launch_session_id is not None else
                  "explicit PAH host and workspace instance registration; exact instance-addressed job readers only"),
    }


def session_activity_from_observation(observed: Mapping[str, Any], session_id: str) -> dict[str, Any]:
    """Subset one already collected host/workspace observation without rereading jobs."""
    entries = [entry for entry in observed["instances"] if entry.get("launch_session_id") == session_id]
    jobs = [job for entry in entries for job in entry["jobs"]]
    active = sum(job["activity_group"] == "reported_active" for job in jobs)
    return {**observed, "instances": entries, "instance_count": len(entries),
            "monitored_instances": sum(entry["monitoring"] == "attached" for entry in entries),
            "job_count": len(jobs), "reported_active_count": active,
            "recorded_other_count": len(jobs) - active, "launch_session_id": session_id,
            "scope": "instances launched by this session; exact instance-addressed job observations, not job initiation proof"}
