"""Declaration planning, dependency closure and side-effect isolation."""
from importlib.resources import files
import json
import subprocess
import sys

import pytest

from pah.ecosystem_manifest import parse_manifest
from pah.installation_profiles import ProfileError, installation_profiles, plan_installation
from pah import lifecycle


@pytest.mark.parametrize('profile,apps', [
    ('core', set()),
    ('software_quality_lab', {'pypique', 'hsqa_dbn'}),
    ('code_data_lab', {'code_analyzer', 'ml_lab'}),
    ('research_workbench', {'tech_documents', 'reference_manager'}),
    ('full', {'pypique', 'hsqa_dbn', 'code_analyzer', 'ml_lab', 'tech_documents', 'reference_manager'}),
])
def test_profiles(profile, apps):
    plan = plan_installation(profile)
    assert set(plan['selected_component_ids']) == apps
    assert set(plan['component_order']) == apps | {'pah', 'pah_shared'}
    assert plan['component_order'][:2] == ['pah_shared', 'pah']
    for edge in plan['declared_dependency_edges']:
        assert plan['component_order'].index(edge['component']) < plan['component_order'].index(edge['consumer'])
    assert plan['execution_authorized'] is False and plan['installation_verified'] is False
    assert plan['declaration_status'] == 'resolved'


def test_extras_and_evidence():
    plan = plan_installation('software_quality_lab')
    by_id = {c['component_id']: c for c in plan['components']}
    assert by_id['pypique']['default_extra'] == 'full'
    assert by_id['hsqa_dbn']['default_extra'] == 'visual'
    assert by_id['pah_shared']['selection_reasons'] == ['required_in_all_profiles', 'declared_dependency']
    assert {e['when_extra'] for e in plan['declared_dependency_edges']} == {None, 'visual', 'full'}
    assert {e['consumer']: e['constraint'] for e in plan['declared_dependency_edges']} == {
        'pah': '>=0.4.1,<0.5', 'pypique': '>=0.4.1,<0.5', 'hsqa_dbn': '>=0.4,<0.5'}


def test_custom_canonicalization_and_unresolved_companion():
    plan = plan_installation('custom', components=['paper_searcher', 'research_search', 'ml_lab', 'ml_lab'])
    assert plan == plan_installation('custom', components=['ml_lab', 'research_search'])
    assert plan['selected_component_ids'] == ['ml_lab', 'research_search']
    assert plan['declaration_status'] == 'blocked'
    assert any(d['code'] == 'unresolved_source_package_contract' for d in plan['diagnostics'])
    assert next(c for c in plan['components'] if c['component_id'] == 'research_search')['distribution'] is None


def test_verified_primary_owners_do_not_invent_companion_dependency():
    plan = plan_installation('research_workbench')
    assert 'research_search' not in plan['component_order']
    assert plan['declaration_status'] == 'resolved'
    assert not [d for d in plan['diagnostics'] if d['severity'] == 'blocker']
    assert any(d['code'] == 'research_search_relationship_unverified' for d in plan['diagnostics'])


def test_transitive_closure_from_manifest_not_profile():
    raw = json.loads(files('pah').joinpath('ecosystem_manifest.json').read_text())
    edge = raw['components']['ml_lab']['dependencies'][0].copy()
    edge.update(component='code_analyzer', when_extra='ui')
    raw['components']['ml_lab']['dependencies'].append(edge)
    edge = edge.copy()
    edge.update(component='research_search', when_extra='web')
    raw['components']['code_analyzer']['dependencies'].append(edge)
    plan = plan_installation('custom', components=['ml_lab'], manifest=parse_manifest(json.dumps(raw)))
    assert plan['dependency_added_component_ids'] == ['code_analyzer', 'research_search']
    assert plan['component_order'].index('research_search') < plan['component_order'].index('code_analyzer') < plan['component_order'].index('ml_lab')
    assert plan['declaration_status'] == 'blocked'


@pytest.mark.parametrize('profile,components', [('unknown', ()), ('core', ['ml_lab']), ('custom', ['unknown']), ('custom', [123]), ('custom', 'ml_lab')])
def test_invalid_selection(profile, components):
    with pytest.raises(ProfileError):
        plan_installation(profile, components=components)


def test_empty_custom_includes_required():
    assert plan_installation('custom')['component_order'] == ['pah_shared', 'pah']


def test_cli_read_only(tmp_path, monkeypatch, capsys):
    target = tmp_path / 'nonexistent'
    monkeypatch.setattr(lifecycle, 'setup', lambda *a, **k: pytest.fail('setup called'))
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('subprocess called'))
    assert lifecycle.main(['--root', str(target), 'profiles']) == 0
    assert len(json.loads(capsys.readouterr().out)['profiles']) == 5
    assert lifecycle.main(['--root', str(target), 'plan', '--profile', 'code_data_lab']) == 0
    assert json.loads(capsys.readouterr().out)['component_order'] == ['pah_shared', 'pah', 'code_analyzer', 'ml_lab']
    assert lifecycle.main(['--root', str(target), 'plan', '--profile', 'custom', '--component', 'paper_searcher']) == 1
    assert json.loads(capsys.readouterr().out)['declaration_status'] == 'blocked'
    assert lifecycle.main(['plan', '--component', 'ml_lab']) == 2
    assert 'custom profile' in capsys.readouterr().err
    assert not target.exists()
