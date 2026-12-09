"""UI-12: public shared assets are served locally, with fail-closed readiness."""
import sys
import types
from pathlib import Path

import pytest

from pah.shared_infrastructure import _unavailable_public_graph_assets

GRAPH = ("interactive_graph_view.mjs", "interactive_graph_view.css")
TABLE = ("table.css", "table_view.mjs", "table_component.mjs", "table_exports.mjs")


@pytest.fixture
def client(tmp_path):
    pytest.importorskip("flask", reason="Flask required for local PAH HTTP acceptance")
    from pah import create_app
    app = create_app(state_dir=tmp_path / "state")
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


def test_public_asset_route_serves_actual_shared_package(client):
    shared = pytest.importorskip("pah_shared")
    for name in (*GRAPH, *TABLE):
        response = client.get(f"/pah-shared/{name}")
        assert response.status_code == 200, name
        assert response.mimetype == ("text/css" if name.endswith(".css") else "text/javascript")
        assert response.data == shared.static_asset(name).read_bytes()
        assert response.data


@pytest.mark.parametrize("name", ["unknown.mjs", "__init__.py", "matrix_editor.mjs", "../__init__.py"])
def test_unapproved_assets_stay_inaccessible(client, name, monkeypatch):
    def unexpected(_):
        pytest.fail("Unapproved path reached package accessor")
    monkeypatch.setitem(sys.modules, "pah_shared", types.SimpleNamespace(static_asset=unexpected))
    assert client.get(f"/pah-shared/{name}").status_code == 404


@pytest.mark.parametrize("mode", ["rejected", "missing", "empty", "no_package"])
def test_approved_asset_unavailable_reports_service_failure(client, monkeypatch, mode):
    def asset(_):
        if mode == "rejected":
            raise ValueError("stale allowlist")
        if mode == "missing":
            raise FileNotFoundError("missing asset")
        return types.SimpleNamespace(read_bytes=lambda: b"")
    monkeypatch.setitem(sys.modules, "pah_shared", None if mode == "no_package" else types.SimpleNamespace(static_asset=asset))
    response = client.get(f"/pah-shared/{GRAPH[0]}")
    assert response.status_code == 503
    assert b"Required PAH_Shared asset unavailable" in response.data


@pytest.mark.parametrize("mode,expected", [("stale", GRAPH), ("ready", ()), ("empty", GRAPH)])
def test_target_interpreter_checks_public_accessor(tmp_path, monkeypatch, mode, expected):
    # Simulate installed packages with actual files, but different public access.
    pkg = tmp_path / "pah_shared"
    pkg.mkdir()
    static = pkg / "static"
    static.mkdir()
    for name in GRAPH:
        (static / name).write_bytes(b"" if mode == "empty" else b"asset")
    source = ("from pathlib import Path\n"
              "def static_asset(name):\n")
    if mode == "stale":
        source += "    raise ValueError('stale public allowlist')\n"
    else:
        source += "    return Path(__file__).parent / 'static' / name\n"
    (pkg / "__init__.py").write_text(source)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    assert _unavailable_public_graph_assets(Path(sys.executable), tmp_path) == expected
