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
