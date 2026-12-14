"""03C: one host setting, explicit acknowledgement, local-only UI fixtures."""
from pathlib import Path
import shutil

import pytest

from pah import external_policy as policy

WEB = Path(__file__).resolve().parents[1] / 'pah/web'


@pytest.fixture
def root(tmp_path, monkeypatch):
    for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX', 'GIT_ALLOW_PROTOCOL'):
        monkeypatch.delenv(key, raising=False)
    result = tmp_path / 'host'
    result.mkdir()
    return result


def test_single_host_policy_panel():
    host = (WEB / 'templates/index.html').read_text()
    assert host.count('{% include "external_policy_panel.html" %}') == 1
    assert host.count('pah-external-policy.js') == 1
    assert host.count('pah-external-policy.css') == 1
    workspace = host.split('data-env-panel="workspace"', 1)[1].split('data-env-panel="applications"', 1)[0]
    assert 'external_policy_panel.html' in workspace
    for name in ('launcher', 'setup'):
        html = (WEB / 'templates' / f'{name}.html').read_text()
        assert 'external_policy_panel.html' not in html
        assert 'pah-external-policy.js' not in html
    panel = (WEB / 'templates/external_policy_panel.html').read_text()
    assert panel.count('type="checkbox"') == 1
    assert panel.count('type="button"') == 1


