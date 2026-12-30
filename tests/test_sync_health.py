"""Publication stays manual even with a green, commit-specific receipt."""
from copy import deepcopy
from pathlib import Path
import pytest
from scripts.sync_health import gate


def check(**changes):
    receipt = dict(branch="codex/test", sha="b"*40, base="a"*40,
                   paths=["dragon/example.py"], regression="PASS", authorization="PASS",
                   privacy_review="PASS", secret_scan="PASS")
    receipt.update(changes)
    before = deepcopy(receipt)
    result = gate(receipt, "a"*40, "b"*40, "codex/test", set(receipt["paths"]), "")
    assert receipt == before
    return result


def test_bound_review():
    assert not check()
    assert "UNVERIFIED_HEAD" in check(sha="c"*40)
    assert "BASE_CHANGED_OR_EMPTY" in check(base="c"*40)
    assert "UNVERIFIED_HEAD" in check(branch="main")
    assert "ALLOWLIST_MISMATCH" in check(paths=[])


@pytest.mark.parametrize("field", ["regression", "authorization", "privacy_review", "secret_scan"])
@pytest.mark.parametrize("status", [None, "FAIL", "SKIP"])
def test_missing_or_failed_gate(field, status):
    assert field.upper() in check(**{field: status})


@pytest.mark.parametrize("path", [
    "docs/evidence/data.json", "tests/fixtures/file.body", "transfer.zip",
    ".env.local", "daily-runs/report.txt", "a/cookies/session", "a/session.har",
    "tests/fixtures/reply.response.json", "vault/key.pem", "editions/file.md",
])
def test_private_path_even_if_reviewed(path):
    assert "RESTRICTED_PATH" in check(paths=[path])


def test_history_retains_deleted_private_path(tmp_path, monkeypatch):
    from scripts.sync_health import git
    monkeypatch.chdir(tmp_path)
    git("init", "-q", "-b", "codex/test")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("commit", "-qm", "empty", "--allow-empty")
    base = git("rev-parse", "HEAD")
    Path("capture.body").write_text("fixture")
    git("add", "capture.body")
    git("commit", "-qm", "capture")
    git("rm", "--cached", "capture.body")
    git("commit", "-qm", "removed")
    paths = git("log", "--format=", "--name-only", "--no-renames", "-m", "-z",
                base + "..HEAD").split("\0")
    assert "capture.body" in paths
    assert "RESTRICTED_PATH" in check(paths=paths)


def test_remote_update_requires_exact_reviewed_fast_forward(monkeypatch):
    from scripts import sync_health as sync
    base, prior, head = (letter * 40 for letter in "abc")
    main = base + "\trefs/heads/main"
    live = main + "\n" + prior + "\trefs/heads/codex/test"
    monkeypatch.setattr(sync, "counts", lambda a, b: [0, 1])
    assert sync.remote_matches(main, base, "codex/test", None, head)
    assert sync.remote_matches(live, base, "codex/test", prior, head)
    assert not sync.remote_matches(live, base, "codex/test", None, head)
    assert not sync.remote_matches(main, base, "codex/test", prior, head)
    for changed in (base, prior):
        assert not sync.remote_matches(live.replace(changed, "d"*40), base, "codex/test", prior, head)
    monkeypatch.setattr(sync, "counts", lambda a, b: [int(a == prior), 1])
    assert not sync.remote_matches(live, base, "codex/test", prior, head)
