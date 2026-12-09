from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import warnings
import zipfile

import pytest

from pah.source_acquisition import AcquisitionError, acquire_zip, _publish_new
from pah.source_locations import SourceLocationError, configure_source, config_file, source_path, main


@pytest.fixture
def host(tmp_path):
    host = tmp_path / 'host'
    host.mkdir()
    return host


def archive(tmp_path, entries=None, *, name='source.zip'):
    result = tmp_path / name
    if entries is None:
        entries = [('pyPIQUE-main/pyproject.toml', '[project]\nname="pyPIQUE"\n'),
                   ('pyPIQUE-main/src/example.py', 'raise RuntimeError("must never execute")')]
    with zipfile.ZipFile(result, 'w') as zf, warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        for path, data in entries:
            zf.writestr(path, data)
    return result


def test_wrapped_archive_registered(host, tmp_path):
    target = tmp_path / 'renamed'
    source = archive(tmp_path)
    before = source.read_bytes()
    result = acquire_zip(host, 'pypique', source, target, register=True)
    assert result['schema'] == 'pah-local-acquisition@1'
    assert result['registered'] and not result['installation_verified'] and not result['execution_authorized']
    assert (target / 'src/example.py').is_file()
    assert not (target / '.git').exists()
    assert source_path(host, 'pypique') == target
    assert source.read_bytes() == before
    assert not list(tmp_path.glob('.pah-acquire-*'))


def test_flat_archive_without_registration(host, tmp_path):
    target = tmp_path / 'flat'
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="ML_Lab"\n'), ('data/x', 'value')])
    assert not acquire_zip(host, 'ml_lab', z, target)['registered']
    assert (target / 'data/x').read_text() == 'value'
    assert not config_file(host).exists()


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'C:/escape', 'dir\\escape', 'dir/../escape',
                                  'dir//escape', 'dir/.git/config', 'dir/.GIT', 'dir/con.txt', 'dir/trailing.'])
def test_unsafe_names_fail_before_publication(host, tmp_path, name):
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="pyPIQUE"\n'), (name, 'bad')])
    with pytest.raises(AcquisitionError, match='Unsafe ZIP member'):
        acquire_zip(host, 'pypique', z, tmp_path / 'output', register=True)
    assert not (tmp_path / 'output').exists()
    assert not config_file(host).exists()
    assert not (tmp_path / 'escape').exists()


@pytest.mark.parametrize('names', [('a', 'a/b'), ('a/b', 'a'), ('A/x', 'a/y'), ('a', 'a'), ('X', 'x')])
def test_duplicate_and_path_collisions(host, tmp_path, names):
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="pyPIQUE"\n'), *((n, 'x') for n in names)])
    with pytest.raises(AcquisitionError, match='collision|Duplicate'):
        acquire_zip(host, 'pypique', z, tmp_path / 'output')
    assert not (tmp_path / 'output').exists()


@pytest.mark.parametrize('kind', [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR])
def test_special_members_rejected(host, tmp_path, kind):
    item = zipfile.ZipInfo('unsafe')
    item.create_system = 3
    item.external_attr = (kind | 0o777) << 16
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="pyPIQUE"\n'), (item, '../outside')])
    with pytest.raises(AcquisitionError, match='member type'):
        acquire_zip(host, 'pypique', z, tmp_path / 'output')


def test_executable_script_retains_execute_bit(host, tmp_path):
    script = zipfile.ZipInfo('setup.sh')
    script.create_system = 3
    script.external_attr = (stat.S_IFREG | 0o4755) << 16
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="pyPIQUE"\n'), (script, 'exit 1')])
    target = tmp_path / 'output'
    acquire_zip(host, 'pypique', z, target)
    assert stat.S_IMODE((target / 'setup.sh').stat().st_mode) == 0o755


@pytest.mark.parametrize('entries', [[('one/pyproject.toml', '[project]\nname="pyPIQUE"\n'), ('two/file', 'x')],
                                     [('pyproject.toml', '[project]\nname="other"\n')],
                                     [('pyproject.toml', '[project\nname="pyPIQUE"\n')], []])
def test_invalid_identity_or_layout_preserves_configuration(host, tmp_path, entries):
    existing = tmp_path / 'existing'
    existing.mkdir()
    (existing / 'pyproject.toml').write_text('[project]\nname="pyPIQUE"\n')
    configure_source(host, 'pypique', str(existing))
    before = config_file(host).read_bytes()
    with pytest.raises(SourceLocationError):
        acquire_zip(host, 'pypique', archive(tmp_path, entries), tmp_path / 'output', register=True)
    assert config_file(host).read_bytes() == before
    assert not (tmp_path / 'output').exists()
    assert not list(tmp_path.glob('.pah-acquire-*'))


