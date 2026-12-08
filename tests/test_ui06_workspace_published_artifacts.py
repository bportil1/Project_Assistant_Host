"""UI-06: no cross-workspace/host artifact leakage or guessed ownership."""
from __future__ import annotations

from pah.contracts.artifacts import ArtifactRef
from pah.workspace_artifacts import published_artifacts_for_workspace


def artifact(artifact_id, workspace, host="host-1", project="/projects/a", *, alias=False):
    metadata = {"pah_publication": {
        "workspace_id": workspace, "instance_id": host,
        "host_project_id": project, "module_id": "pypique",
        "module_instance_id": f"{host}:pypique:1",
    }} if workspace else {}
    if alias: metadata["registry_alias"] = True
    return ArtifactRef(
        artifact_id=artifact_id, kind="assessment", producer_module="pypique",
        project_id=project, metadata=metadata, validation_state="valid",
        created_at="2026-12-07T12:00:00Z",
    )


def test_only_explicitly_published_workspace_and_host_membership():
    entries = [
        artifact("one", "ws-a"), artifact("two", "ws-b"),
        artifact("other-host", "ws-a", host="host-2"),
        artifact("legacy", None), artifact("alias", "ws-a", alias=True),
    ]
    selected = published_artifacts_for_workspace(entries, workspace_id="ws-a", host_instance_id="host-1")
    assert [item["artifact_id"] for item in selected] == ["one"]
    assert selected[0]["host_project_id"] == "/projects/a"
    assert "location" not in selected[0]
    assert "metadata" not in selected[0]


def test_reject_mismatched_producer_or_project_without_guessing():
    forged = artifact("forged", "ws-a")
    forged.metadata["pah_publication"]["host_project_id"] = "/projects/elsewhere"
    wrong_producer = artifact("wrong", "ws-a")
    wrong_producer.metadata["pah_publication"]["module_id"] = "hsqa_dbn"
    assert published_artifacts_for_workspace([forged,wrong_producer], workspace_id="ws-a", host_instance_id="host-1") == []


def test_result_is_deterministic_and_includes_no_legacy_or_historical_entries():
    older = artifact("a", "ws-a")
    newer = artifact("z", "ws-a")
    historical = artifact("history", "ws-a")
    historical.metadata["history_snapshot"] = True
    selected = published_artifacts_for_workspace([older, newer, historical], workspace_id="ws-a", host_instance_id="host-1")
    assert [a["artifact_id"] for a in selected] == ["z", "a"]


def test_http_workspace_page_artifacts_does_not_switch_active_workspace(tmp_path):
    import pytest
    pytest.importorskip("flask")
    from pah import create_app
    from pah.contracts.artifacts import ArtifactRef
    app = create_app(state_dir=tmp_path / "state")
    app.config.update(TESTING=True)
    with app.test_client() as client:
        client.post("/api/research-workspaces", json={"id": "ws-a", "name": "A", "activate": True})
        client.post("/api/research-workspaces", json={"id": "ws-b", "name": "B"})
        host_id = app.extensions["pah_instance_runtime"].instance_id
        registry = app.extensions["pah_lab_artifacts"]
        registry.register(artifact("matching", "ws-b", host=host_id))
        registry.register(artifact("not-matching", "ws-a", host=host_id))
        response = client.get("/api/research-workspaces/ws-b/published-artifacts")
        assert response.status_code == 200
        data = response.get_json()
        assert data["workspace_id"] == "ws-b"
        assert [a["artifact_id"] for a in data["artifacts"]] == ["matching"]
        assert client.get("/api/workspace").get_json()["workspace_id"] == "ws-a"
        assert client.get("/api/research-workspaces/missing/published-artifacts").status_code == 404
