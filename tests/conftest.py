"""Host-independent repositories for offline provider/archive fixtures."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def offline_acceptance_root(tmp_path):
    """A normal checkout with real current source/config and no host receipts.

    Production-shaped offline fixtures exercise the unchanged production mode.
    Isolated-mode tests separately use linked worktrees and identity-bound proofs.
    """
    source = Path(__file__).resolve().parents[1]
    root = tmp_path / "offline repository"
    root.mkdir()
    tracked = subprocess.run(["git", "-C", str(source), "ls-files", "-z"],
                             check=True, capture_output=True).stdout.decode("utf-8").split("\0")
    paths = {path for path in tracked if path}
    paths.update(path.relative_to(source).as_posix() for path in (source / "dragon").rglob("*.py"))
    paths.update(path.name for path in source.glob("*.py"))
    for relative in paths:
        original = source / relative
        if not original.is_file():
            continue
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, target)
    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    git("init", "-q", "-b", "codex/offline-acceptance-fixture")
    git("config", "user.name", "Offline acceptance fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("add", ".")
    git("commit", "-qm", "temporary current-source offline fixture")
    return root
