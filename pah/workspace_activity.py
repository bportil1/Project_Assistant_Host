"""Read-only workspace/host-scoped module instance and job summaries.

Only the exact registered module instance in the requested workspace may
contribute activity. Module-type-only and global host readers are deliberately
excluded because their individual jobs do not carry proved workspace identity.
No module process or workspace selection is changed by this view.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def instance_activity_for_workspace(
    routes: Iterable[Mapping[str, Any]],
    readers: Mapping[str, Any],
    *,
    workspace_id: str,
    host_instance_id: str,
) -> dict[str, Any]:
    """Summarize registered instances and explicitly instance-addressed jobs.

    Instance ``host_project_id`` is a legacy path/context string, not a proven
    first-class workspace project ID. This function never infers that mapping.
    """
    instances: list[dict[str, Any]] = []
    job_count = 0
    monitored_count = 0
    for route in routes:
        if not isinstance(route, Mapping):
            continue
        if route.get("workspace_id") != workspace_id or route.get("owner_instance_id") != host_instance_id:
            continue
        identity = route.get("module_instance_id")
        module = route.get("module_id")
        if not isinstance(identity, str) or not identity or not isinstance(module, str) or not module:
            continue
        entry: dict[str, Any] = {
            "module_id": module,
            "module_instance_id": identity,
            "host_project_id": route.get("host_project_id") if isinstance(route.get("host_project_id"), str) else None,
            "lifecycle": str(route.get("lifecycle") or "unreported"),
            "managed_process": route.get("managed_process") is True,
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
                        entry["jobs"].append({
                            "job_id": job_id,
                            "label": str(job.get("label") or job_id),
                            "state": str(job.get("state") or "unknown"),
                            "reported_state": str(job.get("reported_state") or job.get("state") or "unknown"),
                            "observation_status": str(job.get("observation_status") or "not_reported"),
                            "updated_at": str(job.get("updated_at") or ""),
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
        "scope": "explicit PAH host and workspace instance registration; exact instance-addressed job readers only",
    }
