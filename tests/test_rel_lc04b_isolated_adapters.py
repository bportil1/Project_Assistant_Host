"""Actual isolated interpreter adapter execution with synthetic owner packages."""
import json
import sys
import pytest
from pah import component_environments as ce
from pah import isolated_adapters as ia
from pah.contracts import ModuleContext
from test_rel_lc04b_component_environments import make_venv, site_dir, add_dist

@pytest.fixture
def staged(tmp_path):
    root = tmp_path / 'host'
    root.mkdir()
    python = make_venv(tmp_path / 'app env')
    site = site_dir(python)
    add_dist(python, 'ml-lab', entry_points='[pah.modules]\nml_lab = isolated_fixture:manifest\n[pah.runtimes]\nml_lab = isolated_fixture:Adapter\n')
    add_dist(python, 'pah-shared', '0.4.0')
    code = '''import os, sys
manifest = {"module_id": "ml_lab", "display_name": "Fixture ML", "collections": ["science"], "capabilities": ["analysis"]}
class Adapter:
    module_id = 'ml_lab'
    def status(self, *, context=None):
        assert os.environ['PAH_LOCAL_ONLY'] == '1'
        assert 'PYTHONPATH' not in os.environ
        assert 'PAH_WORKSPACE_ID' not in os.environ
        assert 'PAH_JOB_MONITOR_DIR' not in os.environ
        print('owner logging must not corrupt protocol')
        open('incidental-relative-output', 'w').close()
        return {'module_id': self.module_id, 'available': True, 'launchable': True, 'running': True, 'url': 'http://unrelated.invalid/'}
    def process_launch_spec(self, *, context=None):
        return {'command': [sys.executable, '-m', 'ml_lab.process_ui'], 'env': {'WORKSPACE': context['workspace_id'] or '', 'PROJECT': context['workspace_project_id'] or '', 'SESSION': context['launch_session_id'] or '', 'ROOT': context['project_root']}, 'requested_port': 0, 'ui_path': '/'}
    def launch(self, **kwargs):
        raise AssertionError('must never launch')
'''
    path = site / 'isolated_fixture.py'
    path.write_text(code)
    ce.stage_environment(root, 'ml_lab', python)
    return root, python, path


def test_status_in_other_interpreter_without_host_import(staged, monkeypatch):
    root, python, _ = staged
    monkeypatch.setenv('PYTHONPATH', '/not/a/real/path')
    monkeypatch.setenv('PAH_WORKSPACE_ID', 'old')
    monkeypatch.setenv('PAH_JOB_MONITOR_DIR', '/old/live/monitor')
    result = ia.inspect_adapter(root, 'ml_lab')
    assert result['interpreter'] == str(python)
    assert result['reported_available'] and result['reported_launchable']
    assert not result['live_instance_observed'] and not result['activation_enabled']
    assert 'running' not in result and 'url' not in result
    assert 'isolated_fixture' not in sys.modules
    assert not (root / 'incidental-relative-output').exists()
    assert ce.configuration(root)['activation_enabled'] is False


def test_recipe_preserves_context_and_exact_interpreter(staged, tmp_path):
    root, python, _ = staged
    context = ModuleContext(project_root=tmp_path, module_id='ml_lab', workspace_id='w', workspace_project_id='p', launch_session_id='s')
    spec = ia.prepare_process_spec(root, 'ml_lab', context=context)
    assert spec['command'] == [str(python), '-m', 'ml_lab.process_ui']
    assert spec['env'] == {'WORKSPACE':'w','PROJECT':'p','SESSION':'s','ROOT':str(tmp_path)}
    assert not (root / 'process.log').exists()


@pytest.mark.parametrize('runtime', [{'input_artifacts':{}}, {'artifact_history':[]}])
def test_handoff_context_rejected_before_owner_execution(staged, monkeypatch, runtime):
    root, _, _ = staged
    monkeypatch.setattr(ia, 'inspect_environment', lambda *_: pytest.fail('must reject before interpreter execution'))
    with pytest.raises(ia.IsolatedAdapterError, match='Artifact-bearing'):
        ia.prepare_process_spec(root, 'ml_lab', context=ModuleContext(runtime=runtime))


def test_foreign_context_rejected(staged):
    root, _, _ = staged
    with pytest.raises(ia.IsolatedAdapterError, match='disagree'):
        ia.inspect_adapter(root, 'ml_lab', context=ModuleContext(module_id='pypique'))


@pytest.mark.parametrize('replacement', ['["/usr/bin/python", "-m", "ml_lab.process_ui"]', '[sys.executable, "-c", "print(1)"]'])
def test_recipe_interpreter_or_module_change_rejected(staged, replacement):
    root, _, path = staged
    path.write_text(path.read_text().replace("[sys.executable, '-m', 'ml_lab.process_ui']", replacement))
    with pytest.raises(ia.IsolatedAdapterError, match='audited interpreter'):
        ia.prepare_process_spec(root, 'ml_lab', context=ModuleContext(project_root=root))


