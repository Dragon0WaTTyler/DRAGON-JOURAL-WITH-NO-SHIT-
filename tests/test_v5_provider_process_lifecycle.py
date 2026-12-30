"""Real local process regressions; all CLI boundaries use the fixture stub."""
import ctypes
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from dragon.archive import ArchiveError, LocalAcceptanceArchive, verify_acceptance_bundle
from dragon.browser_windows import process_alive
from dragon.provider_process import (
    CLEANUP_SECONDS, DEADLINE_ENV, OPERATION_TIMEOUT_ENV, OUTER_SAFETY_SECONDS,
    ProviderProcessFailure, ProviderProcessTimeout, WORK_DIRECTORY_ENV, _WindowsTree, run_provider_process,
)
from dragon.provider_research_acceptance import OneShotProviderResearch
from dragon.providers import LocalCommandEditorialProvider, ProviderError
from scripts.codex_editorial_provider import _run_codex
from tests.test_v5_provider_schema_preflight import payload, response, DATE

ROOT = Path(__file__).resolve().parents[1]
STUB = ROOT / "tests/fixtures/provider_lifecycle_stub.py"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows production containment regression")


def _pids(root):
    return [int(path.read_text()) for path in root.glob("*.pid")]


@pytest.fixture
def fixture_cli(tmp_path, monkeypatch):
    processes = tmp_path / "processes"
    processes.mkdir()
    capture = tmp_path / "capture"
    capture.mkdir()
    fixture_response = tmp_path / "fixture-response.json"
    fixture_response.write_text(json.dumps(response(), ensure_ascii=False), encoding="utf-8")
    binary = tmp_path / "stub-cli.cmd"
    binary.write_text(f'@"{sys.executable}" "{STUB}" %*\n', encoding="utf-8")
    for name in (DEADLINE_ENV, OPERATION_TIMEOUT_ENV, WORK_DIRECTORY_ENV,
                 "DRAGON_CODEX_PREPARED_REQUEST_PATH", "DRAGON_CODEX_PREPARED_REQUEST_SHA256"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DRAGON_STUB_DIRECTORY", str(processes))
    monkeypatch.setenv("DRAGON_STUB_RESPONSE_SOURCE", str(fixture_response))
    monkeypatch.setenv("DRAGON_API_KEY", "fake-environment-provider-secret")
    monkeypatch.setenv("DRAGON_CODEX_CAPTURE_DIRECTORY", str(capture))
    monkeypatch.setenv("DRAGON_CODEX_TIMEOUT_SECONDS", "0.8")
    monkeypatch.setenv("DRAGON_CODEX_BINARY", str(binary))
    timed_out = []

    def watchdog():
        # A regression to unbounded pipe draining must fail instead of hanging pytest.
        timed_out.append(True)
        from dragon.browser_windows import _api
        kernel = _api()
        for path in capture.glob("*.process.json"):
            try:
                identity = json.loads(path.read_text())["containment_id"]
                if not identity.startswith("Local\\DRAGON_PROVIDER_"):
                    continue
                job = kernel.OpenJobObjectW(0x8, False, identity)
                if job:
                    try:
                        kernel.TerminateJobObject(job, 9)
                    finally:
                        kernel.CloseHandle(job)
            except (OSError, ValueError, KeyError):
                pass

    timer = threading.Timer(15, watchdog)
    timer.daemon = True
    timer.start()
    try:
        yield binary, processes, capture
    finally:
        timer.cancel()
    survivors = [pid for pid in _pids(processes) if process_alive(pid)]
    # Fail-safe test cleanup only for fixture-owned recorded PIDs. Production uses job handles.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    for pid in _pids(processes):
        handle = kernel.OpenProcess(0x100001, False, pid)
        if handle:
            try:
                if kernel.WaitForSingleObject(handle, 0) == 258:
                    kernel.TerminateProcess(handle, 9)
                    kernel.WaitForSingleObject(handle, 3000)
            finally:
                kernel.CloseHandle(handle)
    assert not survivors, f"fixture processes survived lifecycle cleanup: {survivors}"
    assert not timed_out, "timeout test exceeded the independent 15-second watchdog"


def _assert_dead(processes):
    pids = _pids(processes)
    assert len(pids) >= 3
    assert all(not process_alive(pid) for pid in pids), pids


def test_direct_tree_timeout_and_inherited_handles(fixture_cli):
    _binary, processes, capture = fixture_cli
    started = time.monotonic()
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, str(STUB)], timeout=0.8,
                             diagnostic_directory=capture, diagnostic_prefix="tree")
    assert time.monotonic() - started < 0.8 + CLEANUP_SECONDS + 2
    _assert_dead(processes)
    metadata = caught.value.diagnostics
    assert metadata["tree_terminated"] and metadata["drain_complete"]
    assert set(_pids(processes)) <= set(metadata["owned_process_ids"])
    assert metadata["timeout_detected_at"] <= metadata["termination_started_at"] <= metadata["cleanup_complete_at"]
    for name, marker in (("stdout", "STDOUT_BEFORE_TIMEOUT"), ("stderr", "STDERR_BEFORE_TIMEOUT")):
        assert marker in Path(metadata[f"{name}_path"]).read_text()
        assert metadata[f"{name}_bytes"] > 0