def test_corrupt_crc_leaves_no_source(host, tmp_path):
    z = archive(tmp_path, [('pyproject.toml', '[project]\nname="pyPIQUE"\n'), ('data', 'unique-checksum-data')])
    z.write_bytes(z.read_bytes().replace(b'unique-checksum-data', b'unique-checksum-datX', 1))
    with pytest.raises(AcquisitionError, match='CRC'):
        acquire_zip(host, 'pypique', z, tmp_path / 'output')
    assert not (tmp_path / 'output').exists()
    assert not list(tmp_path.glob('.pah-acquire-*'))


def test_existing_and_dangling_destinations_never_replaced(host, tmp_path):
    z = archive(tmp_path)
    existing = tmp_path / 'existing'
    existing.mkdir()
    (existing / 'keep').write_text('original')
    dangling = tmp_path / 'dangling'
    dangling.symlink_to(tmp_path / 'missing')
    for target in (existing, dangling):
        with pytest.raises(AcquisitionError, match='already exists'):
            acquire_zip(host, 'pypique', z, target)
    assert (existing / 'keep').read_text() == 'original' and dangling.is_symlink()


def test_host_embedded_and_nested_destinations_rejected(host, tmp_path):
    z = archive(tmp_path)
    modules = tmp_path / 'modules'
    modules.mkdir()
    nested = tmp_path / 'nested'
    nested.mkdir()
    subprocess.run(['git', 'init', str(nested)], check=True, capture_output=True)
    for target in (host / 'output', modules / 'output', nested / 'output'):
        with pytest.raises(AcquisitionError):
            acquire_zip(host, 'pypique', z, target)
        assert not target.exists()


def test_registration_uses_canonical_classifier(host, tmp_path):
    source = tmp_path / 'legacy'
    source.mkdir()
    (source / 'setup.py').write_text('raise RuntimeError("must never execute")')
    with pytest.raises(SourceLocationError, match='Static project.name'):
        configure_source(host, 'pypique', str(source))
    (source / 'pyproject.toml').write_text('[project]\nname="pyPIQUE"\n')
    (source / '.git').mkdir()
    with pytest.raises(SourceLocationError, match='Git marker'):
        configure_source(host, 'pypique', str(source))
    assert not config_file(host).exists()


def test_registration_override_rejected_before_extraction(host, tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(tmp_path / 'other'))
    with pytest.raises(AcquisitionError, match='Environment override'):
        acquire_zip(host, 'pypique', archive(tmp_path), tmp_path / 'output', register=True)
    assert not (tmp_path / 'output').exists()


def test_registration_failure_retains_validated_source(host, tmp_path, monkeypatch):
    import pah.source_acquisition as acq
    def fail(*args):
        raise OSError('fixture config write failed')
    monkeypatch.setattr(acq, 'configure_source', fail)
    target = tmp_path / 'output'
    with pytest.raises(AcquisitionError, match='source retained'):
        acquire_zip(host, 'pypique', archive(tmp_path), target, register=True)
    assert (target / 'pyproject.toml').is_file()
    assert not config_file(host).exists()


def test_atomic_no_replace_even_empty_target(tmp_path):
    source = tmp_path / 'staged'
    source.mkdir()
    (source / 'keep').write_text('staged')
    destination = tmp_path / 'created-concurrently'
    destination.mkdir()
    with pytest.raises((AcquisitionError, OSError)):
        _publish_new(source, destination)
    assert (source / 'keep').exists() and not list(destination.iterdir())


def test_cli_acquire_and_error(host, tmp_path, capsys):
    z = archive(tmp_path)
    target = tmp_path / 'output'
    args = ['--root', str(host), 'acquire-zip', 'pypique', str(z), '--destination', str(target), '--register']
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)['registered']
    # Actual module invocation must also report the typed error without traceback.
    proc = subprocess.run([sys.executable, '-m', 'pah.source_locations', *args], capture_output=True, text=True)
    assert proc.returncode == 2 and 'already exists' in proc.stderr and 'Traceback' not in proc.stderr


def test_symlink_to_host_and_modules_parent_rejected(host, tmp_path):
    modules = tmp_path / 'modules'
    modules.mkdir()
    for source in (host, modules):
        alias = tmp_path / (source.name + '-alias')
        alias.symlink_to(source, target_is_directory=True)
        with pytest.raises(AcquisitionError, match='outside PAH'):
            acquire_zip(host, 'pypique', archive(tmp_path), alias / 'output')
        assert not (source / 'output').exists()


def test_invalid_saved_configuration_prevents_registered_extraction(host, tmp_path):
    config = config_file(host)
    config.parent.mkdir()
    config.write_text('not JSON')
    with pytest.raises(SourceLocationError, match='Invalid PAH source-location config'):
        acquire_zip(host, 'pypique', archive(tmp_path), tmp_path / 'output', register=True)
    assert config.read_text() == 'not JSON'
    assert not (tmp_path / 'output').exists()
