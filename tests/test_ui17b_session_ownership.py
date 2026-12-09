"""Launch provenance, archive scope, and identity-only handoff checks."""
import json
import sys
import time
from threading import Event, Thread
from pathlib import Path
from dataclasses import replace

import pytest

from pah.contracts import ArtifactRef, ModuleContext
from pah.instance_runtime import InstanceRuntime
from pah.runtime import RuntimeRegistry, ModuleInstanceConflict
from pah.workspace_sessions import WorkspaceSessionLedger, SessionLedgerError
from pah.workspace_activity import instance_activity_for_workspace, session_activity_from_observation
from pah.workspace_artifacts import inspect_project_handoff_scope


def route(identity, session=None, **changes):
    return dict({'workspace_id':'w', 'owner_instance_id':'h', 'module_instance_id':identity,
                 'module_id':'ml_lab', 'workspace_project_id':'p', 'host_project_id':'/project',
                 'managed_process':True,'lifecycle':'running','launch_session_id':session}, **changes)


class Reader:
    module_id = 'ml_lab'
    def __init__(self, identity):
        self.module_instance_id = identity
        self.calls = 0
    def snapshot(self):
        self.calls += 1
        return {'owner':self.module_instance_id,'module_id':self.module_id,
                'module_instance_id':self.module_instance_id,'jobs':[
                    {'job_id':'job','owner':self.module_instance_id,'state':'running'},
                    {'job_id':'uncertain','owner':self.module_instance_id,'state':'unknown'},
                    {'job_id':'foreign','owner':'elsewhere','state':'running'}]}


def test_current_session_excludes_previous_unassigned_and_foreign_readers(tmp_path):
    ledger = WorkspaceSessionLedger(tmp_path, host_instance_id='h')
    a, b = [ledger.open('w')['session_id'] for _ in range(2)]
    routes = [route('a', a), route('b', b), route('legacy'), route('foreign', a, owner_instance_id='other'),
              route('wrong-workspace', a, workspace_id='different')]
    readers = {r['module_instance_id']:Reader(r['module_instance_id']) for r in routes}
    scoped = instance_activity_for_workspace(routes, readers, workspace_id='w', host_instance_id='h', launch_session_id=a)
    assert [e['module_instance_id'] for e in scoped['instances']] == ['a']
    assert scoped['job_count'] == 2 and scoped['reported_active_count'] == 1
    assert scoped['recorded_other_count'] == 1
    assert sum(r.calls for r in readers.values()) == 1
    broad = instance_activity_for_workspace(routes, readers, workspace_id='w', host_instance_id='h')
    subset = session_activity_from_observation(broad, a)
    assert subset == scoped
    record = ledger.close('w', a, observed_activity=broad, session_activity=subset)
    assert record['launch_session_activity_observed_at_close'] == scoped
    assert record['workspace_activity_observed_at_close']['instance_count'] == 3
    saved = {e['session_id']:e for e in ledger.history('w')['sessions']}
    assert saved[a]['session_instance_count'] == 1 and saved[a]['session_job_count'] == 2
    assert saved[b]['state'] == 'open' and saved[b]['session_job_count'] is None
    with pytest.raises(SessionLedgerError, match='not open'):
        with ledger.locked_session('w', a): pass
    assert ledger.close('w', a, observed_activity={}) == record


def test_launch_and_close_are_serialized(tmp_path):
    ledger = WorkspaceSessionLedger(tmp_path, host_instance_id='h')
    sid = ledger.open('w')['session_id']
    entering, closed = Event(), Event()
    def close():
        entering.set()
        ledger.close('w', sid, observed_activity={})
        closed.set()
    with ledger.locked_session('w', sid):
        thread = Thread(target=close); thread.start()
        assert entering.wait(2)
        assert not closed.wait(.05)
    thread.join(3)
    assert closed.is_set()
    with pytest.raises(SessionLedgerError):
        with ledger.locked_session('w', sid): pass
    other = WorkspaceSessionLedger(tmp_path, host_instance_id='other')
    with pytest.raises(SessionLedgerError, match='another PAH host'):
        with other.locked_session('w', sid, require_open=False): pass
    with pytest.raises(SessionLedgerError):
        with ledger.locked_session('other', sid): pass


def test_launch_provenance_in_actual_local_child_and_no_inherited_binding(tmp_path, monkeypatch):
    ledger = WorkspaceSessionLedger(tmp_path, host_instance_id='h')
    sid = ledger.open('w')['session_id']
    monkeypatch.setenv('PAH_LAUNCH_SESSION_ID','stale-parent')
    runtime = InstanceRuntime(state_dir=tmp_path/'runtime', instance_id='h')
    registry = RuntimeRegistry([], instance_runtime=runtime)
    context = ModuleContext(project_root=tmp_path, workspace_id='w', workspace_project_id='p',
                            launch_session_id=sid, runtime={'instance_id':'h'}).for_module('ml_lab')
    argv = [sys.executable,'-c',"import os,json,pathlib,time; pathlib.Path('session.json').write_text(json.dumps(os.environ.get('PAH_LAUNCH_SESSION_ID'))); time.sleep(20)"]
    try:
        with ledger.locked_session('w',sid):
            first = registry.launch_process('ml_lab',argv,context=context,requested_port=None,env={'PAH_LAUNCH_SESSION_ID':'forged'})
        second = registry.launch_process('ml_lab',argv,context=replace(context,launch_session_id=None),requested_port=None)
        for record, expected in [(first,sid),(second,None)]:
            identity=record['module_instance_id']
            assert registry.route_instance(identity)['launch_session_id'] == expected
            assert registry.instance_context(identity).launch_session_id == expected
            marker = Path(record['metadata']['runtime_dir'])/'session.json'
            for _ in range(150):
                if marker.exists() and marker.stat().st_size: break
                time.sleep(.02)
            assert json.loads(marker.read_text()) == expected
        with pytest.raises(ModuleInstanceConflict):
            registry.launch_process('ml_lab',argv,context=context,launch_session_id='wrong',requested_port=None)
    finally:
        registry.shutdown_all(); runtime.stop()