def test_interruption_cleans_owned_process_tree(fixture_cli, monkeypatch):
    _binary, processes, capture = fixture_cli
    sleep = time.sleep
    interrupted = []

    def interrupt_after_descendants_start(seconds):
        if not interrupted and len(_pids(processes)) >= 3:
            interrupted.append(True)
            raise KeyboardInterrupt("offline interruption fixture")
        sleep(seconds)

    monkeypatch.setattr("dragon.provider_process.time.sleep", interrupt_after_descendants_start)
    with pytest.raises(ProviderProcessFailure) as caught:
        run_provider_process([sys.executable, str(STUB)], timeout=2,
                             diagnostic_directory=capture, diagnostic_prefix="interrupted")
    assert interrupted and isinstance(caught.value.__cause__, KeyboardInterrupt)
    assert caught.value.diagnostics["status"] == "FAILED"
    assert caught.value.diagnostics["tree_terminated"] and caught.value.diagnostics["drain_complete"]
    assert not (capture / "research.raw.json").exists()
    _assert_dead(processes)


def test_diagnostic_streams_are_durable_before_process_exit(fixture_cli):
    _binary, processes, capture = fixture_cli
    failures = []

    def invoke():
        try:
            run_provider_process([sys.executable, str(STUB)], timeout=1.5,
                                 diagnostic_directory=capture, diagnostic_prefix="incremental")
        except ProviderProcessTimeout as exc:
            failures.append(exc)

    worker = threading.Thread(target=invoke)
    worker.start()
    deadline = time.monotonic() + 1.0
    try:
        while time.monotonic() < deadline:
            paths = [(capture / f"incremental.{name}.log", marker) for name, marker in
                     (("stdout", "STDOUT_BEFORE_TIMEOUT"), ("stderr", "STDERR_BEFORE_TIMEOUT"))]
            try:
                # A Windows rename can deny a simultaneous open. Sample both
                # streams again within the same deadline, never after exit.
                if all(marker in path.read_text() for path, marker in paths):
                    break
            except FileNotFoundError:
                pass
            except PermissionError as exc:
                if os.name != "nt" or exc.errno != errno.EACCES:
                    raise
            time.sleep(0.02)
        else:
            pytest.fail("Both diagnostic markers must be readable before timeout")
        assert worker.is_alive()
    finally:
        worker.join(timeout=1.5 + CLEANUP_SECONDS + 2)
    assert not worker.is_alive() and len(failures) == 1
    _assert_dead(processes)


