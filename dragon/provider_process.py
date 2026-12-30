"""Contained provider subprocesses with bounded cleanup and durable diagnostics.

No model policy lives here. Windows children start suspended, enter a kill-on-close
job, then resume. Diagnostic files are redacted and never successful provider output.
"""
from __future__ import annotations

import codecs
import ctypes
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import time
from uuid import uuid4

from dragon.redaction import SENSITIVE_KEY, redact, redact_text
from dragon.state import atomic_write_json

CLEANUP_SECONDS = 3.0
WRAPPER_FINALIZATION_SECONDS = 2.0
OUTER_SAFETY_SECONDS = CLEANUP_SECONDS + WRAPPER_FINALIZATION_SECONDS
DEADLINE_ENV = "DRAGON_PROVIDER_DEADLINE_MONOTONIC"
OPERATION_TIMEOUT_ENV = "DRAGON_PROVIDER_OPERATION_TIMEOUT_SECONDS"
WORK_DIRECTORY_ENV = "DRAGON_CODEX_WORK_DIRECTORY"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        # A Windows reader can briefly deny replacement of the previous
        # snapshot. Keep the flushed file intact and bound the wait to 70 ms.
        for attempt in range(4):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 3:
                    raise
                time.sleep(0.01 * 2**attempt)
    finally:
        temporary.unlink(missing_ok=True)


class DiagnosticRedactor:
    """Existing policy plus structured fields and known sensitive env values."""

    def __init__(self, environment):
        self.secrets = sorted({value for key, value in environment.items()
                               if SENSITIVE_KEY.search(key) and len(value) >= 4}, key=len, reverse=True)

    def text(self, value):
        value = redact_text(value)
        # Handle complete or truncated JSON/config string fields without requiring JSON parsing.
        value = re.sub(r'(?i)(["\'](?:[^"\']*(?:password|token|secret|api[_-]?key|credential|cookie|authorization)[^"\']*)["\']\s*:\s*)["\'][^"\'\r\n]*(?:["\']|$)',
                       lambda match: match[1] + '"[REDACTED]"', value)
        for secret in self.secrets:
            value = value.replace(secret, "[REDACTED]")
            # Do not expose a known secret split at the current capture boundary.
            for length in range(min(len(secret) - 1, len(value)), 0, -1):
                if value.endswith(secret[:length]):
                    value = value[:-length] + "[REDACTED]"
                    break
        return value

    def command(self, command):
        result, hide = [], False
        for part in command:
            if hide:
                result.append("[REDACTED]")
                hide = False
            elif part.startswith("-") and SENSITIVE_KEY.search(part):
                name, separator, _value = part.partition("=")
                result.append(name + "=[REDACTED]" if separator else part)
                hide = not separator
            else:
                result.append(self.text(part))
        return result


class ProviderProcessTimeout(subprocess.TimeoutExpired):
    code = "PROVIDER_PROCESS_TIMEOUT"

    def __init__(self, command, timeout, diagnostics, stdout="", stderr=""):
        super().__init__(command, timeout, output=stdout, stderr=stderr)
        self.diagnostics = diagnostics

    def __str__(self):
        return f"{self.code}: operation timed out after {self.timeout} seconds; diagnostics={self.diagnostics.get('metadata_path')}"


class ProviderProcessFailure(OSError):
    def __init__(self, code, diagnostics):
        super().__init__(code)
        self.code, self.diagnostics = code, diagnostics


