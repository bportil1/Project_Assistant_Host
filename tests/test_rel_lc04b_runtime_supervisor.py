"""Real isolated interpreter children; only fixture code grants approval."""
import json
import os
from pathlib import Path
import shutil
import time
import pytest
from pah.component_environments import stage_environment
from pah.contracts import ModuleContext
from pah.instance_runtime import InstanceRuntime
from pah.job_instrumentation import HostWorkflowMonitor
from pah.jobs import JobMonitorAggregator
from pah.runtime import RuntimeRegistry, RuntimeRegistryError
from test_rel_lc04b_component_environments import make_venv, site_dir, add_dist

@pytest.fixture
def staged(tmp_path):
    source = os.environ.get('PAH_SHARED_TELEMETRY_SOURCE')
    if not source:
        pytest.skip('set PAH_SHARED_TELEMETRY_SOURCE to patched PAH_Shared/src/pah_shared')
    root = tmp_path / 'host'; root.mkdir()
    python = make_venv(tmp_path / 'venv')
    site = site_dir(python)
    add_dist(python, 'ml-lab', entry_points='[pah.modules]\nml_lab = fixture:manifest\n[pah.runtimes]\nml_lab = fixture:Adapter\n')
    add_dist(python, 'pah-shared', '0.4.0')
    shutil.copytree(Path(source), site/'pah_shared')
    (site/'fixture.py').write_text('''import sys
manifest = {'module_id':'ml_lab','display_name':'Fixture'}
class Adapter:
    module_id = 'ml_lab'
    def status(self, *, context=None):
        return {'module_id': 'ml_lab', 'available': True, 'launchable': True}
    def process_launch_spec(self, *, context=None):
        return {'command':[sys.executable,'-m','ml_lab.process_ui'], 'env':{'ML_LAB_PROJECT_ROOT':context['project_root']}, 'requested_port':0,'ui_path':'/'}
''')
    (site/'ml_lab').mkdir()
    (site/'ml_lab'/'__init__.py').touch()
    (site/'ml_lab'/'process_ui.py').write_text('''import os, sys, json, time
from pathlib import Path
from pah_shared.job_telemetry.exchange import job_scope, note
with job_scope('ml_lab', os.environ['PAH_WORKSPACE_PROJECT_ID']) as job:
    note('ml_lab', job, os.environ['PAH_LAUNCH_SESSION_ID'])
Path('marker.json').write_text(json.dumps({'python':sys.executable, 'isolated':sys.flags.isolated, 'monitor':os.environ['PAH_JOB_MONITOR_DIR'], 'job':job, 'scope':os.environ['PAH_MODULE_INSTANCE_ID'], 'project':os.environ['ML_LAB_PROJECT_ROOT'], 'pythonpath':os.environ.get('PYTHONPATH'), 'old':os.environ.get('HSQA_DBN_PAH_RUNTIME_JSON')}))
time.sleep(60)
''')
    stage_environment(root,'ml_lab',python)
    return root, python, site

def context(root, project='one', **kwargs):
    return ModuleContext(module_id='ml_lab', project_root=root, workspace_id='workspace', workspace_project_id=project, launch_session_id='session-'+project, **kwargs)

def marker(record):
    path = Path(record['metadata']['runtime_dir'])/'marker.json'
    for _ in range(200):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            time.sleep(.025)
    pytest.fail('Child failed to publish marker: '+Path(record['metadata']['log_file']).read_text())

def test_no_production_verifier_never_spawns(tmp_path):
    runtime = InstanceRuntime(state_dir=tmp_path/'state')
    registry = RuntimeRegistry(instance_runtime=runtime)
    try:
        with pytest.raises(RuntimeRegistryError, match='verifier not configured'):
            registry.launch_staged_instance(tmp_path,'ml_lab', context=context(tmp_path))
        assert not registry.instances()
    finally:
        registry.shutdown_all(); runtime.stop()