@pytest.mark.parametrize("mode,parseable", [("partial", False), ("complete_timeout", True)])
def test_partial_response_is_failure_only(fixture_cli, monkeypatch, tmp_path, mode, parseable):
    _binary, processes, capture = fixture_cli
    source = tmp_path / "response.json"
    monkeypatch.setenv("DRAGON_STUB_MODE", mode)
    monkeypatch.setenv("DRAGON_STUB_RESPONSE", str(source))
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, str(STUB)], timeout=0.8, diagnostic_directory=capture,
                             failure_artifacts={"response": source})
    snapshot = caught.value.diagnostics["response_snapshots"]["response"]
    assert snapshot["existed"] and snapshot["parseable_json"] is parseable
    assert snapshot["purpose"] == "FAILURE_ONLY" and snapshot["validation_status"] == "UNVALIDATED"
    assert Path(snapshot["path"]).is_file()
    assert not (capture / "research.raw.json").exists()
    _assert_dead(processes)
    source.unlink()  # No live process/handle prevents source cleanup.


def test_no_response_is_recorded_without_fabrication(fixture_cli, tmp_path):
    _binary, processes, capture = fixture_cli
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, str(STUB)], timeout=0.8, diagnostic_directory=capture,
                             failure_artifacts={"response": tmp_path / "absent.json"})
    snapshot = caught.value.diagnostics["response_snapshots"]["response"]
    assert snapshot == {"existed": False, "purpose": "FAILURE_ONLY", "validation_status": "UNVALIDATED", "parseable_json": None}
    assert not list(capture.glob("*.failure-only.json"))
    _assert_dead(processes)


def test_inner_timeout_preserves_redacted_diagnostics_and_cleans_temp(fixture_cli, monkeypatch):
    binary, processes, capture = fixture_cli
    monkeypatch.setenv("DRAGON_STUB_MODE", "partial")
    with pytest.raises(ProviderProcessTimeout):
        _run_codex("research", payload(), binary=str(binary))
    error = json.loads((capture / "research.client-error.json").read_text())
    assert error["classification"] == "PROVIDER_CLIENT_EXECUTION_FAILED"
    assert error["cause"] == "PROVIDER_PROCESS_TIMEOUT"
    metadata = error["diagnostics"]
    assert not Path(metadata["cwd"]).exists()
    assert Path(metadata["response_snapshots"]["response"]["path"]).exists()
    text = "\n".join(path.read_text(encoding="utf-8") for path in capture.iterdir() if path.is_file())
    for secret in ("fake-environment-provider-secret", "fake-bearer-provider-secret", "fake-json-provider-secret"):
        assert secret not in text
    assert "[REDACTED]" in text
    assert not (capture / "research.raw.json").exists()
    _assert_dead(processes)


def test_normal_nonzero_preserves_diagnostics_without_raw(fixture_cli, monkeypatch):
    binary, _processes, capture = fixture_cli
    monkeypatch.setenv("DRAGON_STUB_MODE", "nonzero")
    with pytest.raises(RuntimeError, match="exit code 4"):
        _run_codex("research", payload(), binary=str(binary))
    error = json.loads((capture / "research.client-error.json").read_text())
    assert "STDERR_BEFORE_TIMEOUT" in error["detail"]
    assert "STDOUT_BEFORE_TIMEOUT" in error["stdout"]
    assert error["diagnostics"]["failure_code"] is None
    assert not (capture / "research.raw.json").exists()
    assert not Path(error["diagnostics"]["cwd"]).exists()


def test_normal_success_keeps_exact_raw_contract(fixture_cli, monkeypatch):
    binary, _processes, capture = fixture_cli
    monkeypatch.setenv("DRAGON_STUB_MODE", "success")
    assert _run_codex("research", payload(), binary=str(binary)) == response()
    assert (capture / "research.raw.json").read_bytes() == Path(os.environ["DRAGON_STUB_RESPONSE_SOURCE"]).read_bytes()
    assert not list(capture.glob("*.failure-only.json"))
    assert not (capture / "research.client-error.json").exists()