def handoff_inputs():
    workspace={'id':'w','enabled_modules':['ml_lab','pypique'],'projects':[{'id':'p','available':True,'path':'/project'}]}
    artifact=ArtifactRef('artifact','model','ml_lab',project_id='/project',validation_state='valid',metadata={
        'pah_publication':{'workspace_id':'w','instance_id':'h','host_project_id':'/project','module_id':'ml_lab','module_instance_id':'producer'},
        'pah_reference_status':{'state':'active'}})
    producer=route('producer','old')
    receiver=route('receiver','new',module_id='pypique')
    return artifact, workspace, producer, receiver


def test_handoff_checks_recorded_identity_only():
    artifact, workspace, producer, receiver = handoff_inputs()
    result=inspect_project_handoff_scope(artifact, workspace,'p',host_instance_id='h',producer_route=producer,receiver_route=receiver)
    assert result['scope_check']=='matching_recorded_identity'
    assert result['scientific_compatibility']=='not_verified'
    assert not result['transfer_performed'] and not result['artifact_bytes_verified']


@pytest.mark.parametrize('changes',[{'workspace_id':'other'},{'owner_instance_id':'other'},{'workspace_project_id':None},
    {'workspace_project_id':'other'},{'host_project_id':'/other'},{'managed_process':False},
    {'lifecycle':'stopped'},{'module_instance_id':'producer'},{'module_id':'disabled'}])
def test_handoff_rejects_unproved_receiver(changes):
    artifact, workspace, producer, receiver = handoff_inputs()
    with pytest.raises(ValueError):
        inspect_project_handoff_scope(artifact,workspace,'p',host_instance_id='h',producer_route=producer,receiver_route={**receiver,**changes})


def test_handoff_rejects_unproved_producer_or_inactive_publication():
    artifact, workspace, producer, receiver = handoff_inputs()
    for bad in [replace(artifact,validation_state='unknown'),replace(artifact,metadata={}),
                replace(artifact,metadata={**artifact.metadata,'pah_reference_status':{'state':'stale'}})]:
        with pytest.raises(ValueError):
            inspect_project_handoff_scope(bad,workspace,'p',host_instance_id='h',producer_route=producer,receiver_route=receiver)
    with pytest.raises(ValueError):
        inspect_project_handoff_scope(artifact,workspace,'p',host_instance_id='h',producer_route={**producer,'module_instance_id':'wrong'},receiver_route=receiver)


def test_http_session_launch_and_closed_rejection(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    from pah import create_app
    from pah.contracts import ModuleManifest
    app = create_app(state_dir=tmp_path/'state')
    app.config['TESTING'] = True
    registry = app.extensions['pah_runtime_registry']
    app.extensions['pah_module_registry'].register(ModuleManifest('ml_lab','ML Lab'), replace=True)
    host = app.extensions['pah_instance_runtime'].instance_id
    calls=[]
    monkeypatch.setattr(registry,'can_launch_instance',lambda module: module=='ml_lab')
    def launch(module, *, context):
        calls.append(context)
        return {'module_instance_id':'test-child'}
    monkeypatch.setattr(registry,'launch_instance',launch)
    monkeypatch.setattr(registry,'route_instance',lambda identity: route(identity,calls[-1].launch_session_id,workspace_id='target',owner_instance_id=host,workspace_project_id='one'))
    monkeypatch.setattr(registry,'instances',lambda *a,**kw: {'test-child':{}} if calls else {})
    root=tmp_path/'project';root.mkdir()
    try:
        with app.test_client() as client:
            assert client.put('/api/shared-roots/local',json={'path':str(root)}).status_code==200
            assert client.post('/api/research-workspaces',json={'name':'Active','activate':True}).status_code==200
            assert client.post('/api/research-workspaces/initialize',json={'name':'Target','activate':False,'enabled_modules':['ml_lab'],'projects':[{'name':'One','root_id':'local'}]}).status_code==200
            base='/api/research-workspaces/target'
            session=client.post(base+'/sessions',json={}).get_json()['session']['session_id']
            other=client.post('/api/research-workspaces/active/sessions',json={}).get_json()['session']['session_id']
            url=base+'/projects/one/modules/ml_lab/instances'
            assert client.post(url,json={'session_id':other}).status_code==409
            assert client.post(url,json={'session_id':session},headers={'Origin':'https://example.invalid'}).status_code==403
            assert not calls
            assert client.post(url,json={'session_id':session}).status_code==201
            assert calls[0].launch_session_id==session
            assert client.get(base+'/instance-activity?launch_session_id='+session).get_json()['instance_count']==1
            closed=client.post(base+'/sessions/'+session+'/close',json={'policy':'keep_background'})
            assert closed.status_code==200
            assert closed.get_json()['session']['launch_session_activity_observed_at_close']['instance_count']==1
            assert client.post(url,json={'session_id':session}).status_code==409
            assert client.get(base+'/instance-activity?launch_session_id='+session).status_code==409
            assert client.get('/api/research-workspaces').get_json()['active_workspace_id']=='active'
    finally:
        app.extensions['pah_shutdown']()
