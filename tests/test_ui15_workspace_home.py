"""Scoped Home inventory and opening contracts (no live child launch)."""
import pytest

from pah.contracts import ModuleManifest
from pah.workspace_home import local_instance_url, scoped_instance, workspace_application_entries, workspace_home_inventory
from pah.workspace_activity import instance_activity_for_workspace


def route(**changes):
    return dict({"workspace_id": "w1", "owner_instance_id": "h1", "module_instance_id": "i1",
                 "module_id": "pypique", "lifecycle": "running", "managed_process": True,
                 "port": 8123, "url": "http://127.0.0.1:8123/ui", "host_project_id": "/legacy/path"}, **changes)


def test_catalog_projection_and_home_scope():
    manifests = {m.module_id: m for m in [ModuleManifest("pypique", "pyPIQUE", capabilities=("quality_modeling",)),
                                         ModuleManifest("ml_lab", "ML Lab"), ModuleManifest("pah_shared", "Shared")]}
    workspace = {"id": "w1", "enabled_modules": ["pypique", "missing", "PAH-Shared", "pypique"],
                 "projects": [{"name": "Unavailable project", "available": False}],
                 "resources": {"data": {"available": False}}}
    entries = workspace_application_entries(workspace, manifests)
    assert [m["module_id"] for m in entries] == ["pypique", "missing"]
    home = workspace_home_inventory(workspace, manifests, [route(), route(workspace_id="w2"), route(owner_instance_id="h2"),
        route(module_instance_id="stopped", lifecycle="stopped"), route(module_instance_id="disabled", module_id="ml_lab")],
        host_id="h1", adapter_ids=())
    assert len(home["applications"]) == 1
    app = home["applications"][0]
    assert app["display_name"] == "pyPIQUE" and not app["adapter_registered"]
    assert [i["id"] for i in app["instances"]] == ["i1", "stopped"]
    assert [i["openable"] for i in app["instances"]] == [True, False]
    assert home["instance_count"] == 3  # disabled registrations remain observable
    assert home["legacy_shared"] and home["missing"][0]["module_id"] == "missing"
    assert home["unavailable_projects"][0]["name"] == "Unavailable project"
    assert home["unavailable_resources"] == ["data"]


@pytest.mark.parametrize("changes", [
    {"url": "https://example.invalid:8123/ui"}, {"url": "//localhost:8123/ui"},
    {"url": "http://localhost:9999/ui"}, {"url": "http://user@localhost:8123/ui"},
    {"url": "http://localhost:8123/\\evil"}, {"url": "javascript:alert(1)"},
    {"url": "http://localhost:bad/ui"}, {"managed_process": False}, {"lifecycle": "stopped"},
])
def test_reject_nonlocal_or_unmanaged_targets(changes):
    assert local_instance_url(route(**changes)) is None


def test_local_url_and_activity_summary():
    record = route(url="http://[::1]:8123/ui")
    assert scoped_instance(record, "w1", "h1")
    assert not scoped_instance(record, "w2", "h1")
    assert not scoped_instance(record, "w1", "h2")
    assert local_instance_url(record) == record["url"]
    result = instance_activity_for_workspace([record, route(workspace_id="w2")], {}, workspace_id="w1", host_instance_id="h1")
    assert len(result["instances"]) == 1 and result["instances"][0]["openable"] is True
    assert "url" not in result["instances"][0]


def test_http_open_exact_instance_without_activation(tmp_path, monkeypatch):
    pytest.importorskip("flask")
    from pah import create_app
    app = create_app(state_dir=tmp_path / "state")
    app.config["TESTING"] = True
    host = app.extensions["pah_instance_runtime"].instance_id
    registry = app.extensions["pah_runtime_registry"]
    records = {"i1": route(owner_instance_id=host), "wrong": route(owner_instance_id=host, workspace_id="w2"),
               "unsafe": route(owner_instance_id=host, url="https://example.invalid:8123/ui")}
    monkeypatch.setattr(registry, "route_instance", lambda identity: records[identity])
    monkeypatch.setattr(registry, "instances", lambda: records)
    with app.test_client() as client:
        client.post("/api/research-workspaces", json={"name": "Other", "id": "w2", "activate": True})
        client.post("/api/research-workspaces", json={"name": "Target", "id": "w1", "activate": False})
        page = client.get("/workspaces/w1")
        assert page.status_code == 200
        response = client.get("/workspaces/w1/instances/i1/open")
        assert response.status_code == 302 and response.headers["Location"] == records["i1"]["url"]
        assert client.get("/workspaces/w1/instances/wrong/open").status_code == 404
        assert client.get("/workspaces/w1/instances/unsafe/open").status_code == 409
        # Home observation and instance opening must not retarget the host.
        active = client.get("/api/research-workspaces").get_json()
        assert active["active_workspace_id"] == "w2"
