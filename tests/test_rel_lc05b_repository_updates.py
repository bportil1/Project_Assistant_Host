"""Real local Git transport tests. No network or package installation."""
from pathlib import Path
import subprocess

import pytest

from pah import repository_updates as updates
from pah.component_versions import ComponentVersionManager, ComponentVersionError
from pah import lifecycle


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, path, content):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    git(repo, "add", "--", path)
    git(repo, "commit", "-m", path)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repositories(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("PAH_LOCAL_ONLY", "1")
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    host = tmp_path / "host"
    host.mkdir()
    remote = tmp_path / "upstream.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-b", "research/main")
    git(seed, "config", "user.name", "Local Test")
    git(seed, "config", "user.email", "local@example.invalid")
    commit(seed, "pyproject.toml", '[project]\nname="pyPIQUE"\n')
    old = commit(seed, ".gitignore", "private/\n*.local\n")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "origin", "research/main")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/research/main")
    repo = tmp_path / "pyPIQUE"
    git(tmp_path, "clone", "--origin", "lab/team", str(remote), str(repo))
    git(repo, "config", "user.name", "Local Test")
    git(repo, "config", "user.email", "local@example.invalid")
    new = commit(seed, "new.txt", "remote change")
    git(seed, "push", "origin", "research/main")
    return host, repo, seed, old, new


def refresh(repositories):
    return updates.refresh_upstream(repositories[0], "pypique")


def plan(repositories):
    return updates.plan_update(repositories[0], "pypique")


def apply(repositories, token):
    return updates.apply_update(repositories[0], "pypique", plan_token=token)


def test_refresh_is_separate_and_apply_exact_cached_target(repositories):
    host, repo, seed, old, new = repositories
    before = git(repo, "show-ref")
    current = plan(repositories)
    assert current["old"] == current["target"] == old
    assert git(repo, "show-ref") == before
    fetch_head = repo / ".git/FETCH_HEAD"
    assert not fetch_head.exists()
    report = refresh(repositories)
    assert report["new"] == new and not report["branch_changed"]
    assert git(repo, "rev-parse", "HEAD") == old
    assert git(repo, "rev-parse", "refs/remotes/lab/team/research/main") == new
    assert not fetch_head.exists()
    reviewed = plan(repositories)
    assert reviewed["target"] == new and reviewed["behind"] == 1
    with pytest.raises(updates.RepositoryUpdateError, match="no longer matches"):
        apply(repositories, current["plan_token"])
    result = apply(repositories, reviewed["plan_token"])
    assert result["changed"] and result["installation_reverification_required"]
    assert not result["package_installation"] and not result["remote_contacted"]
    assert git(repo, "rev-parse", "HEAD") == new
    assert git(repo, "symbolic-ref", "HEAD") == "refs/heads/research/main"
    assert (repo / "new.txt").read_text() == "remote change"
    assert not apply(repositories, plan(repositories)["plan_token"])["changed"]


def test_ignored_file_collision_and_noncolliding_preservation(repositories):
    _, repo, seed, old, _ = repositories
    (repo / "private").mkdir()
    (repo / "private/keep.txt").write_text("local private")
    (repo / "safe.local").write_text("unrelated ignored")
    (seed / "private").mkdir()
    (seed / "private/keep.txt").write_text("remote overwrite")
    git(seed, "add", "-f", "private/keep.txt")
    git(seed, "commit", "-m", "collision")
    git(seed, "push", "origin", "research/main")
    refresh(repositories)
    with pytest.raises(updates.RepositoryUpdateError, match="overlaps ignored"):
        plan(repositories)
    assert (repo / "private/keep.txt").read_text() == "local private"
    assert git(repo, "rev-parse", "HEAD") == old
    (repo / "private/keep.txt").unlink()  # only the disposable test fixture
    apply(repositories, plan(repositories)["plan_token"])
    assert (repo / "safe.local").read_text() == "unrelated ignored"


def test_target_identity_change_rejected(repositories):
    _, repo, seed, old, _ = repositories
    commit(seed, "pyproject.toml", '[project]\nname="not-pypique"\n')
    git(seed, "push", "origin", "research/main")
    refresh(repositories)
    with pytest.raises(updates.RepositoryUpdateError, match="distribution identity"):
        plan(repositories)
    assert git(repo, "rev-parse", "HEAD") == old


def test_target_gitlink_rejected(repositories):
    _, repo, seed, old, new = repositories
    git(seed, "update-index", "--add", "--cacheinfo", f"160000,{new},nested")
    git(seed, "commit", "-m", "nested gitlink")
    git(seed, "push", "origin", "research/main")
    refresh(repositories)
    with pytest.raises(updates.RepositoryUpdateError, match="nested Git links"):
        plan(repositories)
    assert git(repo, "rev-parse", "HEAD") == old


