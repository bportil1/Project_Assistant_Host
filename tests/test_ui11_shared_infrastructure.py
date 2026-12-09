"""UI-11 integrated acceptance: PAH_Shared is required, non-scientific infrastructure."""
from __future__ import annotations

from pathlib import Path

from pah.shared_infrastructure import shared_infrastructure_snapshot

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / 'pah/web/templates/index.html'
JS = ROOT / 'pah/web/static/pah.js'


def _snapshot(tmp_path, monkeypatch, *, version='0.4.0', constraints=('>=0.4,<0.5',), missing=(), public_missing=()):
    python = tmp_path / 'python'
    python.write_text('', encoding='utf-8')
    monkeypatch.setattr('pah.shared_infrastructure.shared_bootstrap.declared_constraints', lambda root: constraints)
    monkeypatch.setattr('pah.shared_infrastructure.shared_bootstrap._installed_version', lambda py, root: version)
    monkeypatch.setattr('pah.shared_infrastructure.shared_bootstrap._installed_missing_graph_assets', lambda py, root: missing)
    monkeypatch.setattr('pah.shared_infrastructure._unavailable_public_graph_assets', lambda py, root: public_missing)
    return shared_infrastructure_snapshot(tmp_path, python=python)


def test_compatible_installed_wheel_can_be_ready_without_source(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_SHARED_SOURCE', str(tmp_path / 'missing'))
    info = _snapshot(tmp_path, monkeypatch)
    assert info['required'] is True
    assert info['role'] == 'core_infrastructure'
    assert info['ready'] is True and info['status'] == 'ready'
    assert info['source_available'] is False
    assert info['enforced_by_setup'] is True


def test_source_is_not_the_same_as_installed_package(tmp_path, monkeypatch):
    host = tmp_path / 'host'
    host.mkdir()
    source = tmp_path / 'PAH_Shared'
    source.mkdir()
    (source / 'pyproject.toml').write_text('[project]\nname="pah-shared"', encoding='utf-8')
    monkeypatch.setenv('PAH_SHARED_SOURCE', str(source))
    info = _snapshot(host, monkeypatch, version=None)
    assert info['source_available'] is True
    assert info['ready'] is False and info['status'] == 'missing'


def test_incompatible_version_not_marked_ready(tmp_path, monkeypatch):
    info = _snapshot(tmp_path, monkeypatch, version='0.3.0')
    assert info['status'] == 'incompatible' and info['ready'] is False


def test_missing_graph_assets_not_marked_ready(tmp_path, monkeypatch):
    info = _snapshot(tmp_path, monkeypatch, missing=('interactive_graph_view.mjs',))
    assert info['status'] == 'missing_assets' and not info['ready']
    assert info['missing_assets'] == ['interactive_graph_view.mjs']


def test_missing_interpreter_and_bad_source_config_do_not_claim_ready(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_SHARED_SOURCE', 'relative-invalid')
    info = shared_infrastructure_snapshot(tmp_path)
    assert info['status'] == 'interpreter_unavailable' and not info['ready']
    assert 'absolute path' in info['source_error']


def test_probe_error_stays_error(tmp_path, monkeypatch):
    from pah.shared_bootstrap import SharedBootstrapError
    def broken(py, root):
        raise SharedBootstrapError('import check failed')
    python = tmp_path / 'python'
    python.write_text('')
    monkeypatch.setattr('pah.shared_infrastructure.shared_bootstrap.declared_constraints', lambda root: ('>=0.4',))
    monkeypatch.setattr('pah.shared_infrastructure.shared_bootstrap._installed_version', broken)
    info = shared_infrastructure_snapshot(tmp_path, python=python)
    assert info['status'] == 'check_failed' and not info['ready']


def test_environment_has_dedicated_required_infrastructure_not_module_count():
    html = HTML.read_text(encoding='utf-8')
    js = JS.read_text(encoding='utf-8')
    assert html.count('id="pahEnvironmentSharedStatus"') == 1
    assert html.count('id="pahEnvironmentSharedSource"') == 1
    assert 'Required Infrastructure' in html
    assert "api('/api/infrastructure/shared')" in js
    assert "configureComponentSource('pah_shared')" in js
    assert "['pah_shared', 'pah-shared', 'pahshared']" in js
    assert 'enforced_by_setup' in (ROOT / 'pah/shared_infrastructure.py').read_text(encoding='utf-8')


def test_read_only_endpoint_declared_without_workspace_mutation():
    app = (ROOT / 'pah/app.py').read_text(encoding='utf-8')
    assert '@app.get("/api/infrastructure/shared")' in app
    assert '"shared": shared_infrastructure_snapshot(' in app
    assert '@app.post("/api/infrastructure/shared")' not in app


def test_discovered_shared_aliases_do_not_become_scientific_modules(monkeypatch):
    from pah.contracts import ModuleManifest
    from pah.labs import registry as registry_module
    from pah.module_catalog import default_module_registry

    class EntryPoint:
        def __init__(self, name, manifest):
            self.name, self.manifest = name, manifest
        def load(self):
            return self.manifest

    class EntryPoints:
        def select(self, *, group):
            assert group == 'pah.modules'
            return [
                EntryPoint('shared', ModuleManifest('pah-shared', 'PAH_Shared')),
                EntryPoint('science', ModuleManifest('scientific_demo', 'Science Demo')),
            ]

    monkeypatch.setattr(registry_module.metadata, 'entry_points', lambda: EntryPoints())
    registry = default_module_registry(discover=True)
    assert registry.get('pah-shared') is None
    assert registry.get('scientific_demo') is not None
    assert 'pah-shared' not in [module.module_id for module in registry.all()]


def test_launcher_ignores_old_shared_module_association_without_erasing_history(tmp_path):
    from pah.core.workspace import WorkspaceManager
    from pah.launcher import LauncherManager
    from pah.module_catalog import default_module_registry

    manager = WorkspaceManager(tmp_path)
    manager.configure_available_modules(['code_analyzer'])
    manager.create_workspace('Legacy', workspace_id='legacy', enabled_modules=['pah_shared', 'code_analyzer'])
    launcher = LauncherManager(state_dir=tmp_path, module_registry=default_module_registry(discover=False))
    card = launcher.snapshot()['workspaces'][0]
    assert card['id'] == 'legacy'
    assert 'pah_shared' not in [module['module_id'] for module in card['modules']]
    assert 'pah_shared' not in card['missing_modules']
    assert any('Legacy PAH_Shared' in text for text in card['warnings'])
    # Reading the launcher must never mutate a saved workspace's enabled-module record.
    persisted = WorkspaceManager(tmp_path).workspace_snapshot('legacy')
    assert 'pah_shared' in persisted['enabled_modules']


def test_workspace_page_excludes_legacy_shared_entry_from_application_loop():
    template = (ROOT / 'pah/web/templates/workspace_overview.html').read_text(encoding='utf-8')
    app = (ROOT / 'pah/app.py').read_text(encoding='utf-8')
    assert '{% for module in home.applications %}' in template
    assert 'workspace_home_inventory(' in app
    assert 'if is_shared_infrastructure_module(module_id)' in (ROOT / 'pah/workspace_home.py').read_text()


def test_present_graph_files_rejected_by_public_accessor_are_not_ready(tmp_path, monkeypatch):
    info = _snapshot(tmp_path, monkeypatch, public_missing=('interactive_graph_view.mjs', 'interactive_graph_view.css'))
    assert info['status'] == 'missing_assets' and not info['ready']
    assert info['missing_assets'] == ['interactive_graph_view.mjs', 'interactive_graph_view.css']
