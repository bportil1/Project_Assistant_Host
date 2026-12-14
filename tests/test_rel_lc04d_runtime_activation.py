"""Real managed wheels, source reports and isolated supervisor acceptance."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import time

import pytest

from pah import offline_provisioning as op, offline_source_builds as builds
from pah import runtime_activation as ra
from pah import shared_bootstrap as sb
from pah.contracts import ModuleContext
from pah.instance_runtime import InstanceRuntime
from pah.runtime import RuntimeRegistry, RuntimeRegistryError


@pytest.fixture(scope='module')
def managed(tmp_path_factory):
    shared = os.environ.get('PAH_SHARED_TELEMETRY_SOURCE')
    if not shared:
        pytest.skip('set PAH_SHARED_TELEMETRY_SOURCE to patched PAH_Shared/src/pah_shared')
    directory = tmp_path_factory.mktemp('managed-activation')
    root = directory/'host'; root.mkdir()
    house = directory/'wheels'; house.mkdir()
    shared_source = directory/'PAH_Shared'; shared_source.mkdir()
    shutil.copytree(shared, shared_source/'src/pah_shared', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    (shared_source/'pyproject.toml').write_text('''[build-system]
requires=["setuptools>=68"]
build-backend="setuptools.build_meta"
[project]
name="pah-shared"
version="0.4.1"
[tool.setuptools.packages.find]
where=["src"]
[tool.setuptools.package-data]
pah_shared=["static/*"]
''')
    owner = directory/'ML_Lab'; package = owner/'src/ml_lab'; package.mkdir(parents=True)
    (owner/'pyproject.toml').write_text('''[build-system]
requires=["setuptools>=68"]
build-backend="setuptools.build_meta"
[project]
name="ml-lab"
version="1.0"
[project.optional-dependencies]
ui=["pah-shared>=0.4,<0.5"]
[project.entry-points."pah.runtimes"]
ml_lab="ml_lab:Adapter"
[project.entry-points."pah.modules"]
ml_lab="ml_lab:manifest"
[tool.setuptools.packages.find]
where=["src"]
''')
    (package/'__init__.py').write_text('''import sys
manifest={'module_id':'ml_lab','display_name':'Fixture'}
class Adapter:
    module_id='ml_lab'
    def status(self, *, context=None):
        return {'module_id':'ml_lab','available':True,'launchable':True}
    def process_launch_spec(self, *, context=None):
        return {'command':[sys.executable,'-m','ml_lab.process_ui'], 'env':{}, 'requested_port':0, 'ui_path':'/'}
''')
    (package/'process_ui.py').write_text('''import time
from pathlib import Path
from pah_shared.job_telemetry.exchange import job_scope, note
with job_scope('ml_lab','activation fixture') as job:
    note('ml_lab',job,'activated')
Path('ready').write_text('yes')
time.sleep(30)
''')
    reports = root/ra.REPORT_DIRECTORY; reports.mkdir(parents=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('PAH_SOURCE_PAH_SHARED',str(shared_source))
        patch.delenv('PAH_SHARED_SOURCE',raising=False)
        patch.setenv('PAH_SOURCE_ML_LAB',str(owner))
        for key in ('pah_shared','ml_lab'):
            report = builds.build_wheel(root,key,house,sys.executable)
            (reports/(key+'.json')).write_text(json.dumps(report))
        app = op.provision(root,'ml_lab',[house],directory/'appenv',stage=True)
        subprocess.run([sys.executable,'-m','venv',str(directory/'hostenv')],check=True)
        host = directory/'hostenv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
        subprocess.run([str(host),'-I','-m','pip','install','--no-index','--no-deps',str(next(house.glob('pah_shared-*.whl')))],env=op._offline_env(),check=True,capture_output=True)
    return SimpleNamespace(root=root, owner=owner, shared=shared_source, reports=reports, host=host, interpreter=app['interpreter'])


@pytest.fixture
def configured(managed,monkeypatch):
    monkeypatch.setenv('PAH_SOURCE_PAH_SHARED',str(managed.shared))
    monkeypatch.delenv('PAH_SHARED_SOURCE',raising=False)
    monkeypatch.setenv('PAH_SOURCE_ML_LAB',str(managed.owner))
    return managed


def test_stage_listing_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(ra.ce,'inspect_environment',lambda *a,**k:pytest.fail('executed interpreter'))
    assert ra.staged_project_modules(tmp_path, {'ml_lab'}) == []


def test_real_managed_gate_and_production_supervisor(configured, tmp_path, monkeypatch):
    m=configured
    report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
    assert report['ready_for_launch_preparation'], report
    assert report['host_shared']['runtime_policy_contract'] == 1
    assert report['application_shared']['runtime_policy_contract'] == 1
    assert report['host_shared']['source_assets_matched']
    assert report['application_shared']['source_assets_matched']
    assert report['application_shared']['assets']['interactive_graph_view.mjs']['sha256']==report['host_shared']['assets']['interactive_graph_view.mjs']['sha256']
    monkeypatch.setattr(ra,'sys',SimpleNamespace(executable=str(m.host)))
    runtime=InstanceRuntime(state_dir=tmp_path/'state')
    registry=RuntimeRegistry(instance_runtime=runtime,installation_verifier=ra.verify_for_launch)
    try:
        context=ModuleContext(module_id='ml_lab',project_root=m.root,workspace_id='workspace',workspace_project_id='project',launch_session_id='session')
        record=registry.launch_staged_instance(m.root,'ml_lab',context=context)
        ready=Path(record['metadata']['runtime_dir'])/'ready'
        for _ in range(200):
            if ready.is_file(): break
            time.sleep(.025)
        assert ready.is_file(), Path(record['metadata']['log_file']).read_text()
        route=registry.route_instance(record['module_instance_id'])
        assert route['runtime_mode']=='isolated'
        assert route['interpreter']==m.interpreter
        assert record['module_instance_id'] in registry.supervised_job_readers()
    finally:
        registry.shutdown_all(); runtime.stop()


def test_missing_report_blocks(configured):
    m=configured; path=m.reports/'ml_lab.json'; data=path.read_bytes(); path.unlink()
    try:
        report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
        assert not report['ready_for_launch_preparation'] and 'reports missing' in report['diagnostics'][0]
    finally: path.write_bytes(data)


def test_owner_source_drift_blocks(configured):
    m=configured; path=m.owner/'src/ml_lab/__init__.py'; data=path.read_bytes(); path.write_bytes(data+b'\n# changed\n')
    try:
        report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
        assert not report['ready_for_launch_preparation'] and 'revision verification failed' in report['diagnostics'][0]
    finally: path.write_bytes(data)


def test_stale_host_asset_and_legacy_graph_check(configured):
    m=configured
    assert sb._installed_missing_graph_assets(m.host,m.root)==()
    path=next(m.host.parent.parent.rglob('pah_shared/static/interactive_graph_view.mjs'))
    data=path.read_bytes(); path.write_bytes(data+b'\n// stale\n')
    try:
        assert sb._installed_missing_graph_assets(m.host,m.root)==('interactive_graph_view.mjs',)
        report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
        assert not report['ready_for_launch_preparation'] and 'differs from current source' in report['diagnostics'][0]
    finally: path.write_bytes(data)


def test_installed_asset_edit_blocks(configured):
    m=configured; path=next(Path(m.interpreter).parent.parent.rglob('pah_shared/static/interactive_graph_view.css'))
    data=path.read_bytes(); path.write_bytes(data+b'\n/* modified */')
    try:
        report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
        assert not report['ready_for_launch_preparation'] and 'RECORD verification failed' in report['diagnostics'][0]
    finally: path.write_bytes(data)


def test_route_keeps_legacy_and_explicit_modes():
    root=Path(__file__).resolve().parents[1]
    source=(root/'pah/app.py').read_text()
    assert 'installation_verifier=verify_for_launch' in source
    assert 'mode = payload.get("runtime_mode", "legacy")' in source
    assert 'runtime_registry.launch_staged_instance(component_versions.root, module_id, context=context)' in source
    assert 'with guard:' in source
    template=(root/'pah/web/templates/workspace_overview.html').read_text()
    assert 'data-runtime-mode="isolated"' in template


def test_public_accessor_rejection_blocks_even_when_files_present(configured):
    m=configured; path=next(m.host.parent.parent.rglob('pah_shared/__init__.py'))
    data=path.read_bytes(); path.write_bytes(data+b'\n\ndef static_asset(name):\n    raise ValueError("stale accessor")\n')
    try:
        assert sb._installed_missing_graph_assets(m.host,m.root)==ra.GRAPH_ASSETS
        report=ra.activation_report(m.root,'ml_lab',host_interpreter=m.host)
        assert not report['ready_for_launch_preparation'] and 'capability unavailable' in report['diagnostics'][0]
    finally: path.write_bytes(data)


def test_denied_production_gate_never_spawns(configured,tmp_path,monkeypatch):
    m=configured; path=m.reports/'pah_shared.json'; data=path.read_bytes(); path.unlink()
    monkeypatch.setattr(ra,'sys',SimpleNamespace(executable=str(m.host)))
    runtime=InstanceRuntime(state_dir=tmp_path/'state')
    registry=RuntimeRegistry(instance_runtime=runtime,installation_verifier=ra.verify_for_launch)
    try:
        context=ModuleContext(module_id='ml_lab',project_root=m.root,workspace_id='workspace',workspace_project_id='project',launch_session_id='session')
        with pytest.raises(RuntimeRegistryError,match='Independent activation blocked'):
            registry.launch_staged_instance(m.root,'ml_lab',context=context)
        assert not registry.instances() and not registry.supervised_job_readers()
    finally:
        path.write_bytes(data); registry.shutdown_all(); runtime.stop()


def test_stale_or_missing_policy_reader_blocks_even_at_correct_version(configured):
    from pah.shared_policy_probe import CAPABILITY
    m = configured
    path = next(m.host.parent.parent.rglob('pah_shared/runtime_policy.py'))
    data = path.read_bytes()
    try:
        path.write_bytes(data + b'\n# stale policy implementation\n')
        assert CAPABILITY in sb._installed_missing_graph_assets(m.host, m.root)
        report = ra.activation_report(m.root, 'ml_lab', host_interpreter=m.host)
        assert not report['ready_for_launch_preparation']
        assert 'runtime policy differs' in report['diagnostics'][0]
        path.unlink()
        # Shared's public __init__ imports the reader, so a missing file may
        # prevent importing the package at all; readiness must still deny.
        with pytest.raises(sb.SharedBootstrapError, match='Cannot inspect PAH_Shared'):
            sb._installed_missing_graph_assets(m.host, m.root)
        report = ra.activation_report(m.root, 'ml_lab', host_interpreter=m.host)
        assert not report['ready_for_launch_preparation']
        assert 'runtime policy capability unavailable' in report['diagnostics'][0]
    finally:
        path.write_bytes(data)
