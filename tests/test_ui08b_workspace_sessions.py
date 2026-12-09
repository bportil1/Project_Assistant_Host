"""UI-08B interactive session receipts; independent of Flask and modules."""
from __future__ import annotations

import json
from pathlib import Path
import pytest

from pah.workspace_sessions import WorkspaceSessionLedger, SessionLedgerError


def observed(workspace="w-1"):
    return {
        "instances": [{"module_id": "pypique", "module_instance_id": "host-a:pypique:1",
                       "jobs": [{"job_id": "old", "state": "unknown", "activity_group": "recorded_other"}]}],
        "instance_count": 1, "job_count": 1, "reported_active_count": 0,
        "scope": f"registered to {workspace}; NOT session owned",
    }


def test_session_isolation_closure_and_durable_history(tmp_path: Path):
    ledger = WorkspaceSessionLedger(tmp_path, host_instance_id="host-a")
    first = ledger.open("w-1")
    second = ledger.open("w-1")
    other_workspace = ledger.open("w-2")
    assert first["session_id"] != second["session_id"]
    assert first["state"] == "open"
    assert ledger.history("w-1")["count"] == 2
    assert ledger.history("w-2")["count"] == 1
    closed = ledger.close("w-1", first["session_id"], observed_activity=observed())
    assert closed["state"] == "closed"
    assert closed["closure_policy"] == "keep_background"
    assert closed["workspace_activity_observed_at_close"]["instances"][0]["jobs"][0]["state"] == "unknown"
    assert "NOT proven session-owned" in closed["workspace_activity_scope"]
    assert "not_available_without_explicit_session_binding" == closed["job_attribution"]
    assert ledger.close("w-1", first["session_id"], observed_activity={"modified": True}) == closed
    records = ledger.history("w-1")["sessions"]
    assert records[0]["state"] == "open" and records[0]["unconfirmed_open"]
    assert records[1]["observed_job_count"] == 1
    again = WorkspaceSessionLedger(tmp_path, host_instance_id="host-a")
    assert again.history("w-1")["count"] == 2
    assert other_workspace["session_id"] not in [r["session_id"] for r in records]


def test_no_cross_workspace_cross_host_or_guesswork(tmp_path: Path):
    a = WorkspaceSessionLedger(tmp_path, host_instance_id="host-a")
    b = WorkspaceSessionLedger(tmp_path, host_instance_id="host-b")
    session = a.open("w-1")
    with pytest.raises(SessionLedgerError, match="Unknown workspace session"):
        a.close("w-2", session["session_id"], observed_activity={})
    with pytest.raises(SessionLedgerError, match="another PAH host"):
        b.close("w-1", session["session_id"], observed_activity={})
    with pytest.raises(SessionLedgerError, match="Only keep_background"):
        a.close("w-1", session["session_id"], observed_activity={}, policy="cancel")
    with pytest.raises(SessionLedgerError, match="Invalid session identity"):
        a.close("w-1", "../../escape", observed_activity={})
    assert a.history("w-1")["sessions"][0]["state"] == "open"


def test_unconfirmed_sessions_and_unreadable_record_diagnostics(tmp_path: Path):
    ledger = WorkspaceSessionLedger(tmp_path, host_instance_id="host-a")
    session = ledger.open("w-1")
    path = ledger._path("w-1", session["session_id"])
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text())["closed_at"] is None
    assert ledger.history("w-1")["sessions"][0]["unconfirmed_open"] is True
    (path.parent / ("0" * 32 + ".json")).write_text("not-json")
    assert ledger.history("w-1")["unreadable_records"] == 1
    assert ledger.history("w-1")["count"] == 1


def test_ui_has_explicit_close_and_history_without_unload_side_effects():
    source = Path(__file__).resolve().parents[1]
    html = (source / "pah/web/templates/workspace_overview.html").read_text()
    js = (source / "pah/web/static/pah-workspace-overview.js").read_text()
    app = (source / "pah/app.py").read_text()
    assert 'id="workspaceCloseDialog"' in html
    assert 'id="workspaceSessionHistoryPanel"' in html
    assert 'Registered instance activity' in html and 'workspaceActivityScope' in html
    assert "createInteractiveSession();" in js
    assert "window.location.assign('/launcher')" in js
    assert "pagehide" not in js and "beforeunload" not in js
    assert "Only keep_background is supported" in app
    assert 'workspace_sessions.close(' in app
    assert 'runtime_registry.stop_process(' not in app[app.index('@app.post("/api/research-workspaces/<workspace_id>/sessions/<session_id>/close")'): app.index('@app.get("/api/research-workspaces/<workspace_id>/published-artifacts")')]


def test_flask_api_creates_closes_and_keeps_workspace_unretargeted(tmp_path: Path):
    pytest.importorskip("flask")
    from pah import create_app
    app = create_app(state_dir=tmp_path / "state")
    app.config.update(TESTING=True)
    with app.test_client() as client:
        assert client.post('/api/research-workspaces/missing/sessions', json={}).status_code == 404
        client.post('/api/research-workspaces', json={'id': 'a', 'name': 'A', 'activate': True})
        client.post('/api/research-workspaces', json={'id': 'b', 'name': 'B'})
        r = client.post('/api/research-workspaces/b/sessions', json={})
        assert r.status_code == 201
        session_id = r.get_json()['session']['session_id']
        assert client.get('/api/workspace').get_json()['workspace_id'] == 'a'
        r = client.post(f'/api/research-workspaces/b/sessions/{session_id}/close', json={'policy': 'keep_background'})
        assert r.status_code == 200
        assert r.get_json()['session']['state'] == 'closed'
        assert client.get('/api/workspace').get_json()['workspace_id'] == 'a'
        history = client.get('/api/research-workspaces/b/sessions').get_json()
        assert history['sessions'][0]['session_id'] == session_id
        assert client.post('/api/research-workspaces/b/sessions', json={}, headers={'Origin':'https://different.invalid'}).status_code == 403