def test_reserved_environment_binding_rejected(staged):
    root, _, path = staged
    path.write_text(path.read_text().replace("'WORKSPACE':", "'PAH_WORKSPACE_ID':"))
    with pytest.raises(ia.IsolatedAdapterError, match='reserved'):
        ia.prepare_process_spec(root, 'ml_lab', context=ModuleContext(project_root=root))


def test_owner_identity_mismatch(staged):
    root, _, path = staged
    path.write_text(path.read_text().replace("module_id = 'ml_lab'", "module_id = 'pypique'"))
    with pytest.raises(ia.IsolatedAdapterError, match='ValueError'):
        ia.inspect_adapter(root, 'ml_lab')


def test_owner_failure_not_leaked_or_fallback(staged):
    root, _, path = staged
    path.write_text("raise RuntimeError('PRIVATE DATA')\n")
    with pytest.raises(ia.IsolatedAdapterError, match='RuntimeError') as exc:
        ia.inspect_adapter(root, 'ml_lab')
    assert 'PRIVATE DATA' not in str(exc.value)


def test_unstaged_binding_never_falls_back(tmp_path):
    with pytest.raises(ia.IsolatedAdapterError, match='no staged interpreter'):
        ia.inspect_adapter(tmp_path, 'ml_lab')


def test_incomplete_metadata_never_imports(tmp_path):
    root = tmp_path / 'host'; root.mkdir()
    python = make_venv(tmp_path / 'empty')
    ce.stage_environment(root, 'ml_lab', python)
    with pytest.raises(ia.IsolatedAdapterError, match='metadata is incomplete'):
        ia.inspect_adapter(root, 'ml_lab')


def test_cli_status(staged, capsys):
    root, _, _ = staged
    assert ia.main(['--root', str(root), 'status', 'ml_lab']) == 0
    assert json.loads(capsys.readouterr().out)['reported_available'] is True


def test_manifest_is_observed_not_registered(staged):
    root, _, _ = staged
    result = ia.inspect_manifest(root, 'ml_lab')
    assert result['manifest']['display_name'] == 'Fixture ML'
    assert result['manifest']['capabilities'] == ['analysis']
    assert not result['activation_enabled']


def test_undeclared_manifest_not_loaded(tmp_path):
    with pytest.raises(ia.IsolatedAdapterError, match='No audited pah.modules'):
        ia.inspect_manifest(tmp_path, 'code_analyzer')


def test_factory_normalization(staged):
    root, python, path = staged
    path.write_text(path.read_text() + '\ndef make_adapter(): return Adapter()\n')
    metadata = next(site_dir(python).glob('ml_lab-*.dist-info')) / 'entry_points.txt'
    metadata.write_text(metadata.read_text().replace('isolated_fixture:Adapter', 'isolated_fixture:make_adapter'))
    assert ia.inspect_adapter(root, 'ml_lab')['reported_available']


def test_cli_recipe_does_not_expose_environment_values(staged, capsys):
    root, _, _ = staged
    assert ia.main(['--root', str(root), 'check-recipe', 'ml_lab', '--project-root', str(root)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['recipe_validated'] and not report['launched']
    assert report['environment_keys'] == ['PROJECT', 'ROOT', 'SESSION', 'WORKSPACE']
    assert 'env' not in report


@pytest.mark.parametrize('key,module', sorted(ia._PROCESS_MODULES.items()))
def test_each_audited_primary_owner_recipe(tmp_path, key, module):
    from pah.components import ECOSYSTEM
    component = ECOSYSTEM.component(key)
    root = tmp_path / 'host'; root.mkdir()
    python = make_venv(tmp_path / 'venv')
    # Every declared entry point is present in the isolated fixture. Actual
    # scientific packages are deliberately not installed by this test.
    groups = {}
    for group, name in component.package.entry_points:
        groups.setdefault(group, []).append(f'{name} = fixture_owner:' + ('make_adapter' if group == 'pah.runtimes' else 'manifest'))
    entries = '\n'.join(f'[{g}]\n' + '\n'.join(rows) for g, rows in groups.items())
    add_dist(python, component.package.distribution, entry_points=entries)
    if component.dependencies:
        add_dist(python, 'pah-shared', '0.4.0')
    (site_dir(python) / 'fixture_owner.py').write_text(f'''import sys
manifest = {{'module_id': {key!r}, 'display_name': 'Fixture'}}
class Adapter:
    module_id = {key!r}
    def status(self, *, context=None):
        return {{'module_id': self.module_id, 'available': True, 'launchable': True}}
    def process_launch_spec(self, *, context=None):
        return {{'command': [sys.executable, '-m', {module!r}], 'requested_port': 0, 'ui_path': '/'}}
def make_adapter(): return Adapter()
''')
    ce.stage_environment(root, key, python)
    assert ia.inspect_adapter(root, key)['reported_available']
    assert ia.prepare_process_spec(root, key)['command'] == [str(python), '-m', module]