def test_remote_rewind_does_not_replace_tracking_ref(repositories):
    _, repo, seed, old, new = repositories
    refresh(repositories)
    git(seed, "reset", "--hard", old)  # fixture only
    git(seed, "push", "--force", "origin", "research/main")
    with pytest.raises(updates.RepositoryUpdateError, match="rewritten"):
        refresh(repositories)
    assert git(repo, "rev-parse", "refs/remotes/lab/team/research/main") == new
    assert git(repo, "rev-parse", "HEAD") == old


@pytest.mark.parametrize("condition", ["dirty", "detached", "ahead", "in_progress"])
def test_ineligible_worktree_never_mutated(repositories, condition):
    _, repo, _, old, _ = repositories
    if condition == "dirty":
        (repo / "local.txt").write_text("private")
    elif condition == "detached":
        git(repo, "checkout", "--detach", old)
    elif condition == "ahead":
        commit(repo, "local.txt", "local commit")
    else:
        (repo / ".git/MERGE_HEAD").write_text(old + "\n")
    head = git(repo, "rev-parse", "HEAD")
    for op in (refresh, plan):
        with pytest.raises(updates.RepositoryUpdateError, match="update blocked"):
            op(repositories)
    assert git(repo, "rev-parse", "HEAD") == head


def test_network_permission_and_transport_restrictions(repositories, monkeypatch):
    _, repo, _, _, _ = repositories
    git(repo, "remote", "set-url", "lab/team", "https://example.invalid/private.git")
    def fail(*args, **kwargs):
        pytest.fail("Git execution must not occur")
    monkeypatch.setattr(updates, "_execute_git", fail)
    with pytest.raises(updates.RepositoryUpdateError, match="authorization"):
        updates.refresh_upstream(repositories[0], "pypique", allow_network=True)
    monkeypatch.delenv("PAH_LOCAL_ONLY")
    monkeypatch.delenv("PIP_NO_INDEX")
    with pytest.raises(updates.RepositoryUpdateError, match="authorization"):
        refresh(repositories)
    with pytest.raises(updates.RepositoryUpdateError, match="GIT_ALLOW_PROTOCOL"):
        updates.refresh_upstream(repositories[0], "pypique", allow_network=True)
    git(repo, "remote", "set-url", "lab/team", "https://user:secret@example.invalid/private.git")
    with pytest.raises(updates.RepositoryUpdateError, match="credentials") as exc:
        updates.refresh_upstream(repositories[0], "pypique", allow_network=True)
    assert "secret" not in str(exc.value)


def test_hooks_and_inherited_git_env_do_not_execute(repositories, monkeypatch, tmp_path):
    _, repo, _, _, new = repositories
    sentinel = tmp_path / "hook-ran"
    hook = repo / ".git/hooks/post-merge"
    hook.write_text(f"#!/bin/sh\ntouch '{sentinel}'\n")
    hook.chmod(0o755)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "foreign"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "foreign-index"))
    refresh(repositories)
    apply(repositories, plan(repositories)["plan_token"])
    assert not sentinel.exists()
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_INDEX_FILE")
    assert git(repo, "rev-parse", "HEAD") == new


def test_configuration_and_lock_refusals(repositories):
    _, repo, _, _, _ = repositories
    git(repo, "config", "filter.example.smudge", "false")
    with pytest.raises(updates.RepositoryUpdateError, match="filters"):
        plan(repositories)
    git(repo, "config", "--unset", "filter.example.smudge")
    git(repo, "config", "url.file:///somewhere.insteadOf", "https://example.invalid/")
    with pytest.raises(updates.RepositoryUpdateError, match="rewriting"):
        refresh(repositories)
    git(repo, "config", "--unset", "url.file:///somewhere.insteadOf")
    lock = repo / ".git/pah-repository-update.lock"
    lock.mkdir()
    with pytest.raises(updates.RepositoryUpdateError, match="lock"):
        apply(repositories, plan(repositories)["plan_token"])
    assert lock.is_dir()


def test_symbolic_tracking_ref_cannot_update_branch(repositories):
    _, repo, _, old, _ = repositories
    git(repo, "symbolic-ref", "refs/remotes/lab/team/research/main", "refs/heads/research/main")
    with pytest.raises(updates.RepositoryUpdateError, match="Symbolic tracking"):
        refresh(repositories)
    assert git(repo, "rev-parse", "HEAD") == old


def test_manager_requires_review_and_never_installs(repositories):
    host, repo, _, old, new = repositories
    manager = ComponentVersionManager(host)
    with pytest.raises(ComponentVersionError, match="plan token"):
        manager.update(["pypique"])
    with pytest.raises(ComponentVersionError, match="Explicitly select"):
        manager.fetch()
    manager.fetch(["pypique"])
    reviewed = manager.plan_update(["pypique"])["plans"][0]
    assert git(repo, "rev-parse", "HEAD") == old
    report = manager.update(["pypique"], plan_tokens={"pypique": reviewed["plan_token"]})
    assert not report["installs"] and report["compatibility_run"] is None
    assert git(repo, "rev-parse", "HEAD") == new
    with pytest.raises(ComponentVersionError, match="parent-pinned"):
        manager.restore_pinned(["pypique"])
    with pytest.raises(ComponentVersionError, match="parent gitlink"):
        manager.record(["pypique"])


