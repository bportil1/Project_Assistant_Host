"""Real local wheels and venvs; no owner code or external downloads."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

from pah import component_environments as ce
from pah import installed_verification as iv
from pah import offline_provisioning as op
from pah import offline_source_builds as builds
from test_rel_lc04c_offline_provisioning import local, wheel


@pytest.fixture
def installed(local):
    root, house, dest = local
    result = op.provision(root, 'ml_lab', [house], dest, stage=True)
    return root, house, dest, result


def test_real_receipt_and_verification(installed):
    root, house, dest, result = installed
    receipt = json.loads(Path(result['evidence']).read_text())
    assert receipt['selected_wheels']['ml-lab']['sha256'] == hashlib.sha256((house / 'ml_lab-1.0-py3-none-any.whl').read_bytes()).hexdigest()
    assert 'ui-support' in receipt['selected_wheels']
    report = iv.verify_installation(root, 'ml_lab')
    assert report['evidence_verified'] and report['dependency_compatibility_verified']
    assert not report['source_revision_verified'] and not report['activation_enabled']


def test_same_version_metadata_edit_detected(installed):
    root, _, dest, _ = installed
    metadata = next(dest.rglob('ml_lab-1.0.dist-info/METADATA'))
    metadata.write_text(metadata.read_text() + '\nSummary: changed\n')
    report = iv.verify_installation(root, 'ml_lab')
    assert not report['evidence_verified']
    assert 'RECORD verification failed' in report['diagnostics'][0]


def test_record_rewrite_detected(installed):
    root, _, dest, _ = installed
    record = next(dest.rglob('ml_lab-1.0.dist-info/RECORD'))
    record.write_text(record.read_text() + '\n')
    assert not iv.verify_installation(root, 'ml_lab')['evidence_verified']


def test_report_rewrite_detected(installed):
    root, _, dest, _ = installed
    report = dest / 'pah-pip-install-report.json'
    report.write_text(report.read_text() + '\n')
    assert not iv.verify_installation(root, 'ml_lab')['evidence_verified']


def test_preexisting_environment_no_implicit_approval(installed):
    root, _, dest, _ = installed
    (dest / iv.RECEIPT).unlink()
    result = iv.verify_installation(root, 'ml_lab')
    assert not result['evidence_verified'] and 'missing' in result['diagnostics'][0]
    assert not (dest / iv.RECEIPT).exists()


def test_wheel_report_mismatch(tmp_path):
    report = tmp_path / 'report.json'
    report.write_text(json.dumps({'install':[{'metadata':{'name':'ml-lab','version':'1.0'}, 'download_info':{'url':'file:///tmp/ml_lab-1.0-py3-none-any.whl','archive_info':{'hashes':{'sha256':'wrong'}}}}]}))
    with pytest.raises(iv.VerificationError):
        iv.wheel_selection(report, {'ml_lab-1.0-py3-none-any.whl':{'name':'ml-lab','version':'1.0','sha256':'expected','path':Path('/tmp/ml_lab-1.0-py3-none-any.whl')}})


def test_source_report_same_version_changes(tmp_path, monkeypatch):
    root = tmp_path / 'host'; root.mkdir()
    owner = tmp_path / 'ML_Lab'; owner.mkdir()
    (owner / 'pyproject.toml').write_text('[project]\nname="ml-lab"\nversion="1.0"\n')
    source = owner / 'implementation.py'; source.write_text('VALUE=1\n')
    monkeypatch.setenv('PAH_SOURCE_ML_LAB', str(owner))
    doc = {'schema':'pah-offline-source-build@1','component_id':'ml_lab','wheel':'ml_lab-1.0-py3-none-any.whl','sha256':'fixture','source_fingerprint':builds.source_fingerprint(owner),'git_head':None}
    file = tmp_path / 'build.json'; file.write_text(json.dumps(doc))
    selected = {'ml-lab':{'filename':doc['wheel'],'sha256':'fixture'}}
    assert iv.compare_source_reports(root,'ml_lab',selected,False,[file])[1]
    assert not iv.compare_source_reports(root,'ml_lab',selected,True,[file])[1]
    source.write_text('VALUE=2\n')
    assert not iv.compare_source_reports(root,'ml_lab',selected,False,[file])[1]
    doc['sha256'] = 'other'; file.write_text(json.dumps(doc))
    with pytest.raises(iv.VerificationError,match='does not match'):
        iv.compare_source_reports(root,'ml_lab',selected,False,[file])
