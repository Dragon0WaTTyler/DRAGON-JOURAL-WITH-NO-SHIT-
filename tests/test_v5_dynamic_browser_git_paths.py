from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from dragon.dynamic_browser import git_repository_paths, local_browser_directory
from dragon.discovery import DiscoveryError
from dragon_browser_readiness import _require_capture_path


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    git(path, "config", "user.name", "Readiness tests")
    git(path, "config", "user.email", "readiness-tests@example.invalid")
    (path / "README.md").write_text("readiness path fixture\n", encoding="utf-8")
    git(path, "add", "README.md")
    git(path, "commit", "-m", "initialize readiness path fixture")
    return path.resolve()


def assert_capture_contract(root: Path, outside: Path) -> Path:
    directory = local_browser_directory(root)
    common_dir = git_repository_paths(root)[2]
    valid = directory / "attempts" / "capture-1"
    valid.mkdir(parents=True)
    assert _require_capture_path(directory, valid) == valid.resolve()
    assert directory == common_dir / "dragon" / "dynamic-browser"
    assert directory / "readiness.json" == common_dir / "dragon" / "dynamic-browser" / "readiness.json"
    assert directory / "history" == common_dir / "dragon" / "dynamic-browser" / "history"
    with pytest.raises(DiscoveryError, match="Probe outside the local adapter capture tree"):
        _require_capture_path(directory, outside)
    return directory


def test_normal_checkout_uses_shared_git_directory_and_rejects_outside(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "normal repository with spaces")
    root, git_dir, common_dir = git_repository_paths(repo)
    assert root == repo
    assert git_dir == repo / ".git"
    assert common_dir == git_dir
    outside = tmp_path / "external capture"
    outside.mkdir()
    assert_capture_contract(repo, outside)


def test_linked_worktree_uses_shared_git_directory_and_rejects_outside(tmp_path: Path) -> None:
    primary = init_repo(tmp_path / "primary repository with spaces")
    linked = tmp_path / "linked worktree with spaces"
    git(primary, "worktree", "add", "-b", "readiness-linked-test", str(linked), "HEAD")
    linked = linked.resolve()

    primary_root, primary_git_dir, primary_common = git_repository_paths(primary)
    linked_root, linked_git_dir, linked_common = git_repository_paths(linked)
    assert primary_root == primary
    assert linked_root == linked
    assert primary_git_dir == primary / ".git"
    assert linked_git_dir != primary_git_dir
    assert linked_git_dir.parent == primary_git_dir / "worktrees"
    assert primary_common == primary_git_dir
    assert linked_common == primary_common
    assert local_browser_directory(primary) == local_browser_directory(linked)

    gitfile = linked / ".git"
    assert gitfile.is_file()
    assert Path(git(linked, "rev-parse", "--git-dir")).resolve() == linked_git_dir

    outside = tmp_path / "external capture"
    outside.mkdir()
    assert_capture_contract(linked, outside)


def test_relative_root_and_windows_case_normalization(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = init_repo(tmp_path / "repository with spaces")
    monkeypatch.chdir(repo.parent)
    relative_root = Path(repo.name)
    assert git_repository_paths(relative_root)[0] == repo
    assert local_browser_directory(relative_root) == repo / ".git" / "dragon" / "dynamic-browser"

    if os.name == "nt":
        changed_case = Path(str(repo).swapcase())
        assert git_repository_paths(changed_case)[0] == repo
        assert local_browser_directory(changed_case) == local_browser_directory(repo)