class _WindowsTree:
    def __init__(self):
        from dragon.browser_windows import WindowsJob, ExtendedLimits, _api, _check
        self.job = WindowsJob.__new__(WindowsJob)
        self.job.api = _api()
        self.job.name = "Local\\DRAGON_PROVIDER_" + uuid4().hex
        self.job.closed = False
        self.job.handle = _check(self.job.api.CreateJobObjectW(None, self.job.name))
        try:
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE; no breakaway/resource-policy changes.
            _check(self.job.api.SetInformationJobObject(self.job.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except BaseException:
            self.close()
            raise
        self.terminated = False

    @property
    def identity(self):
        return self.job.name

    def start(self, process):
        self.job.assign(process)
        self.job.resume(process.pid)

    def members(self):
        from ctypes import wintypes
        size = 4096
        while size <= 1048576:
            buffer = ctypes.create_string_buffer(size)
            if self.job.api.QueryInformationJobObject(self.job.handle, 3, buffer, size, None):
                count = ctypes.cast(ctypes.addressof(buffer) + 4, ctypes.POINTER(wintypes.DWORD))[0]
                values = (ctypes.c_size_t * count).from_address(ctypes.addressof(buffer) + 8)
                return list(values)
            if ctypes.get_last_error() != 234:
                raise ctypes.WinError(ctypes.get_last_error())
            size *= 2
        raise OSError("PROVIDER_JOB_PROCESS_INVENTORY_TOO_LARGE")

    def terminate(self):
        if not self.terminated and not self.job.closed:
            from dragon.browser_windows import _check
            _check(self.job.api.TerminateJobObject(self.job.handle, 1))
            self.terminated = True

    def empty(self):
        return self.job.accounting()["active_processes"] == 0

    def close(self):
        self.job.close()


class _PosixTree:
    def __init__(self):
        self.pid, self.terminated = None, False
        self.process = None

    @property
    def identity(self):
        return f"process-group:{self.pid}"

    def start(self, process):
        self.pid = process.pid
        self.process = process

    def members(self):
        return [self.pid] if self.pid else []

    def terminate(self):
        if self.pid and not self.terminated:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.terminated = True

    def empty(self):
        if self.process is None:
            return True
        # Reap an exited leader before probing for surviving group members.
        self.process.poll()
        try:
            os.killpg(self.pid, 0)
        except ProcessLookupError:
            return True
        return False

    def close(self):
        pass


def _failure_snapshots(paths, directory, prefix, sanitizer):
    snapshots = {}
    for name, source in (paths or {}).items():
        source = Path(source)
        entry = {"existed": source.is_file(), "purpose": "FAILURE_ONLY", "validation_status": "UNVALIDATED"}
        if entry["existed"]:
            entry["source_path"] = sanitizer.text(str(source.resolve()))
            data = source.read_bytes()
            text = data.decode("utf-8", errors="replace")
            try:
                value = json.loads(text)
                text = json.dumps(redact(value), ensure_ascii=False, indent=2)
                entry["parseable_json"] = True
            except (ValueError, TypeError):
                entry["parseable_json"] = False
            destination = directory / f"{prefix}.{name}.failure-only.json"
            _write(destination, sanitizer.text(text))
            entry.update(path=str(destination), original_bytes=len(data), original_sha256=hashlib.sha256(data).hexdigest())
        else:
            entry["parseable_json"] = None
        snapshots[name] = entry
    return snapshots


def run_provider_process(command, *, input="", timeout, capture_output=True, text=True,
                         encoding="utf-8", cwd=None, env=None, diagnostic_directory=None,
                         diagnostic_prefix="provider", failure_artifacts=None,
                         operation_timeout=None, expires_at=None):
    """subprocess.run-compatible success result; never use communicate or unbounded wait.

    Execution stops at timeout; kill/reap/readers share one additional 3-second
    cleanup deadline. Windows containment is assigned before any child code runs.
    """
    if not capture_output or not text:
        raise ValueError("provider lifecycle requires captured UTF-8 text")
    environment = dict(os.environ if env is None else env)
    sanitizer = DiagnosticRedactor(environment)
    command = [str(part) for part in command]
    timeout = max(0.0, float(timeout))
    if expires_at is not None:
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("absolute expiration requires an aware timestamp")
        timeout = min(timeout, max(0.0, (expires_at - datetime.now(timezone.utc)).total_seconds() - CLEANUP_SECONDS - 2))
        if timeout <= 0:
            raise ValueError("absolute execution window expired before process start")
    started = time.monotonic()
    deadline = started + timeout
    directory = Path(diagnostic_directory) if diagnostic_directory else Path(tempfile.mkdtemp(prefix="dragon-provider-diagnostics-"))
    directory.mkdir(parents=True, exist_ok=True)
    stdout_path, stderr_path = (directory / f"{diagnostic_prefix}.{name}.log" for name in ("stdout", "stderr"))
    metadata_path = directory / f"{diagnostic_prefix}.process.json"
    metadata = {"purpose": "DIAGNOSTIC_ONLY", "status": "STARTING", "started_at": _now(),
                "configured_timeout_seconds": timeout, "operation_timeout_seconds": operation_timeout or timeout,
                "deadline_at": (datetime.now(timezone.utc) + timedelta(seconds=timeout)).isoformat(),
                "deadline_monotonic": deadline, "cleanup_envelope_seconds": CLEANUP_SECONDS,
                "command": sanitizer.command(command), "cwd": str(Path(cwd or os.getcwd()).resolve()),
                "stdout_path": str(stdout_path), "stderr_path": str(stderr_path), "metadata_path": str(metadata_path),
                "graceful_termination_supported": False, "grace_seconds": 0,
                "timeout_detected_at": None, "termination_started_at": None, "force_kill_at": None,
                "cleanup_complete_at": None, "failure_code": None, "response_snapshots": {}}
    _write(stdout_path, "")
    _write(stderr_path, "")
    atomic_write_json(metadata_path, metadata)
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    reader_errors, threads = [], []
    process, tree = None, None
    observed = set()
    cleanup_deadline = None
    failure = None

    def capture(stream, name, path):
        decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
        decoded = ""
        try:
            while True:
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    break
                buffers[name].extend(chunk)
                decoded += decoder.decode(chunk)
                _write(path, sanitizer.text(decoded))
            decoded += decoder.decode(b"", final=True)
            _write(path, sanitizer.text(decoded))
        except (OSError, ValueError) as exc:
            reader_errors.append(sanitizer.text(str(exc)))
        finally:
            stream.close()

    def send():
        try:
            data = input.encode(encoding)
            offset = 0
            while offset < len(data):
                offset += process.stdin.write(data[offset:])
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            process.stdin.close()

    try:
        tree = _WindowsTree() if os.name == "nt" else _PosixTree()
        options = {"creationflags": 0x4} if os.name == "nt" else {"start_new_session": True}
        if expires_at is not None and (time.monotonic() >= deadline or
                (expires_at - datetime.now(timezone.utc)).total_seconds() <= CLEANUP_SECONDS + 2):
            raise ValueError("absolute execution window expired before process start")
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   bufsize=0, cwd=cwd, env=environment, **options)
        metadata.update(pid=process.pid, containment_id=tree.identity)
        # Assignment/resume failures are fail-closed; no process can run uncontained.
        tree.start(process)
        metadata.update(containment_id=tree.identity, status="RUNNING")
        atomic_write_json(metadata_path, metadata)
        for name, stream, path in (("stdout", process.stdout, stdout_path), ("stderr", process.stderr, stderr_path)):
            thread = threading.Thread(target=capture, args=(stream, name, path), daemon=True)
            threads.append(thread)
            thread.start()
        writer = threading.Thread(target=send, daemon=True)
        threads.append(writer)
        writer.start()
        while process.poll() is None:
            observed.update(tree.members())
            remaining = deadline - time.monotonic()
            if expires_at is not None:
                remaining = min(remaining, (expires_at - datetime.now(timezone.utc)).total_seconds() - CLEANUP_SECONDS - 2)
            if remaining <= 0:
                metadata.update(timeout_detected_at=_now(), failure_code="PROVIDER_PROCESS_TIMEOUT")
                break
            time.sleep(min(0.02, remaining))
    except BaseException as exc:
        failure = exc
        metadata["failure_code"] = "PROVIDER_PROCESS_START_FAILED"
    finally:
        cleanup_deadline = time.monotonic() + CLEANUP_SECONDS
        try:
            if tree is not None:
                observed.update(tree.members())
                metadata["termination_started_at"] = _now()
                if not tree.empty():
                    metadata["force_kill_at"] = _now()
                tree.terminate()  # Job termination is forceful; no unsupported graceful claim.
                while not tree.empty() and time.monotonic() < cleanup_deadline:
                    time.sleep(0.01)
                metadata["tree_terminated"] = tree.empty()
            if process is not None:
                if process.poll() is None:
                    process.kill()  # Suspended assignment-failure safety; never the primary tree mechanism.
                try:
                    process.wait(timeout=max(0.0, cleanup_deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    metadata["tree_terminated"] = False
                metadata["exit_status"] = process.poll()
            for thread in threads:
                thread.join(timeout=max(0.0, cleanup_deadline - time.monotonic()))
            if process is not None:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            metadata["drain_complete"] = not any(thread.is_alive() for thread in threads)
            metadata["owned_process_ids"] = sorted(observed)
            if not metadata.get("tree_terminated", process is None) or not metadata["drain_complete"] or reader_errors:
                metadata["failure_code"] = "PROVIDER_PROCESS_CLEANUP_FAILED"
        except Exception as exc:
            metadata.update(failure_code="PROVIDER_PROCESS_CLEANUP_FAILED", cleanup_error=sanitizer.text(str(exc)))
        finally:
            if tree is not None:
                tree.close()  # Kill-on-close is also an ownership backstop.
            if os.name == "nt" and process is not None and process.returncode is not None:
                process._handle.Close()  # Exception tracebacks must not retain a terminated-process handle.
        metadata.update(cleanup_complete_at=_now(), stdout_bytes=len(buffers["stdout"]), stderr_bytes=len(buffers["stderr"]),
                        elapsed_seconds=time.monotonic() - started, reader_errors=reader_errors)
        if metadata["failure_code"] or metadata.get("exit_status"):
            try:
                metadata["response_snapshots"] = _failure_snapshots(failure_artifacts, directory, diagnostic_prefix, sanitizer)
            except OSError as exc:
                metadata.update(failure_code="PROVIDER_DIAGNOSTICS_PRESERVATION_FAILED", snapshot_error=sanitizer.text(str(exc)))
        metadata["status"] = "FAILED" if metadata["failure_code"] or metadata.get("exit_status") else "COMPLETE"
        atomic_write_json(metadata_path, metadata)
    stdout, stderr = (bytes(buffers[name]).decode(encoding, errors="replace").replace("\r\n", "\n") for name in ("stdout", "stderr"))
    if metadata["failure_code"] == "PROVIDER_PROCESS_TIMEOUT":
        raise ProviderProcessTimeout(sanitizer.command(command), operation_timeout or timeout, metadata,
                                     sanitizer.text(stdout), sanitizer.text(stderr))
    if metadata["failure_code"]:
        raise ProviderProcessFailure(metadata["failure_code"], metadata) from failure
    result = subprocess.CompletedProcess(command, metadata["exit_status"],
                                         sanitizer.text(stdout) if metadata["exit_status"] else stdout,
                                         sanitizer.text(stderr) if metadata["exit_status"] else stderr)
    result.diagnostics = metadata
    return result
