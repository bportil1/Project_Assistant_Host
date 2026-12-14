"""UI-13 residual startup acceptance; no scientific jobs or external services."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'pah/web/templates'


def test_startup_lifecycle_controlled_dom():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js unavailable')
    result = subprocess.run([node, '--test', str(Path(__file__).with_suffix('.cjs'))],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_startup_controls_fail_closed_and_return_path_is_explicit():
    welcome = (TEMPLATES / 'welcome.html').read_text()
    assert 'aria-hidden="true" inert' in welcome
    assert 'aria-describedby="welcomeLead"' in welcome
    assert welcome.count('class="welcome-choice" disabled data-choice=') == 3
    assert 'id="welcomeStartupStatus" role="status"' in welcome
    assert 'id="welcomeCreateStatus" role="status"' in welcome
    for name in ('host_navigation.html', 'index.html'):
        assert 'href="/"' in (TEMPLATES / name).read_text()
        assert 'Welcome / Startup' in (TEMPLATES / name).read_text()
    workspace = (TEMPLATES / 'workspace_overview.html').read_text()
    navigation = (TEMPLATES / 'host_navigation.html').read_text()
    assert '{% include "host_navigation.html" %}' in workspace
    assert 'href="/launcher"' in navigation and 'id="workspaceBackToLauncher"' in navigation
    assert "navigation_surface in ('launcher','setup')" in navigation
    assert 'href="/"' not in workspace  # keep the session-close path intact


def test_direct_routes_and_fresh_launch_contract_remain_distinct():
    app = (ROOT / 'pah/app.py').read_text()
    entry = (ROOT / 'run.py').read_text()
    assert 'landing_path = "/"' in entry
    assert '@app.get("/")\n    def welcome_home()' in app
    assert '@app.get("/host")' in app
    assert '@app.get("/workspaces/<workspace_id>")' in app
    # No new startup cookie/global activation gates for explicit deep links.
    welcome_route = app.split('def welcome_home():', 1)[1].split('@app.get("/host")', 1)[0]
    assert 'render_template("welcome.html")' in welcome_route
    assert 'activate' not in welcome_route