def test_legacy_lifecycle_mutation_refused(repositories):
    host, repo, _, old, _ = repositories
    for kwargs in ({}, {"no_pull": True, "latest_modules": True}, {"latest_shared": True}):
        with pytest.raises(lifecycle.LifecycleError, match="Repository mutation is separate"):
            lifecycle.update(host, **kwargs)
    assert git(repo, "rev-parse", "HEAD") == old


def test_refresh_does_not_publish_if_tracking_ref_moves(repositories, monkeypatch):
    _, repo, _, old, new = repositories
    original = updates._execute_git
    moved = False
    def race(path, *args, **kwargs):
        nonlocal moved
        result = original(path, *args, **kwargs)
        if path == repo and args[0] == "fetch" and not moved:
            git(repo, "update-ref", "refs/remotes/lab/team/research/main", new, old)
            moved = True
        return result
    monkeypatch.setattr(updates, "_execute_git", race)
    with pytest.raises(updates.RepositoryUpdateError, match="changed before tracking publication"):
        refresh(repositories)
    assert moved
    assert git(repo, "rev-parse", "HEAD") == old
    assert git(repo, "rev-parse", "refs/remotes/lab/team/research/main") == new


def test_refresh_refuses_multiple_urls_and_unsafe_relative_paths(repositories):
    _, repo, _, old, _ = repositories
    git(repo, "remote", "set-url", "--add", "lab/team", "https://example.invalid/other")
    with pytest.raises(updates.RepositoryUpdateError, match="Exactly one"):
        refresh(repositories)
    git(repo, "config", "--unset-all", "remote.lab/team.url")
    git(repo, "config", "remote.lab/team.url", "../upstream.git")
    with pytest.raises(updates.RepositoryUpdateError, match="unsupported"):
        refresh(repositories)
    assert git(repo, "rev-parse", "HEAD") == old


def test_ignored_directory_replaced_by_tracked_file_is_refused(repositories):
    _, repo, seed, old, _ = repositories
    (repo / "private").mkdir()
    (repo / "private/data.txt").write_text("keep")
    (seed / "private").write_text("new file")
    git(seed, "add", "-f", "private")
    git(seed, "commit", "-m", "target replaces ignored directory")
    git(seed, "push", "origin", "research/main")
    refresh(repositories)
    with pytest.raises(updates.RepositoryUpdateError, match="overlaps ignored"):
        plan(repositories)
    assert (repo / "private/data.txt").read_text() == "keep"
    assert git(repo, "rev-parse", "HEAD") == old


@pytest.mark.parametrize("key,dirname", [("pah", "host"), ("pah_shared", "PAH_Shared")])
def test_canonical_cli_service_supports_host_and_shared(repositories, key, dirname):
    from pah.components import ECOSYSTEM
    host, _, seed, _, _ = repositories
    target = host.parent / dirname
    distribution = ECOSYSTEM.component(key).package.distribution
    old = commit(seed, "pyproject.toml", f'[project]\nname="{distribution}"\n')
    git(seed, "push", "origin", "research/main")
    git(host.parent, "clone", str(host.parent / "upstream.git"), str(target))
    new = commit(seed, "second.txt", "new owner revision")
    git(seed, "push", "origin", "research/main")
    report = updates.refresh_upstream(host, key)
    assert report["old"] == old and report["new"] == new
    reviewed = updates.plan_update(host, key)
    assert updates.apply_update(host, key, plan_token=reviewed["plan_token"])["changed"]
    assert git(target, "rev-parse", "HEAD") == new


def test_host_cannot_delete_tracked_embedded_module_files(repositories):
    host, _, seed, _, _ = repositories
    commit(seed, "pyproject.toml", '[project]\nname="project-assistant-host"\n')
    old = commit(seed, "modules/old/source.py", "legacy source")
    git(seed, "push", "origin", "research/main")
    git(host.parent, "clone", str(host.parent / "upstream.git"), str(host))
    git(seed, "rm", "modules/old/source.py")
    git(seed, "commit", "-m", "remove legacy module")
    git(seed, "push", "origin", "research/main")
    updates.refresh_upstream(host, "pah")
    with pytest.raises(updates.RepositoryUpdateError, match="tracks embedded"):
        updates.plan_update(host, "pah")
    assert (host / "modules/old/source.py").read_text() == "legacy source"
    assert git(host, "rev-parse", "HEAD") == old
