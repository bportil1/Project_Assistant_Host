"""Explicit legacy directory association; no implicit artifact migration."""
import shutil
from pathlib import Path
import pytest
from pah.core.workspace import WorkspaceManager, WorkspaceError
from pah.workspace_launch import project_launch_context

ROOT = Path(__file__).resolve().parents[1]


def legacy_workspace(tmp_path):
    manager = WorkspaceManager(tmp_path / 'state')
    source = tmp_path / 'old-research'; source.mkdir()
    (source / 'analysis').mkdir()
    (source / 'analysis' / 'result.csv').write_text('x\n1\n')
    manager.configure_available_modules(['ml_lab', 'pypique'])
    manager.open(source)
    identity = manager.active_workspace_id
    manager.create_workspace('Another', activate=True)
    return manager, source, identity


def test_association_preserves_files_resources_and_active_workspace(tmp_path):
    manager, source, identity = legacy_workspace(tmp_path)
    before = manager.workspace_snapshot(identity)
    assert before['projects'] == []
    active = manager.active_workspace_id
    project = manager.associate_legacy_repository(identity, expected_path=str(source))
    assert project['available'] and project['path'] == str(source)
    after = manager.workspace_snapshot(identity)
    assert after['resources'] == before['resources']
    assert after['enabled_modules'] == before['enabled_modules']
    assert manager.active_workspace_id == active
    assert (source / 'analysis' / 'result.csv').read_text() == 'x\n1\n'
    assert manager.associate_legacy_repository(identity, expected_path=str(source)) == project
    assert WorkspaceManager(tmp_path / 'state').projects(identity) == [project]
    context = project_launch_context(after, project['id'], 'ml_lab', runtime={})
    assert context.project_root == source and context.workspace_id == identity


def test_stale_or_missing_source_refused(tmp_path):
    manager, source, identity = legacy_workspace(tmp_path)
    before = manager.state_file.read_bytes()
    with pytest.raises(WorkspaceError, match='changed'):
        manager.associate_legacy_repository(identity, expected_path=str(tmp_path / 'wrong'))
    shutil.rmtree(source)
    with pytest.raises(WorkspaceError, match='unavailable'):
        manager.associate_legacy_repository(identity, expected_path=str(source))
    assert manager.state_file.read_bytes() == before


def test_symlink_escape_refused(tmp_path):
    manager, source, identity = legacy_workspace(tmp_path)
    outside = tmp_path / 'outside'; outside.mkdir()
    (source / 'escape').symlink_to(outside, target_is_directory=True)
    manager.set_resource(identity, 'repository', root_id=manager.workspace_snapshot(identity)['resources']['repository']['root_id'], relative_path='escape')
    before = manager.state_file.read_bytes()
    with pytest.raises(WorkspaceError, match='registered root'):
        manager.associate_legacy_repository(identity, expected_path=str(outside))
    assert manager.state_file.read_bytes() == before


def test_existing_project_id_collision_preserves_multiple_projects(tmp_path):
    manager, source, identity = legacy_workspace(tmp_path)
    other = tmp_path / 'other'; other.mkdir()
    manager.register_root('other', path=other)
    original = manager.add_project(identity, 'Other', root_id='other', project_id=identity)
    project = manager.associate_legacy_repository(identity, expected_path=str(source))
    assert project['id'] != identity
    assert manager.projects(identity) == [original, project]


def test_http_association_contract(tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    manager, source, identity = legacy_workspace(tmp_path)
    app = create_app(state_dir=manager.state_dir)
    try:
        with app.test_client() as client:
            url = f'/api/research-workspaces/{identity}/projects/from-legacy'
            assert client.post(url, json={}).status_code == 400
            assert client.post(url, json={'expected_path':str(source)}, headers={'Origin':'https://example.invalid'}).status_code == 403
            assert client.post(url, json={'expected_path':'/wrong'}).status_code == 409
            result = client.post(url, json={'expected_path':str(source)})
            assert result.status_code == 200
            assert result.get_json()['project']['path'] == str(source)
    finally:
        app.extensions['pah_shutdown']()


def test_browser_legacy_recovery_and_explicit_selection(tmp_path):
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    from pah.contracts import ModuleManifest
    from pah.workspace_home import workspace_home_inventory
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    manager, source, identity = legacy_workspace(tmp_path)
    workspace = manager.workspace_snapshot(identity)
    home = workspace_home_inventory(workspace, {'ml_lab':ModuleManifest('ml_lab','ML Lab')}, [], host_id='h1', adapter_ids=['ml_lab'])
    html = Environment(loader=FileSystemLoader(str(ROOT / "pah/web/templates")), autoescape=select_autoescape(default_for_string=True)).from_string((ROOT/'pah/web/templates/workspace_overview.html').read_text()).render(workspace=workspace,home=home,host_id='h1',artifact_count=0,launch_modules=['ml_lab'],staged_launch_modules=['ml_lab'],url_for=lambda *a,**kw:'')
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, args=['--no-sandbox'])
        try:
            page = browser.new_page()
            page.set_default_timeout(4000)
            page.set_content(html)
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            def associate(path):
                project=manager.associate_legacy_repository(identity, expected_path=path)
                return {'ok':True,'project':project,'workspace':manager.workspace_snapshot(identity)}
            page.expose_function('associateFixture', associate)
            page.evaluate('''id => {
                window.calls=[];
                window.fetch=async (url,opts={})=>{
                    window.calls.push([url,opts.method||'GET']);
                    let data={};
                    if(url.endsWith('/sessions')) data={session:{session_id:'s1',workspace_id:id,host_instance_id:'h1',state:'open'}};
                    else if(url.endsWith('/projects/from-legacy')) data=await window.associateFixture(JSON.parse(opts.body).expected_path);
                    else if(url==='/api/research-workspaces') data={shared_roots:[]};
                    return {ok:true,status:200,json:async()=>data};
                };
            }''', identity)
            page.add_script_tag(content=(ROOT/'pah/web/static/pah-workspace-overview.js').read_text())
            assert page.locator('#workspaceProjectRecovery').is_visible()
            assert str(source) in page.locator('#workspaceProjectRecovery').inner_text()
            assert page.locator('.workspace-project-launch select').first.is_disabled()
            assert page.locator('.workspace-project-launch button').first.is_disabled()
            page.once('dialog',lambda d:d.dismiss())
            page.locator('#associateLegacyRepository').click()
            assert manager.projects(identity)==[]
            page.once('dialog',lambda d:d.accept())
            page.locator('#associateLegacyRepository').click()
            page.wait_for_function("document.getElementById('workspaceProjectRecovery').hidden", timeout=5000)
            project=manager.projects(identity)[0]
            page.locator(".workspace-staged-applications summary").click()
            for select in page.locator('.workspace-project-launch select').all():
                assert not select.is_disabled()
                assert select.input_value()==''
                select.select_option(project['id'])
            page.wait_for_function("[...document.querySelectorAll('.workspace-project-launch button')].every(b=>!b.disabled)", timeout=5000)
            assert not page.evaluate("window.calls.some(x=>x[0].includes('/modules/'))")
            assert not errors, errors
        finally:
            browser.close()