def test_verified_fixture_launches_two_children_with_exact_readers(staged, tmp_path, monkeypatch):
    root, python, _ = staged
    monkeypatch.setenv('PYTHONPATH','/host/source')
    monkeypatch.setenv('PAH_JOB_MONITOR_DIR',str(tmp_path/'old'))
    monkeypatch.setenv('HSQA_DBN_PAH_RUNTIME_JSON','stale')
    runtime = InstanceRuntime(state_dir=tmp_path/'state')
    approvals=[]
    def verify(root, key, observation):
        approvals.append(observation['interpreter']); return True
    registry = RuntimeRegistry(instance_runtime=runtime, installation_verifier=verify)
    observer=HostWorkflowMonitor(); monitor=JobMonitorAggregator()
    try:
        one,two=[registry.launch_staged_instance(root,'ml_lab',context=context(root,p)) for p in ('one','two')]
        ids=[r['module_instance_id'] for r in (one,two)]
        marks=[marker(r) for r in (one,two)]
        assert len(set(ids))==2 and approvals==[str(python)]*2
        assert all(m['python']==str(python) and m['isolated']==1 and m['pythonpath'] is None and m['old'] is None for m in marks)
        assert all(m['project']==str(root) for m in marks)
        assert [m['scope'] for m in marks]==ids
        assert marks[0]['monitor']!=marks[1]['monitor']
        assert not (tmp_path/'old').exists()
        for identity,m in zip(ids,marks):
            route=registry.route_instance(identity)
            assert route['runtime_mode']=='isolated' and route['job_monitor_dir']==m['monitor']
        observer.attach_runtime_readers(registry,monitor)
        observer.attach_runtime_readers(registry,monitor)
        assert set(monitor.readers_snapshot())==set(ids)
        for identity,m,p in zip(ids,marks,('one','two')):
            assert monitor.outputs(identity,m['job'])[0]['text']=='session-'+p
        with pytest.raises(KeyError): monitor.outputs(ids[1],marks[0]['job'])
        registry.stop_process(ids[0]); observer.attach_runtime_readers(registry,monitor)
        assert set(monitor.readers_snapshot())=={ids[1]}
        assert Path(marks[0]['monitor']).is_dir()
        assert registry.instance_context(ids[1]).workspace_project_id=='two'
    finally:
        registry.shutdown_all(); runtime.stop()

@pytest.mark.parametrize('mode', ['denied','bad_context','artifact','telemetry','not_launchable','changed_binding','reserved_recipe'])
def test_activation_failures_do_not_spawn(staged,tmp_path,mode,monkeypatch):
    root,python,site=staged
    runtime=InstanceRuntime(state_dir=tmp_path/'state')
    def verify(*args): return mode!='denied'
    registry=RuntimeRegistry(instance_runtime=runtime, installation_verifier=verify)
    ctx=context(root)
    if mode=='bad_context': ctx=ModuleContext(module_id='ml_lab', project_root=root)
    if mode=='artifact': ctx=context(root,runtime={'input_artifacts':{}})
    if mode=='telemetry': shutil.rmtree(site/'pah_shared')
    if mode=='not_launchable':
        path=site/'fixture.py'; path.write_text(path.read_text().replace("'launchable': True", "'launchable': False"))
    if mode=='changed_binding':
        from pah import isolated_runtime as ir
        original=ir.inspect_environment
        count=0
        def inspect(*args):
            nonlocal count
            result=original(*args); count+=1
            if count>1: result['prefix']='/different'
            return result
        monkeypatch.setattr(ir,'inspect_environment',inspect)
    if mode=='reserved_recipe':
        path=site/'fixture.py'; path.write_text(path.read_text().replace("'ML_LAB_PROJECT_ROOT':", "'PATH':"))
    try:
        with pytest.raises(RuntimeRegistryError): registry.launch_staged_instance(root,'ml_lab',context=ctx)
        assert not registry.instances() and not registry.supervised_job_readers()
    finally:
        registry.shutdown_all(); runtime.stop()
