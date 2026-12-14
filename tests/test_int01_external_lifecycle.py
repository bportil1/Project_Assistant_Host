"""Central policy integration: local fixtures, no external network access."""
import subprocess
import pytest
from pah import external_policy as policy, lifecycle, source_clone, acquisition_actions, installation_actions, repository_updates
from test_rel_lc05b_repository_updates import repositories, git
from test_rel_lc05d_installation_actions import host as install_host, request as install_request, submit, terminal
from test_rel_lc02c_git_acquisition import host as clone_host


def enable(root, monkeypatch):
    for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX', 'GIT_ALLOW_PROTOCOL'):
        monkeypatch.delenv(key, raising=False)
    return policy.configure_policy(root, allow_external=True, expected_revision=policy.policy_snapshot(root)['revision'], acknowledge_risk=True)


def test_clone_flag_cannot_grant_but_saved_policy_can(clone_host, monkeypatch):
    root=clone_host
    for key in ('PAH_LOCAL_ONLY','PIP_NO_INDEX','GIT_ALLOW_PROTOCOL'):
        monkeypatch.delenv(key, raising=False)
    original=subprocess.run
    calls=[]
    def fake(command, *args, **kwargs):
        if 'clone' in command:
            calls.append(command)
            return subprocess.CompletedProcess(command, 128, '', 'authentication failed')
        return original(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',fake)
    remote='https://example.invalid/private'
    with pytest.raises(source_clone.CloneError,match='disabled'):
        source_clone.acquire_git(root,'pah_shared',remote=remote,allow_network=True)
    assert not calls
    enable(root,monkeypatch)
    with pytest.raises(source_clone.CloneError,match='authentication'):
        source_clone.acquire_git(root,'pah_shared',remote=remote,allow_network=False)
    assert len(calls)==1
    monkeypatch.setenv('PAH_LOCAL_ONLY','1')
    with pytest.raises(source_clone.CloneError,match='local-only'):
        source_clone.acquire_git(root,'pah_shared',remote=remote,allow_network=True)
    assert len(calls)==1


def test_refresh_policy_local_fetch_substitute(repositories, monkeypatch):
    root,repo,seed,_,new=repositories
    git(repo,'remote','set-url','lab/team','https://example.invalid/private.git')
    original=repository_updates._execute_git
    calls=[]
    def substitute(path,*args,**kwargs):
        if kwargs.get('transport')=='https':
            calls.append(args)
            args=tuple(str(seed) if x=='https://example.invalid/private.git' else x for x in args)
            kwargs['transport']='file'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(repository_updates,'_execute_git',substitute)
    with pytest.raises(repository_updates.RepositoryUpdateError,match='disabled'):
        repository_updates.refresh_upstream(root,'pypique',allow_network=True)
    assert not calls
    enable(root,monkeypatch)
    report=repository_updates.refresh_upstream(root,'pypique',allow_network=False)
    assert report['network_contacted'] and len(calls)==1 and not report['branch_changed'] and report['new']==new


def test_review_invalidated_by_policy_change(clone_host, monkeypatch):
    root=clone_host; enabled=enable(root,monkeypatch)
    req=dict(key='pah_shared',method='git',remote='https://example.invalid/repo',branch=None,path=None,destination=None)
    reviewed=acquisition_actions.review_acquisition(root,req)
    assert not reviewed['network_blocked']
    policy.configure_policy(root,allow_external=False,expected_revision=enabled['revision'])
    monkeypatch.setattr(acquisition_actions,'acquire_git',lambda *a,**k:pytest.fail('execution'))
    with pytest.raises(ValueError,match='stale'):
        acquisition_actions.execute_acquisition(root,{'request':req,'plan_token':reviewed['plan_token'],'allow_network':True})


def test_online_install_policy_and_revoke(install_host,monkeypatch):
    root=install_host; enabled=enable(root,monkeypatch)
    req=install_request(mode='online'); payload=submit(root,req)|{'allow_network':False}
    policy.configure_policy(root,allow_external=False,expected_revision=enabled['revision'])
    jobs=installation_actions.InstallationJobs()
    with pytest.raises(installation_actions.InstallationActionError,match='stale'):
        jobs.start(root,payload)
    enable(root,monkeypatch)
    monkeypatch.setattr(installation_actions,'_install',lambda *a:0)
    jobs.start(root,submit(root,req)|{'allow_network':False})
    assert terminal(jobs)['state']=='completed'


def test_setup_pip_and_system_denial(tmp_path,monkeypatch):
    root=tmp_path; calls=[]
    def fake(cmd,**kwargs):
        calls.append(cmd); return subprocess.CompletedProcess(cmd,0,'','')
    monkeypatch.setattr(subprocess,'run',fake)
    with pytest.raises(lifecycle.LifecycleError,match='Offline'):
        lifecycle._run(['python','-m','pip','install','--upgrade','wheel'],cwd=root)
    with pytest.raises(lifecycle.LifecycleError,match='policy'):
        lifecycle.provision_system_tools(root)
    assert not calls
    enable(root,monkeypatch)
    lifecycle._run(['python','-m','pip','install','--upgrade','wheel'],cwd=root)
    assert len(calls)==1
    monkeypatch.setenv('PIP_NO_INDEX','1')
    with pytest.raises(lifecycle.LifecycleError,match='Offline'):
        lifecycle._run(['python','-m','pip','install','--upgrade','wheel'],cwd=root)
    assert len(calls)==1


def test_asset_provisioning_policy(tmp_path, monkeypatch):
    asset = next(a for a in lifecycle.BROWSER_ASSETS if a.key == 'pah_ace')
    script = tmp_path / asset.script
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(lifecycle,'BROWSER_ASSETS',(asset,))
    calls=[]
    def fake(*args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, '', '')
    monkeypatch.setattr(lifecycle,'_run',fake)
    assert 'disabled' in lifecycle.provision_assets(tmp_path,script,force=True)[0]
    assert not calls
    enable(tmp_path,monkeypatch)
    lifecycle.provision_assets(tmp_path,script,force=True)
    assert len(calls)==1
