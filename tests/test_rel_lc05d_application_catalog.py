"""Fresh install inventory must not mistake host fallback adapters for packages."""
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from pah.application_catalog import application_catalog
from pah.components import ECOSYSTEM
from pah import lifecycle


@pytest.fixture
def host(tmp_path):
    root = tmp_path / 'Project_Assistant_Host'
    root.mkdir()
    (root / 'pyproject.toml').write_text('[project]\nname="project-assistant-host"\n')
    return root


class Distribution:
    def __init__(self, key='ml_lab', direct=None, entries=True):
        package = ECOSYSTEM.component(key).package
        self.metadata = {'Name': package.distribution}
        self.version = '1.0.0'
        self.entry_points = [SimpleNamespace(group=g, name=n) for g,n in package.entry_points] if entries else []
        self.direct = direct

    def read_text(self, name):
        assert name == 'direct_url.json'
        return self.direct


def rows(root, **kwargs):
    return {row['module_id']: row for row in application_catalog(root, **kwargs)['modules']}


def fail_probe(key):
    pytest.fail(f'Unexpected runtime probe for {key}')


def test_core_only_lists_all_managed_owners_without_probing(host):
    result = rows(host, distributions=[], registered=['code_analyzer','reference_manager','research_search','tech_documents'], runtime_status=fail_probe)
    assert set(result) == {'ml_lab','pypique','hsqa_dbn','code_analyzer','tech_documents','reference_manager','research_search'}
    assert result['code_analyzer']['registered'] and result['code_analyzer']['installed'] is False
    assert result['ml_lab']['source_observation']['status'] == 'missing'
    assert result['research_search']['installed'] is None
    assert result['research_search']['installation_status'] == 'unresolved'
    assert all(row['runtime'] is None for row in result.values())
    assert not (host / '.pah').exists()


def test_source_present_is_not_installation(host):
    source = host.parent / 'ML_Lab'
    source.mkdir()
    (source / 'pyproject.toml').write_text('[project]\nname="ml-lab"\n')
    item = rows(host, distributions=[], enabled=['ml_lab'], runtime_status=fail_probe)['ml_lab']
    assert item['source_observation']['standalone_eligible']
    assert item['installed'] is False and item['enabled']


def test_wheel_without_checkout_can_report_runtime(host):
    item = rows(host, distributions=[Distribution()], registered=['ml_lab'], runtime_status=lambda key: {'available': True, 'launchable': True})['ml_lab']
    assert item['installed'] is True and item['installation_status'] == 'metadata_present'
    assert item['source_observation']['status'] == 'missing'
    assert item['runtime']['available'] and not item['enabled']
    assert not application_catalog(host, distributions=[])['execution_authorized']


@pytest.mark.parametrize('distributions,status', [([Distribution(),Distribution()], 'ambiguous'), ([Distribution(entries=False)], 'entry_points_missing'), ([Distribution(direct='bad json')], 'metadata_invalid')])
def test_bad_metadata_never_probes_runtime(host, distributions, status):
    item = rows(host, distributions=distributions, registered=['ml_lab'], runtime_status=fail_probe)['ml_lab']
    assert item['installation_status'] == status and item['runtime'] is None


def test_installed_unregistered_needs_rediscovery(host):
    item = rows(host, distributions=[Distribution()], runtime_status=fail_probe)['ml_lab']
    assert item['installed'] and not item['registered']
    assert 'Restart' in item['installation_diagnostic']


def test_staging_is_not_installation_or_activation(host):
    state = host / '.pah'; state.mkdir()
    (state / 'component_environments.json').write_text(json.dumps({'schema':'pah-component-environments@1','bindings':{'ml_lab':{'interpreter':str(host.parent/'env/bin/python'),'prefix':str(host.parent/'env')}}}))
    item = rows(host, distributions=[], runtime_status=fail_probe)['ml_lab']
    assert item['staged'] and item['installed'] is False and item['runtime'] is None


def test_failed_enumeration_is_unknown(host):
    def broken():
        yield Distribution()
        raise RuntimeError('broken metadata')
    item = rows(host, distributions=broken(), runtime_status=fail_probe)['ml_lab']
    assert item['installation_status'] == 'unknown' and item['installed'] is None


@pytest.mark.parametrize('version,ready', [(None,False),('0.3.0',False),('0.4.0',False),('0.4.1',True)])
def test_doctor_requires_manifest_shared_even_without_source(host, monkeypatch, version, ready, capsys):
    venv = host / '.venv/bin/python'; venv.parent.mkdir(parents=True); venv.touch()
    monkeypatch.setattr(lifecycle, '_installed_version', lambda *_: version)
    monkeypatch.setattr(lifecycle, 'declared_constraints', lambda *_a,**_k: ())
    monkeypatch.setattr(lifecycle, '_installed_missing_graph_assets', lambda *_: ())
    monkeypatch.setattr(lifecycle, '_import_status', lambda *_a,**_k: (True,[]))
    monkeypatch.setattr(lifecycle, '_entry_point_status', lambda *_a,**_k: (True,[]))
    report = lifecycle.doctor_report(host)
    assert report['host_python_prerequisites_ok'] and report['shared']['required']
    assert report['shared']['ok'] is ready and report['ok'] is ready
    lifecycle.print_doctor(report)
    output = capsys.readouterr().out
    assert 'Optional (legacy doctor)' not in output
    assert ('PAH required components are ready.' in output) is ready


def test_catalog_endpoint_does_not_replace_workspace_registry():
    root = Path(__file__).resolve().parents[1]
    app = (root/'pah/app.py').read_text()
    assert '@app.get("/api/components/applications")' in app
    assert '@app.post("/api/components/applications")' not in app
    assert '@app.get("/api/orchestration/modules")' in app