def test_arbitrary_provider_nonzero_does_not_create_raw(fixture_cli, monkeypatch):
    _binary, _processes, capture = fixture_cli
    monkeypatch.setenv("DRAGON_STUB_MODE", "nonzero")
    provider = LocalCommandEditorialProvider((sys.executable, str(STUB)), timeout_seconds=2, capture_directory=capture)
    with pytest.raises(ProviderError) as caught:
        provider._invoke("research", {"fixture": True})
    assert caught.value.diagnostics["timeout_detected_at"] is None
    assert "STDERR_BEFORE_TIMEOUT" in caught.value.detail
    assert not (capture / "research.raw.json").exists()


def test_outer_safety_timeout_preserves_response_and_removes_shared_temp(fixture_cli, tmp_path):
    _binary, processes, capture = fixture_cli
    # A stuck wrapper deliberately ignores the inner deadline; only local fixture code runs.
    wrapper = tmp_path / "codex_editorial_provider.py"
    wrapper.write_text(
        "import os,pathlib,subprocess,sys,time\n"
        "p=pathlib.Path(os.environ['DRAGON_CODEX_WORK_DIRECTORY']);p.mkdir(parents=True)\n"
        "(p/'response.json').write_text('{\"partial\":')\n"
        "print('WRAPPER_STDOUT_BEFORE_TIMEOUT',flush=True)\n"
        "print('WRAPPER_STDERR_BEFORE_TIMEOUT',file=sys.stderr,flush=True)\n"
        f"subprocess.Popen([sys.executable,{str(STUB)!r}])\n"
        "while True:time.sleep(0.1)\n", encoding="utf-8")
    provider = LocalCommandEditorialProvider((sys.executable, str(wrapper)), timeout_seconds=0.5, capture_directory=capture)
    started = time.monotonic()
    with pytest.raises(ProviderError) as caught:
        provider._invoke("research", payload())
    assert time.monotonic() - started < 0.5 + OUTER_SAFETY_SECONDS + CLEANUP_SECONDS + 2
    metadata = caught.value.diagnostics
    assert metadata["failure_code"] == "PROVIDER_PROCESS_TIMEOUT"
    assert metadata["configured_timeout_seconds"] == 0.5 + OUTER_SAFETY_SECONDS
    snapshot = metadata["response_snapshots"]["response"]
    assert snapshot["existed"] and snapshot["validation_status"] == "UNVALIDATED"
    assert not Path(snapshot["source_path"]).parent.exists()
    assert "WRAPPER_STDERR_BEFORE_TIMEOUT" in Path(metadata["stderr_path"]).read_text()
    prepared = json.loads((capture / "research.client-invocation.json").read_text()) if (capture / "research.client-invocation.json").exists() else None
    assert prepared is None  # Stuck fixture did not run the inner adapter.
    assert not (capture / "research.raw.json").exists()
    _assert_dead(processes)


def test_redaction_covers_split_secrets_and_command_arguments(fixture_cli, tmp_path):
    _binary, _processes, capture = fixture_cli
    stub = tmp_path / "split.py"
    stub.write_text("import os,sys,time\ns=os.environ['DRAGON_API_KEY']\n"
                    "sys.stderr.write(s[:8]);sys.stderr.flush();time.sleep(.1)\n"
                    "sys.stderr.write(s[8:]);sys.stderr.flush()\nwhile True:time.sleep(.1)\n")
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, str(stub), "--api-key", "fake-argument-secret"], timeout=0.5,
                             diagnostic_directory=capture)
    metadata = caught.value.diagnostics
    assert metadata["command"][-1] == "[REDACTED]"
    retained = "\n".join(path.read_text() for path in capture.iterdir() if path.is_file())
    assert "fake-environment-provider-secret" not in retained
    assert "fake-argument-secret" not in retained
    assert "[REDACTED]" in retained


