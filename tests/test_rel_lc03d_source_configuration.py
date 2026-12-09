"""Portable registry and Environment source observations without installations."""
from pathlib import Path
import json
import shutil

import pytest

from pah.component_versions import ComponentVersionManager
from pah.source_locations import (SourceLocationError, config_file, configure_source,
    source_configuration, export_portable_sources, import_portable_sources, main,
    require_source)

ROOT = Path(__file__).resolve().parents[1]


def make_source(path, name):
    path.mkdir(parents=True)
    (path / 'pyproject.toml').write_text(f'[project]\nname="{name}"\n')
    return path


@pytest.fixture
def layout(tmp_path):
    host = make_source(tmp_path / 'host', 'project-assistant-host')
    base = tmp_path / 'sources'
    first = make_source(base / 'quality', 'pyPIQUE')
    second = make_source(base / 'data', 'ml_lab')
    return host, base, first, second


def row(report, key):
    return next(item for item in report['components'] if item['component_id'] == key)


def test_configuration_distinguishes_saved_and_effective(layout, monkeypatch):
    host, base, first, second = layout
    configure_source(host, 'pypique', str(first))
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(second))
    before = config_file(host).read_bytes()
    report = source_configuration(host)
    item = row(report, 'pypique')
    assert item['saved_path'] == str(first)
    assert item['candidate'] == str(second)
    assert item['origin'] == 'environment' and not item['editable']
    assert not item['standalone_eligible']
    assert not row(report, 'pah')['editable']
    assert not row(report, 'research_search')['editable']
    assert config_file(host).read_bytes() == before
    assert report['installation_verified'] is False


def test_malformed_registry_visible_and_not_overwritten(layout):
    host, base, first, second = layout
    path = config_file(host)
    path.parent.mkdir()
    path.write_text('{bad')
    report = source_configuration(host)
    assert report['configuration_error']
    assert all(not item['editable'] for item in report['components'])
    with pytest.raises(SourceLocationError):
        configure_source(host, 'pypique', str(first))
    assert path.read_text() == '{bad'


def test_portable_roundtrip_preserves_unlisted_and_requires_apply(layout, tmp_path):
    host, base, first, second = layout
    configure_source(host, 'pypique', str(first))
    doc = export_portable_sources(host, base)
    assert doc == {'schema': 'pah-portable-sources@1', 'sources': {'pypique': 'quality'}}
    other = tmp_path / 'relocated'
    new = make_source(other / 'quality', 'pyPIQUE')
    configure_source(host, 'ml_lab', str(second))
    before = config_file(host).read_bytes()
    preview = import_portable_sources(host, doc, other)
    assert preview['changes'][0]['selected_path'] == str(new) and not preview['applied']
    assert config_file(host).read_bytes() == before
    applied = import_portable_sources(host, doc, other, apply=True)
    assert applied['applied'] and require_source(host, 'pypique') == new
    assert require_source(host, 'ml_lab') == second
    assert first.is_dir()


@pytest.mark.parametrize('invalid', ['../quality', '/quality', 'C:/quality', 'a\\b', 'quality/../quality', 'quality//child', '.', ''])
def test_import_rejects_nonportable_paths(layout, invalid):
    host, base, first, second = layout
    with pytest.raises(SourceLocationError):
        import_portable_sources(host, {'schema': 'pah-portable-sources@1', 'sources': {'pypique': invalid}}, base, apply=True)
    assert not config_file(host).exists()


def test_import_is_all_or_nothing_on_bad_component(layout):
    host, base, first, second = layout
    configure_source(host, 'pypique', str(first))
    before = config_file(host).read_bytes()
    with pytest.raises(SourceLocationError):
        import_portable_sources(host, {'schema': 'pah-portable-sources@1', 'sources': {'ml_lab': 'data', 'pypique': 'data'}}, base, apply=True)
    assert config_file(host).read_bytes() == before


def test_import_rejects_symlink_escape_and_overrides(layout, tmp_path, monkeypatch):
    host, base, first, second = layout
    outside = make_source(tmp_path / 'outside', 'pyPIQUE')
    (base / 'link').symlink_to(outside, target_is_directory=True)
    with pytest.raises(SourceLocationError, match='escapes'):
        import_portable_sources(host, {'schema': 'pah-portable-sources@1', 'sources': {'pypique': 'link'}}, base, apply=True)
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(first))
    with pytest.raises(SourceLocationError, match='override'):
        import_portable_sources(host, {'schema': 'pah-portable-sources@1', 'sources': {'pypique': 'quality'}}, base, apply=True)
    assert not config_file(host).exists()


def test_export_refuses_saved_path_outside_base(layout, tmp_path):
    host, base, first, second = layout
    outside = make_source(tmp_path / 'outside', 'pyPIQUE')
    configure_source(host, 'pypique', str(outside))
    with pytest.raises(SourceLocationError, match='descendant'):
        export_portable_sources(host, base)