def test_http_policy_contract(root, tmp_path, monkeypatch):
    pytest.importorskip('flask')
    from pah import create_app
    app = create_app(state_dir=tmp_path / 'state')
    app.extensions['pah_component_versions'].root = root
    with app.test_client() as client:
        for path in ('/host', '/launcher', '/setup'):
            response = client.get(path)
            assert response.status_code == 200
            assert response.data.count(b'data-external-policy') == (1 if path == '/host' else 0)
        response = client.get('/api/external-policy')
        assert response.headers['Cache-Control'] == 'no-store'
        initial = response.get_json()
        assert initial['revision'] == 'unconfigured' and initial['configured_allow_external'] is False
        assert not policy.policy_path(root).exists()
        payload = {'allow_external': True, 'expected_revision': initial['revision'], 'acknowledge_risk': True}
        for invalid in ({}, {**payload, 'allow_external': 'true'}, {**payload, 'acknowledge_risk': False}, {**payload, 'root': '/other'}):
            assert client.post('/api/external-policy', json=invalid).status_code == 400
        assert client.post('/api/external-policy', data=payload).status_code == 400
        assert client.post('/api/external-policy', json=payload, headers={'Origin': 'https://example.invalid'}).status_code == 403
        assert client.post('/api/external-policy', json=payload, headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert not policy.policy_path(root).exists()
        enabled = client.post('/api/external-policy', json=payload, headers={'Origin': 'http://localhost'}).get_json()
        assert enabled['base_external_permitted']
        assert policy.external_decision(root, 'git_refresh', transport='https')['permitted']
        assert client.post('/api/external-policy', json={**payload, 'allow_external': False}).status_code == 409
        monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
        observed = client.get('/api/external-policy').get_json()
        assert observed['configured_allow_external'] and not observed['base_external_permitted']
        assert observed['pending_operations'] == ['research_service', 'application_service']
        disabled = client.post('/api/external-policy', json={**payload, 'allow_external': False, 'expected_revision': enabled['revision'], 'acknowledge_risk': False}).get_json()
        assert not disabled['configured_allow_external']
        policy.policy_path(root).write_text('invalid')
        assert not client.get('/api/external-policy').get_json()['valid']
        assert client.post('/api/external-policy', json={**payload, 'expected_revision': disabled['revision']}).status_code == 400
        assert policy.policy_path(root).read_text() == 'invalid'


def test_browser_policy_lifecycle(root, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    calls = []
    def fixture_request(path, method, payload):
        assert path == '/api/external-policy'
        calls.append((method, payload))
        try:
            data = policy.policy_snapshot(root) if method == 'GET' else policy.configure_policy(root, **payload)
            return {'ok': True, **data, 'managed_runtimes': [{
                'module_id': 'fixture', 'module_instance_id': 'fixture:1',
                'launch_external_permitted': False, 'isolated_offline': True,
                'restart_required_to_refresh_launch_environment': data['revision'] != 'unconfigured',
            }]}
        except policy.ExternalPolicyError as exc:
            return {'ok': False, 'error': str(exc)}
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page()
            page.expose_function('fixtureRequest', fixture_request)
            page.set_content((WEB / 'templates/external_policy_panel.html').read_text())
            page.add_style_tag(content=(WEB / 'static/pah-external-policy.css').read_text())
            page.add_script_tag(content="""window.fetch=async (path,opts={})=>{
              const data=await fixtureRequest(path,opts.method||'GET',opts.body?JSON.parse(opts.body):null);
              return {ok:data.ok,json:async()=>data};
            };""" + (WEB / 'static/pah-external-policy.js').read_text())
            choice = page.get_by_role('checkbox', name='Allow external services communication')
            apply = page.get_by_role('button', name='Apply & Refresh Restrictions')
            refresh = apply
            status = page.locator('[data-policy-status]')
            message = page.locator('[data-policy-message]')
            status.get_by_text('Local only', exact=True).wait_for()
            assert not choice.is_checked() and calls == [('GET', None)]
            assert not policy.policy_path(root).exists()
            page.once('dialog', lambda d: d.dismiss())
            choice.click()
            assert not choice.is_checked() and len(calls) == 1
            page.once('dialog', lambda d: d.accept())
            choice.click()
            message.get_by_text('Policy saved', exact=False).wait_for()
            assert choice.is_checked() and policy.policy_snapshot(root)['configured_allow_external']
            assert calls[-1][1] == {'allow_external': True, 'expected_revision': 'unconfigured', 'acknowledge_risk': True}
            revision = policy.policy_snapshot(root)['revision']
            refresh.click()
            message.get_by_text('Restrictions refreshed', exact=False).wait_for()
            assert calls[-1] == ('GET', None) and policy.policy_snapshot(root)['revision'] == revision
            monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
            refresh.click()
            status.get_by_text('Local only — hard offline override', exact=True).wait_for()
            assert choice.is_checked()
            page.get_by_text('Effective restriction diagnostics').click()
            assert 'PAH_LOCAL_ONLY' in page.locator('[data-policy-overrides]').inner_text()
            assert 'Research services: Partial coverage' in page.locator('[data-policy-decisions]').inner_text()
            assert '1 requires a restart' in page.locator('[data-policy-runtimes]').inner_text()
            assert 'fixture (fixture:1): Local-only at launch — isolated offline recipe' in page.locator('[data-policy-decisions]').inner_text()
            # A stale tab cannot overwrite a policy changed in another session.
            current = policy.policy_snapshot(root)
            policy.configure_policy(root, allow_external=False, expected_revision=current['revision'])
            choice.click()
            message.get_by_text('Policy changed; refresh restrictions', exact=False).wait_for()
            assert choice.is_disabled() and not refresh.is_disabled()
            assert 'not confirmed' in status.inner_text()
            refresh.click()
            status.get_by_text('Local only', exact=True).wait_for()
            assert not choice.is_checked()
            page.once('dialog', lambda d: d.accept())
            choice.click()
            message.get_by_text('Policy saved', exact=False).wait_for()
            assert 'hard offline override' in status.inner_text()
            choice.click()
            status.get_by_text('Local only', exact=True).wait_for()
            assert not policy.policy_snapshot(root)['configured_allow_external']
            policy.policy_path(root).write_text('broken')
            refresh.click()
            status.get_by_text('Local only — invalid policy', exact=True).wait_for()
            assert choice.is_disabled() and not refresh.is_disabled()
            assert policy.policy_path(root).read_text() == 'broken'
        finally:
            browser.close()
