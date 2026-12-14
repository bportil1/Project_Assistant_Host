"""Cross-repository host/Shared contract checks, without contacting services."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from pah import external_policy as host
from pah.components import ECOSYSTEM
from pah.runtime_policy import bind_runtime_policy
from pah.shared_policy_probe import PROBE, contract_expectation


@pytest.fixture
def shared(monkeypatch):
    rp = pytest.importorskip('pah_shared.runtime_policy')
    for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX', 'GIT_ALLOW_PROTOCOL', 'PAH_HOST_INSTANCE_ID', 'PAH_MODULE_INSTANCE_ID',
                'PAH_EXTERNAL_POLICY_FILE', 'PAH_EXTERNAL_POLICY_REVISION', 'PAH_EXTERNAL_POLICY_ALLOW'):
        monkeypatch.delenv(key, raising=False)
    return rp


def test_policy_catalog_and_offline_probe(shared, monkeypatch):
    assert shared.OPERATIONS == host.OPERATIONS
    assert shared.SCHEMA == host.SCHEMA
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    namespace = {}
    exec(PROBE, namespace)
    assert Path(namespace['verify_runtime_policy'](contract_expectation())).is_file()
    monkeypatch.setattr(shared, 'OPERATIONS', {})
    with pytest.raises(ValueError, match='Incompatible'):
        namespace['verify_runtime_policy'](contract_expectation())


def test_all_primary_managed_profiles_have_shared_dependency():
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version
    required = ECOSYSTEM.component('pah').dependencies[0]
    assert Version('0.4.0') not in SpecifierSet(required.constraint)
    assert Version('0.4.1') in SpecifierSet(required.constraint)
    for c in ECOSYSTEM.components.values():
        if c.role == 'application':
            edges = [d for d in c.dependencies if d.component == 'pah_shared' and d.when_extra in (None, c.package.default_extra)]
            assert edges, c.key
            assert all(Version('0.4.1') in SpecifierSet(d.constraint) for d in edges)


def test_real_child_observes_canonical_policy_and_revocation(shared, tmp_path):
    root = tmp_path / 'host'; root.mkdir()
    def change(allowed):
        return host.configure_policy(root, allow_external=allowed, acknowledge_risk=allowed,
                                     expected_revision=host.policy_snapshot(root)['revision'])
    change(True)
    env = os.environ.copy()
    bind_runtime_policy(root, env, isolated=False)
    code = '''import json,sys
from pah_shared.runtime_policy import external_decision
for line in sys.stdin:
    print(json.dumps(external_decision('application_service')), flush=True)
'''
    env['PYTHONPATH'] = str(Path(shared.__file__).resolve().parents[1])
    # The child executes the actual reader, but never invokes any network API.
    with subprocess.Popen([sys.executable, '-u', '-c', code], env=env, cwd=tmp_path,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            def read():
                child.stdin.write('observe\n'); child.stdin.flush()
                return json.loads(child.stdout.readline())
            assert read()['permitted']
            change(False)
            revoked = read()
            assert not revoked['permitted'] and revoked['policy_changed_since_launch']
        finally:
            child.stdin.close()
    isolated = os.environ.copy()
    change(True)
    bind_runtime_policy(root, isolated, isolated=True)
    assert isolated['PAH_EXTERNAL_POLICY_ALLOW'] == '0' and isolated['PAH_LOCAL_ONLY'] == '1'