def test_unrelated_process_survives_and_job_cleanup_is_idempotent(fixture_cli):
    _binary, processes, capture = fixture_cli
    unrelated = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tree, owned = _WindowsTree(), None
    try:
        with pytest.raises(ProviderProcessTimeout):
            run_provider_process([sys.executable, str(STUB)], timeout=0.8, diagnostic_directory=capture)
        _assert_dead(processes)
        assert unrelated.poll() is None
        owned = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"], creationflags=0x4,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tree.start(owned)
        tree.terminate()
        owned.wait(timeout=3)
        tree.terminate()
        tree.close()
        tree.close()
        tree.terminate()
        assert unrelated.poll() is None
    finally:
        tree.close()
        if owned and owned.poll() is None:
            owned.kill()
            owned.wait(timeout=3)
        unrelated.kill()
        unrelated.wait(timeout=3)


def test_nested_timeout_replay_archive_and_serialization(fixture_cli, monkeypatch, tmp_path):
    _binary, processes, capture = fixture_cli
    monkeypatch.setenv("DRAGON_STUB_MODE", "partial")
    provider = LocalCommandEditorialProvider((sys.executable, str(ROOT / "scripts/codex_editorial_provider.py")),
                                            timeout_seconds=1.5, capture_directory=capture)
    guard = OneShotProviderResearch(provider, capture, "provider-free-timeout-replay", "Africa/Casablanca")
    started = time.monotonic()
    with pytest.raises(ProviderError) as caught:
        guard.research(DATE, payload()["continuity"])
    assert time.monotonic() - started < 1.5 + OUTER_SAFETY_SECONDS + CLEANUP_SECONDS + 2
    _assert_dead(processes)
    assert caught.value.code == "AI_PROVIDER_EXECUTION_FAILED"
    inner = caught.value.diagnostics["client_failure"]
    assert inner["cause"] == "PROVIDER_PROCESS_TIMEOUT"
    assert inner["diagnostics"]["tree_terminated"] and inner["diagnostics"]["drain_complete"]
    assert all(not process_alive(pid) for pid in caught.value.diagnostics["owned_process_ids"])
    assert all(not process_alive(pid) for pid in inner["diagnostics"]["owned_process_ids"])
    assert inner["diagnostics"]["operation_timeout_seconds"] == 1.5
    assert not Path(inner["diagnostics"]["cwd"]).exists()
    invocation = json.loads((capture / "invocation.json").read_text())
    assert invocation["failure_classification"] == "PROVIDER_CLIENT_EXECUTION_FAILED"
    assert invocation["diagnostics"]["client_failure"]["cause"] == "PROVIDER_PROCESS_TIMEOUT"
    assert invocation["raw_response"] is None and guard.calls == 1
    assert not (capture / "research.raw.json").exists()
    run = tmp_path / "replay"
    run.mkdir()
    import shutil
    shutil.copytree(capture, run / "provider-research")
    (run / "state.json").write_text(json.dumps({"run_id": "provider-free-timeout-replay", "run_result": "FAILED"}))
    archive = LocalAcceptanceArchive(root=ROOT, run_dir=run, run_id="provider-free-timeout-replay",
                                    edition_date=DATE, destination=tmp_path / "archive")
    with pytest.raises(ArchiveError):
        archive.finalize(required=["state.json", "provider-research/research.raw.json"], provider_calls=1,
                         run_result="FAILED", incompleteness_reason="INCOMPLETE_PROVIDER_TIMEOUT")
    verification = verify_acceptance_bundle(archive.bundle, require_complete=False)
    assert verification["acceptance_artifact_durability"] == "PASS"
    assert verification["acceptance_bundle_completeness"] == "INCOMPLETE_PROVIDER_TIMEOUT"
    assert (archive.bundle / "artifacts/provider-research/research.client.stderr.log").is_file()
    assert not (archive.bundle / "artifacts/provider-research/research.raw.json").exists()
