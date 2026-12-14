from pathlib import Path
import subprocess
import pytest

from pah import source_clone as git_source
from pah import lifecycle
from pah.source_locations import config_file, main, SourceLocationError
from test_setup_force_download import _sources_except, _local_source_remote


@pytest.fixture
def host(tmp_path, monkeypatch):
    for key in ("PAH_CLONE_URL_PAH_SHARED", "PAH_CLONE_BRANCH_PAH_SHARED", "PAH_SHARED_SOURCE", "PAH_SOURCE_PAH_SHARED"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PAH_LOCAL_ONLY", "1")
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    return _sources_except(tmp_path, "pah_shared")


def test_plan_is_read_only_and_does_not_infer_remote(host, monkeypatch):
    with pytest.raises(git_source.CloneError, match="no explicit remote"):
        git_source.plan_clone(host, "pah_shared")
    plan = git_source.plan_clone(host, "pah_shared", remote="https://example.invalid/shared.git")
    assert plan["network_required"] and not plan["execution_authorized"]
    assert plan["requested_branch_or_tag"] is None
    assert not Path(plan["destination"]).exists() and not config_file(host).exists()


@pytest.mark.parametrize("remote", ["ext::evil", "git://example.invalid/repo", "http://example.invalid/repo", "https://secret@example.invalid/repo", "ssh://user:password@example.invalid/repo", "file://remote/repo", "-evil", "https://example.invalid/repo?token=x", "relative/path", "https://-bad/repo"])
def test_unsupported_remote_rejected(host, remote):
    with pytest.raises(git_source.CloneError):
        git_source.plan_clone(host, "pah_shared", remote=remote)


def test_offline_blocks_even_authorized_network(host):
    with pytest.raises(git_source.CloneError, match="local-only"):
        git_source.acquire_git(host, "pah_shared", remote="https://example.invalid/repo", allow_network=True)


def test_network_requires_permission_and_respects_transport_restriction(host, monkeypatch):
    monkeypatch.delenv("PAH_LOCAL_ONLY")
    monkeypatch.delenv("PIP_NO_INDEX")
    with pytest.raises(git_source.CloneError, match="disabled"):
        git_source.acquire_git(host, "pah_shared", remote="https://example.invalid/repo")
    with pytest.raises(git_source.CloneError, match="GIT_ALLOW_PROTOCOL"):
        git_source.acquire_git(host, "pah_shared", remote="https://example.invalid/repo", allow_network=True)


def test_local_clone_offline_with_registration_and_revision(host):
    seed = _local_source_remote(host.parent, "pah_shared")
    target = host.parent / "custom clone"
    result = git_source.acquire_git(host, "pah_shared", remote=seed.as_uri(), destination=target, register=True)
    assert result["registered"] and result["transport"] == "file"
    assert result["observed_commit"] == subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=seed, text=True).strip()
    assert target.is_dir() and config_file(host).is_file()
    assert not result["installation_verified"]


def test_wrong_identity_never_published(host):
    seed = _local_source_remote(host.parent, "pypique")
    with pytest.raises(SourceLocationError, match="not expected"):
        git_source.acquire_git(host, "pah_shared", remote=str(seed))
    assert not (host.parent / "PAH_Shared").exists()
    assert not list(host.parent.glob(".pah-clone-*"))


def test_revision_failure_does_not_publish(host):
    seed = _local_source_remote(host.parent, "pah_shared")
    with pytest.raises(git_source.CloneError, match="Git clone failed"):
        git_source.acquire_git(host, "pah_shared", remote=str(seed), branch="missing-branch")
    assert not (host.parent / "PAH_Shared").exists()


def test_concurrent_destination_protected(host, monkeypatch):
    seed = _local_source_remote(host.parent, "pah_shared")
    target = host.parent / "PAH_Shared"
    original = git_source._publish_new
    def race(stage, destination):
        destination.mkdir()
        (destination / "keep").write_text("unchanged")
        original(stage, destination)
    monkeypatch.setattr(git_source, "_publish_new", race)
    with pytest.raises(git_source.CloneError, match="will not overwrite"):
        git_source.acquire_git(host, "pah_shared", remote=str(seed))
    assert (target / "keep").read_text() == "unchanged"


def test_inherited_git_config_cannot_redirect_local_clone(host, monkeypatch):
    seed = _local_source_remote(host.parent, "pah_shared")
    monkeypatch.setenv("GIT_DIR", str(host / "nonexistent"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "url.https://example.invalid/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(seed))
    result = git_source.acquire_git(host, "pah_shared", remote=str(seed))
    assert result["acquired"]


def test_dry_run_setup_never_enters_installer(host, monkeypatch):
    monkeypatch.setenv("PAH_CLONE_DRY_RUN", "1")
    monkeypatch.setenv("PAH_CLONE_URL_PAH_SHARED", "https://example.invalid/repo")
    def unexpected(*a, **kw):
        pytest.fail("setup must not continue after a dry-run")
    monkeypatch.setattr(lifecycle, "ensure_venv", unexpected)
    assert lifecycle.setup(host, clone_missing=True) == 0


def test_cli_preview_and_local_acquisition(host, capsys):
    seed = _local_source_remote(host.parent, "pah_shared")
    common = ["--root", str(host)]
    assert main(common + ["plan-clone", "pah_shared", "--remote", str(seed)]) == 0
    assert '"execution_authorized": false' in capsys.readouterr().out
    assert main(common + ["acquire-git", "pah_shared", "--remote", str(seed)]) == 0
    assert '"acquired": true' in capsys.readouterr().out


def test_requested_branch_and_no_recursive_submodules(host):
    seed = _local_source_remote(host.parent, "pah_shared")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=seed, text=True).strip()
    subprocess.run(["git", "checkout", "-qb", "selected"], cwd=seed, check=True)
    (seed / ".gitmodules").write_text('[submodule "external"]\n\tpath = external\n\turl = https://example.invalid/submodule.git\n')
    subprocess.run(["git", "add", ".gitmodules"], cwd=seed, check=True)
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"160000,{commit},external"], cwd=seed, check=True)
    subprocess.run(["git", "commit", "-qm", "submodule reference"], cwd=seed, check=True)
    selected = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=seed, text=True).strip()
    subprocess.run(["git", "checkout", "-q", "main"], cwd=seed, check=True)
    result = git_source.acquire_git(host, "pah_shared", remote=str(seed), branch="selected")
    target = Path(result["destination"])
    assert result["observed_commit"] == selected
    assert not (target / "external" / ".git").exists()


def test_authorized_network_failure_is_reported_without_credentials(host, monkeypatch):
    # The clone itself is mocked; never contact the reserved domain.
    monkeypatch.delenv("PAH_LOCAL_ONLY")
    monkeypatch.delenv("PIP_NO_INDEX")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "https")
    from pah.external_policy import configure_policy
    configure_policy(host, allow_external=True, expected_revision="unconfigured", acknowledge_risk=True)
    original = subprocess.run
    calls = []
    def run(command, *args, **kwargs):
        if "clone" in command:
            calls.append(command)
            assert kwargs["env"]["GIT_ALLOW_PROTOCOL"] == "https"
            assert "--no-recurse-submodules" in command
            return subprocess.CompletedProcess(command, 128, "", "Authentication failed: sensitive detail")
        return original(command, *args, **kwargs)
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(git_source.CloneError, match="authentication/access denied") as exc:
        git_source.acquire_git(host, "pah_shared", remote="https://example.invalid/repo", allow_network=True)
    assert "sensitive detail" not in str(exc.value)
    assert len(calls) == 1 and not (host.parent / "PAH_Shared").exists()
