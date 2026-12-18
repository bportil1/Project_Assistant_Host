"""Declaration validation and legacy projection regression."""
from dataclasses import asdict, FrozenInstanceError
from importlib.resources import files
import json
from pathlib import Path
import pytest
from pah.components import ECOSYSTEM, GIT_COMPONENTS, PYTHON_COMPONENTS
from pah.ecosystem_manifest import ManifestError, load_manifest, parse_manifest
from pah.source_locations import DISTRIBUTIONS, KNOWN_KEYS, SOURCE_NAMES


def raw():
    return files('pah').joinpath('ecosystem_manifest.json').read_text(encoding='utf-8')


def test_identities_and_policy():
    m = load_manifest()
    assert m == ECOSYSTEM
    assert m.schema_version == 2
    assert 'lab_workflow_rail.mjs' in m.required_shared_assets
    assert all(c.acquisition_repository is not None for c in m.components.values() if c.role != 'companion')
    assert len(m.components) == 9
    assert {c.key for c in m.components.values() if c.required_in_all_profiles} == {'pah', 'pah_shared'}
    dep, = m.component('pah').dependencies
    assert (dep.component, dep.constraint, dep.when_extra, dep.basis) == ('pah_shared', '>=0.4.2,<0.5', None, 'required_infrastructure_policy')
    for key, extra in [('pypique', 'full'), ('hsqa_dbn', 'visual'), ('ml_lab', 'ui'), ('code_analyzer', 'web')]:
        edge, = m.component(key).dependencies
        assert (edge.component, edge.constraint, edge.when_extra, edge.basis) == ('pah_shared', '>=0.4.1,<0.5' if key == 'pypique' else '>=0.4,<0.5', extra, 'archive_metadata')
    for key in ('tech_documents', 'reference_manager'):
        edge, = m.component(key).dependencies
        assert (edge.component, edge.constraint, edge.when_extra, edge.basis) == ('pah_shared', '>=0.4.1,<0.5', None, 'required_infrastructure_policy')
        assert m.component(key).owner_contract == 'archive_metadata'
        assert m.component(key).package.entry_points == (('pah.runtimes', key),)
    companion = m.component('paper_searcher')
    assert companion is m.component('research_search')
    assert companion.package is None and companion.repository_name is None
    assert not ({'paper_searcher', 'research_search', 'pah'} & KNOWN_KEYS)
    assert 'pah_shared' in KNOWN_KEYS
    with pytest.raises(ManifestError):
        _ = companion.legacy_path


def test_immutable():
    with pytest.raises(TypeError):
        ECOSYSTEM.components['new'] = None
    with pytest.raises(TypeError):
        ECOSYSTEM.aliases['new'] = 'pah'
    with pytest.raises(FrozenInstanceError):
        ECOSYSTEM.component('pah').role = 'application'


def test_legacy_projection_parity():
    evidence = json.loads((Path(__file__).resolve().parents[1] / 'docs/architecture/rel-lc/REL-LC-01A_SOURCE_EVIDENCE.json').read_text())['host_declarations']
    # 04B-02 reconciles three owner entry points using the 04A audit.
    for row in evidence['python']:
        if row['key'] in ('code_analyzer', 'tech_documents', 'reference_manager'):
            row['pah_entry_points'] = [['pah.runtimes', row['key']]]
    # PAH-RESET changes installation paths, not scientific owner contracts.
    for row in evidence['python']:
        for field in ('path', 'install_spec'):
            if row[field].startswith('../'):
                row[field] = 'modules/' + row[field][3:]
    for row in evidence['git']:
        if row['path'].startswith('../'):
            row['path'] = 'modules/' + row['path'][3:]
        row['repository_url_declared'] = True
        row['default_branch'] = 'refactor' if row['key'] == 'hsqa_dbn' else 'main'
    assert json.loads(json.dumps([asdict(c) for c in PYTHON_COMPONENTS])) == evidence['python']
    actual_git = []
    for c in GIT_COMPONENTS:
        row = asdict(c)
        row['repository_url_declared'] = bool(row.pop('repository_url'))
        row['remote_verified'] = False
        actual_git.append(row)
    assert actual_git == evidence['git']
    assert DISTRIBUTIONS == evidence['distribution_hints']
    assert SOURCE_NAMES == {**{c.key: Path(c.path).name for c in GIT_COMPONENTS}, 'pah_shared': 'PAH_Shared'}
    assert set(KNOWN_KEYS) == set(DISTRIBUTIONS) == set(SOURCE_NAMES)


@pytest.mark.parametrize('change', [
    lambda p: p.update(schema_version=3),
    lambda p: p.update(schema_version=True),
    lambda p: p.update(extra='unexpected'),
    lambda p: p['components'].pop('pah_shared'),
    lambda p: p['components']['pah_shared'].update(required_in_all_profiles=False),
    lambda p: p['components']['pah'].update(dependencies=[]),
    lambda p: p['components']['ml_lab'].update(role='other'),
    lambda p: p['components']['ml_lab'].update(repository_name='../../outside'),
    lambda p: p['components']['ml_lab'].update(repository_name='pyPIQUE'),
    lambda p: p['components']['ml_lab'].update(source_kinds=['remote_exec']),
    lambda p: p['components']['ml_lab']['package'].update(distribution='pah_shared'),
    lambda p: p['components']['ml_lab']['package'].update(default_extra='[bad]'),
    lambda p: p['components']['ml_lab']['package'].update(imports=[123]),
    lambda p: p['components']['ml_lab']['package'].update(compatibility_tests=['../outside']),
    lambda p: p['components']['ml_lab']['package'].update(entry_points=[['pah.runtimes']]),
    lambda p: p['components']['ml_lab']['dependencies'][0].update(component='missing'),
    lambda p: p['components']['ml_lab']['dependencies'][0].update(when_extra='wrong'),
    lambda p: p['components']['ml_lab']['dependencies'][0].update(constraint='run command'),
    lambda p: p['components']['pah_shared'].update(dependencies=[dict(p['components']['pah']['dependencies'][0], component='pah')]),
    lambda p: p['components']['ml_lab'].update(aliases=['pah']),
    lambda p: p['components']['ml_lab'].update(aliases=['paper_searcher']),
    lambda p: p['components']['research_search'].update(repository_name='guessed'),
    lambda p: p['components']['ml_lab'].pop('git_hint'),
])
def test_invalid_declaration(change):
    payload = json.loads(raw())
    change(payload)
    with pytest.raises(ManifestError):
        parse_manifest(json.dumps(payload))


def test_duplicate_keys():
    with pytest.raises(ManifestError, match='duplicate JSON key'):
        parse_manifest(raw().replace('"schema_version": 2', '"schema_version": 99, "schema_version": 2'))
    with pytest.raises(ManifestError, match='duplicate JSON key'):
        parse_manifest(raw().replace('"role": "host"', '"role": "application", "role": "host"'))


def test_missing_resource(monkeypatch):
    import pah.ecosystem_manifest as module
    class Missing:
        def joinpath(self, *_):
            return self
        def read_text(self, **_):
            raise FileNotFoundError('fixture')
    monkeypatch.setattr(module, 'files', lambda *_: Missing())
    with pytest.raises(ManifestError, match='Cannot read packaged ecosystem manifest'):
        module.load_manifest()
