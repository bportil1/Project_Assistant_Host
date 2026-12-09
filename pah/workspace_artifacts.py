"""Read-only workspace artifact summary, scoped by verified publication metadata.

UI-06 deliberately does not infer workspace membership from project paths or
legacy artifacts. It neither dereferences producer files nor initiates handoffs.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping


def published_artifacts_for_workspace(
    artifacts: Iterable[Any], *, workspace_id: str, host_instance_id: str
) -> list[dict[str, Any]]:
    """Return only explicitly published records owned by this workspace/host.

    An arbitrary `project_id` or source path is never proof of workspace
    ownership. Normal publication validates these fields, but legacy direct
    artifact registration may allow forged metadata: this is a read-only
    organizational view, never an authorization boundary.
    """
    results: list[dict[str, Any]] = []
    for artifact in artifacts:
        metadata = artifact.metadata
        if not isinstance(metadata, Mapping) or metadata.get("registry_alias") or metadata.get("history_snapshot"):
            continue
        publication = metadata.get("pah_publication")
        if not isinstance(publication, Mapping):
            continue
        if publication.get("workspace_id") != workspace_id or publication.get("instance_id") != host_instance_id:
            continue
        # Do not display malformed legacy/hand-edited descriptors as validated
        # workspace publications. In particular, never guess their project.
        if (
            publication.get("module_id") != artifact.producer_module
            or not publication.get("module_instance_id")
            or not publication.get("host_project_id")
            or publication.get("host_project_id") != artifact.project_id
        ):
            continue
        results.append({
            "artifact_id": artifact.artifact_id,
            "kind": artifact.kind,
            "producer_module": artifact.producer_module,
            "module_instance_id": publication["module_instance_id"],
            "host_project_id": publication["host_project_id"],
            "created_at": artifact.created_at,
            "validation_state": artifact.validation_state,
            "schema_id": artifact.schema_id,
            "schema_version": artifact.schema_version,
        })
    results.sort(key=lambda record: (record["created_at"] or "", record["artifact_id"]), reverse=True)
    return results


def inspect_project_handoff_scope(artifact, workspace, project_id, *, host_instance_id, producer_route, receiver_route):
    """Check identity only for same-project handoff candidates; never dispatch.

    A live producer registration is required: a matching filesystem path or
    legacy publication alone cannot establish a first-class association.
    Registry descriptors are not authentication or verified artifact contents.
    """
    from .workspace_home import scoped_instance

    project = next((p for p in workspace.get("projects", ()) if p.get("id") == project_id), None)
    if not project or not project.get("available") or not project.get("path"):
        raise ValueError("Requested project is not available in this workspace")
    path = project["path"]
    workspace_id = workspace["id"]
    if artifact is None:
        raise ValueError("Unknown artifact reference")
    entries = published_artifacts_for_workspace([artifact], workspace_id=workspace_id,
                                                host_instance_id=host_instance_id)
    if not entries:
        raise ValueError("Artifact lacks matching workspace publication metadata")
    entry = entries[0]
    status = artifact.metadata.get("pah_reference_status")
    if not isinstance(status, Mapping) or status.get("state") != "active" or artifact.validation_state != "valid":
        raise ValueError("Artifact is not an active producer-validated reference")
    for route in (producer_route, receiver_route):
        if (not isinstance(route, Mapping) or not scoped_instance(route, workspace_id, host_instance_id)
                or route.get("workspace_project_id") != project_id or route.get("host_project_id") != path
                or route.get("managed_process") is not True or route.get("lifecycle") != "running"):
            raise ValueError("Instance does not have a matching current project-bound registration")
    if (producer_route["module_instance_id"] != entry["module_instance_id"]
            or producer_route.get("module_id") != entry["producer_module"]
            or entry["host_project_id"] != path):
        raise ValueError("Artifact producer registration mismatch")
    if (receiver_route["module_instance_id"] == producer_route["module_instance_id"]
            or receiver_route.get("module_id") not in workspace.get("enabled_modules", ())):
        raise ValueError("Select a distinct enabled receiving instance")
    return {"artifact_id": entry["artifact_id"], "workspace_id": workspace_id,
            "workspace_project_id": project_id, "host_instance_id": host_instance_id,
            "producer_instance_id": producer_route["module_instance_id"],
            "receiver_instance_id": receiver_route["module_instance_id"],
            "scope_check": "matching_recorded_identity", "scientific_compatibility": "not_verified",
            "artifact_bytes_verified": False, "transfer_performed": False}
