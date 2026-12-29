"""Transient readers must not turn a contained timeout into a lost log."""
import pytest

from dragon import provider_process


@pytest.mark.parametrize("locked_attempts", [1, 10])
def test_atomic_diagnostic_replace_under_contention(tmp_path, monkeypatch, locked_attempts):
    path = tmp_path / "stream.log"
    path.write_text("prior")
    replace = provider_process.os.replace
    attempts = []

    def locked(src, dst):
        attempts.append(src)
        assert path.read_text() == "prior"
        if len(attempts) <= locked_attempts:
            error = PermissionError("fixture reader")
            error.winerror = 5
            raise error
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(provider_process.os, "replace", locked)
        if locked_attempts == 1:
            provider_process._write(path, "complete")
            assert len(attempts) == 2
            assert path.read_text() == "complete"
        else:
            with pytest.raises(PermissionError):
                provider_process._write(path, "complete")
            assert len(attempts) == 4
            assert path.read_text() == "prior"
    assert list(tmp_path.iterdir()) == [path]
