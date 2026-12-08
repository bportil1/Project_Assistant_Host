"""UI-05 first-class projects, explicit workspace identity, and non-retargeting."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pah.core.workspace import WorkspaceError, WorkspaceManager


def test_projects_are_first_class_without_primary_and_persist(tmp_path: Path):
    src = tmp_path / "src"
    (src / "alpha").mkdir(parents=True)
    (src / "beta").mkdir()
    manager = WorkspaceManager(tmp_path / "state", persist_active_workspace=False)
    manager.register_root("source", path=src)
    manager.create_workspace("One", workspace_id="one", activate=True)
    manager.create_workspace("Two", workspace_id="two")
    a = manager.add_project("one", "A", root_id="source", relative_path="alpha")
    b = manager.add_project("one", "B", root_id="source", relative_path="beta")
    manager.add_project("two", "A again", root_id="source", relative_path="alpha")
    assert {p["id"] for p in manager.projects("one")} == {"a", "b"}
    assert a["path"] == str((src / "alpha").resolve())
    assert b["available"] is True
    assert manager.active_workspace_id == "one"
    assert manager.workspace_snapshot("one")["resources"] == {}
    assert manager.workspace_snapshot("one")["projects"] == manager.projects("one")
    assert {p["id"] for p in WorkspaceManager(tmp_path / "state").projects("one")} == {"a", "b"}
    assert all("primary" not in p for p in manager.projects("one"))
    assert manager.workspace_snapshot("two")["active"] is False


def test_invalid_project_binding_never_mutates_catalog(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    manager = WorkspaceManager(tmp_path / "state")
    manager.register_root("root", path=root)
    manager.create_workspace("Work", workspace_id="work")
    with pytest.raises(WorkspaceError, match="Unknown registered root"):
        manager.add_project("work", "Bad", root_id="absent")
    with pytest.raises(WorkspaceError, match="relative"):
        manager.add_project("work", "Bad", root_id="root", relative_path="../outside")
    manager.add_project("work", "One", root_id="root", project_id="one")
    with pytest.raises(WorkspaceError, match="already exists"):
        manager.add_project("work", "Again", root_id="root", project_id="one")
    with pytest.raises(WorkspaceError, match="source path"):
        manager.add_project("work", "Again", root_id="root", project_id="other")
    assert [item["id"] for item in manager.projects("work")] == ["one"]


def test_project_symlink_cannot_escape_registered_root(tmp_path: Path):
    root = tmp_path / "root"
    elsewhere = tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    (root / "outside").symlink_to(elsewhere, target_is_directory=True)
    manager = WorkspaceManager(tmp_path / "state")
    manager.register_root("root", path=root)
    manager.create_workspace("Work", workspace_id="work")
    with pytest.raises(WorkspaceError, match="escapes"):
        manager.add_project("work", "No", root_id="root", relative_path="outside")


def test_existing_workspace_catalog_preserves_legacy_repository_and_project_absence(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    manager = WorkspaceManager(tmp_path / "state")
    manager.register_root("repo", path=root, role="repository")
    manager.create_workspace("Legacy", workspace_id="legacy", resources={"repository": {"root_id": "repo"}})
    state_file = tmp_path / "state" / "state.json"
    raw = json.loads(state_file.read_text())
    del raw["research_workspaces"]["legacy"]["projects"]
    raw["schema_version"] = 3
    state_file.write_text(json.dumps(raw))
    newer = WorkspaceManager(tmp_path / "state")
    ws = newer.workspace_snapshot("legacy")
    assert ws["projects"] == []
    assert ws["resources"]["repository"]["path"] == str(root.resolve())
    assert newer.resolve_resource("repository", workspace_id="legacy") == root.resolve()


def test_http_workspace_overview_and_project_update_do_not_activate_another_workspace(tmp_path: Path):
    pytest.importorskip("flask")
    from pah import create_app

    app = create_app(state_dir=tmp_path / "state")
    app.config.update(TESTING=True)
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    with app.test_client() as client:
        client.put("/api/shared-roots/a", json={"path": str(a)})
        client.put("/api/shared-roots/b", json={"path": str(b)})
        client.post("/api/research-workspaces", json={"name": "Workspace A", "id": "ws-a", "activate": True})
        client.post("/api/research-workspaces", json={"name": "Workspace B", "id": "ws-b"})
        response = client.post("/api/research-workspaces/ws-b/projects", json={"name": "Project B", "root_id": "b"})
        assert response.status_code == 201
        response = client.get("/workspaces/ws-b")
        assert response.status_code == 200
        assert b"Workspace B" in response.data
        assert b"Project B" in response.data
        detail = client.get("/api/research-workspaces/ws-b").get_json()
        assert detail["workspace"]["id"] == "ws-b"
        assert detail["workspace"]["projects"][0]["name"] == "Project B"
        assert detail["instances"] == []
        state = client.get("/api/workspace").get_json()
        assert state["workspace_id"] == "ws-a"
        assert client.get("/workspaces/nonexistent").status_code == 404
        assert client.post("/api/research-workspaces/ws-b/projects", json={"name": "No", "root_id": "missing"}).status_code != 201