def test_cli_preview_and_duplicate_keys(layout, tmp_path, capsys):
    host, base, first, second = layout
    doc = tmp_path / 'sources.json'
    doc.write_text('{"schema":"pah-portable-sources@1","sources":{"pypique":"quality","pypique":"data"}}')
    args = ['--root', str(host), 'import-portable', str(doc), '--base', str(base)]
    assert main(args + ['--apply']) == 2
    assert not config_file(host).exists()
    doc.write_text(json.dumps({'schema': 'pah-portable-sources@1', 'sources': {'pypique': 'quality'}}))
    assert main(args) == 0
    assert not json.loads(capsys.readouterr().out)['applied']
    assert not config_file(host).exists()
    assert main(args + ['--apply']) == 0
    assert require_source(host, 'pypique') == first


def test_manager_save_does_not_depend_on_git_snapshot(layout, monkeypatch):
    host, base, first, second = layout
    manager = ComponentVersionManager(host)
    def fail():
        raise AssertionError('Git snapshot must not be invoked by source configuration')
    monkeypatch.setattr(manager, 'snapshot', fail)
    result = manager.configure_source_only('pypique', str(first))
    assert row(result, 'pypique')['standalone_eligible']
    assert row(manager.configure_source_only('pypique', None), 'pypique')['saved_path'] is None


def test_environment_sources_browser_fixture():
    pw = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    html = (ROOT / 'pah/web/templates/index.html').read_text()
    dialog = '<dialog id="pahEnvironmentDialog"' + html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0] + '</dialog>'
    source = (ROOT / 'pah/web/static/pah.js').read_text()
    functions = source[source.index('  let environmentSourceRequest ='):source.index('  function selectEnvironmentPanel(')]
    bootstrap = '''const $=id=>document.getElementById(id); window.requests=[];
    const api=(path,options)=>new Promise((resolve,reject)=>requests.push({path,options,resolve,reject}));
    window.refreshSources=()=>refreshEnvironmentSources();'''
    record = {'schema': 'pah-source-configuration@1', 'config_path': '/host/.pah/source_locations.json', 'components': [
        {'component_id': 'pypique', 'label': 'pyPIQUE', 'source_kind': 'git', 'status': 'valid', 'saved_path': '/old', 'candidate': '/old', 'resolved_path': '/old', 'origin': 'saved', 'editable': True, 'standalone_eligible': True},
        {'component_id': 'ml_lab', 'label': 'ML_Lab', 'source_kind': 'invalid', 'status': 'invalid', 'saved_path': '/data', 'candidate': '/override', 'origin': 'environment', 'environment_override': '/override', 'editable': False, 'diagnostic': 'Identity mismatch'}]}
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page()
            page.set_content(dialog)
            page.add_script_tag(content=bootstrap + functions)
            page.evaluate('''() => { document.querySelector('dialog').showModal(); document.querySelector('[data-env-panel="sources"]').hidden=false; refreshSources(); refreshSources(); }''')
            page.evaluate('(data)=>requests[1].resolve(data)', record)
            page.get_by_text('Identity mismatch').wait_for()
            assert page.get_by_role('button', name='Locate source for ML_Lab').count() == 0
            page.evaluate('()=>requests[0].resolve({schema:"pah-source-configuration@1",components:[],config_path:"stale"})')
            assert page.get_by_text('Identity mismatch').count() == 1
            page.once('dialog', lambda d: d.accept('/new'))
            page.get_by_role('button', name='Locate source for pyPIQUE').click()
            assert page.evaluate('JSON.parse(requests[2].options.body)') == {'key':'pypique','path':'/new'}
            assert page.get_by_role('button', name='Refresh local source observations').is_disabled()
            page.evaluate('()=>requests[2].reject(new Error("connection lost"))')
            page.get_by_text('Save outcome not confirmed', exact=False).wait_for()
            assert page.get_by_role('button', name='Refresh local source observations').is_enabled()
            assert page.evaluate('requests.every(r=>r.path==="/api/components/source-configuration")')
        finally:
            browser.close()


def test_portable_symlink_loop_reports_validation_error(layout):
    host, base, first, second = layout
    (base / 'loop').symlink_to('loop')
    with pytest.raises(SourceLocationError):
        import_portable_sources(host, {'schema': 'pah-portable-sources@1', 'sources': {'pypique': 'loop'}}, base, apply=True)
    assert not config_file(host).exists()


def test_http_source_configuration_contract(layout, tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    host, base, first, second = layout
    app = create_app(state_dir=tmp_path / 'state')
    manager = app.extensions['pah_component_versions']
    manager.root = host
    app.config['TESTING'] = True
    with app.test_client() as client:
        endpoint = '/api/components/source-configuration'
        result = client.get(endpoint)
        assert result.status_code == 200
        assert result.get_json()['schema'] == 'pah-source-configuration@1'
        result = client.post(endpoint, json={'key': 'pypique', 'path': str(first)})
        assert result.status_code == 200
        assert row(result.get_json(), 'pypique')['saved_path'] == str(first)
        before = config_file(host).read_bytes()
        assert client.post(endpoint, json={'key': 'pypique'}).status_code >= 400
        assert client.post(endpoint, json={'key': 'pypique', 'path': 123}).status_code >= 400
        assert config_file(host).read_bytes() == before
        assert client.post(endpoint, json={'key': 'pypique', 'path': None}).status_code == 200
