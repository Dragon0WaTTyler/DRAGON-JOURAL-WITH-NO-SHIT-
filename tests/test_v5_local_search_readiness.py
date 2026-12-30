"""Provider-free tests for the live SearXNG readiness boundary."""

from __future__ import annotations

from pathlib import Path
import json
import subprocess

import pytest
import yaml

from dragon.local_search_readiness import (
    DOCKER_TIMEOUT_SECONDS,
    HTTP_TIMEOUT_SECONDS,
    check_local_searxng_readiness,
)


IMAGE = "docker.io/searxng/searxng@sha256:" + "a" * 64
IMAGE_ID = "sha256:" + "b" * 64
PORT_BINDINGS = {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8088"}]}


class FakeResponse:
    def __init__(self, status=200, body=b"x", read_error=None):
        self.status = status
        self._body = body
        self.read_error = read_error

    def read(self, size):
        if self.read_error:
            raise self.read_error
        return self._body[:size]


class FakeSocket:
    def __init__(self):
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout


class FakeConnection:
    instances = []
    request_error = None
    response = FakeResponse()

    def __init__(self, host, port, timeout):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = FakeSocket()
        self.requested = None
        self.closed = False
        type(self).instances.append(self)

    def request(self, method, path, headers):
        self.requested = (method, path, headers)
        if type(self).request_error:
            raise type(self).request_error

    def getresponse(self):
        return type(self).response

    def close(self):
        self.closed = True


@pytest.fixture
def service_root(tmp_path, monkeypatch):
    root = tmp_path
    (root / "config").mkdir()
    (root / "infra" / "searxng").mkdir(parents=True)
    (root / "config" / "general-search.yaml").write_text(yaml.safe_dump({
        "enabled": True,
        "endpoint_policy": "LOCAL_PRIVATE_ONLY",
        "base_url": "http://127.0.0.1:8088",
    }), encoding="utf-8")
    (root / "infra" / "searxng" / "compose.yaml").write_text(yaml.safe_dump({
        "name": "dragon-searxng",
        "services": {
            "searxng": {
                "image": IMAGE,
                "ports": ["127.0.0.1:8088:8080"],
            }
        },
    }), encoding="utf-8")
    FakeConnection.instances = []
    FakeConnection.request_error = None
    FakeConnection.response = FakeResponse()
    monkeypatch.setattr("dragon.local_search_readiness.HTTPConnection", FakeConnection)
    monkeypatch.setattr("dragon.local_search_readiness.shutil.which", lambda _: "docker.exe")
    docker_result = {"container_returncode": 0, "name": "/dragon-searxng-searxng-1",
                     "state": "running", "health": "healthy", "image": IMAGE,
                     "image_id": IMAGE_ID, "bindings": PORT_BINDINGS,
                     "image_returncode": 0, "inspected_image_id": IMAGE_ID, "commands": []}

    def run(args, *, capture_output, text, timeout, check):
        assert capture_output is True and text is True and check is False
        assert timeout == DOCKER_TIMEOUT_SECONDS
        docker_result["commands"].append(args[1:])
        if args[1:4] == ["inspect", "--type", "container"]:
            if docker_result["container_returncode"] != 0:
                return subprocess.CompletedProcess(args, docker_result["container_returncode"], "", "unavailable")
            value = "|".join((docker_result["name"], docker_result["state"], docker_result["health"],
                              docker_result["image"], docker_result["image_id"],
                              json.dumps(docker_result["bindings"])))
            return subprocess.CompletedProcess(args, 0, value, "")
        if args[1:3] == ["image", "inspect"]:
            return subprocess.CompletedProcess(args, docker_result["image_returncode"],
                                               docker_result["inspected_image_id"], "")
        pytest.fail(f"unexpected Docker command: {args[1:3]}")

    monkeypatch.setattr("dragon.local_search_readiness.subprocess.run", run)
    return root, docker_result


def test_healthy_pinned_loopback_service_passes_and_only_gets_root(service_root):
    root, docker_result = service_root
    result = check_local_searxng_readiness(root)
    assert result["status"] == "PASS"
    assert result["endpoint_host"] == "127.0.0.1"
    assert result["endpoint_port"] == 8088
    assert result["health_path"] == "/"
    request = FakeConnection.instances[0]
    assert request.timeout == HTTP_TIMEOUT_SECONDS
    assert request.sock.timeout == HTTP_TIMEOUT_SECONDS
    assert request.requested[0:2] == ("GET", "/")
    assert request.closed
    assert all(command[0] in {"inspect", "image"} for command in docker_result["commands"])


def test_connection_refused_is_a_structured_blocker(service_root):
    FakeConnection.request_error = ConnectionRefusedError()
    result = check_local_searxng_readiness(service_root[0])
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_UNAVAILABLE"


def test_connection_timeout_is_a_structured_blocker(service_root):
    FakeConnection.request_error = TimeoutError()
    result = check_local_searxng_readiness(service_root[0])
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_TIMEOUT"


def test_response_timeout_is_a_structured_blocker(service_root):
    FakeConnection.response = FakeResponse(read_error=TimeoutError())
    result = check_local_searxng_readiness(service_root[0])
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_TIMEOUT"


@pytest.mark.parametrize(
    ("base_url", "expected_code"),
    [
        ("http://127.0.0.1:8089", "LOCAL_SEARXNG_BINDING_INVALID"),
        ("http://0.0.0.0:8088", "LOCAL_SEARXNG_ENDPOINT_INVALID"),
    ],
)
def test_incorrect_port_or_non_loopback_binding_fails_closed(service_root, base_url, expected_code):
    root, _ = service_root
    config_path = root / "config" / "general-search.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["base_url"] = base_url
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    result = check_local_searxng_readiness(root)
    assert result["status"] == "BLOCKED"
    assert result["code"] == expected_code
    assert FakeConnection.instances == []


def test_non_200_root_response_is_unhealthy(service_root):
    FakeConnection.response = FakeResponse(status=503)
    result = check_local_searxng_readiness(service_root[0])
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_UNHEALTHY"


def test_unrelated_http_200_service_does_not_pass_identity_check(service_root):
    root, docker_result = service_root
    docker_result["name"] = "/unrelated-service-1"
    result = check_local_searxng_readiness(root)
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_IDENTITY_MISMATCH"
    assert FakeConnection.instances == []


@pytest.mark.parametrize(
    ("identity_change", "expected_code"),
    [
        ({"image": "docker.io/searxng/searxng@sha256:" + "c" * 64}, "LOCAL_SEARXNG_IDENTITY_MISMATCH"),
        ({"bindings": {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8088"}]}}, "LOCAL_SEARXNG_IDENTITY_MISMATCH"),
    ],
)
def test_wrong_container_image_or_host_binding_fails_closed(service_root, identity_change, expected_code):
    root, docker_result = service_root
    docker_result.update(identity_change)
    result = check_local_searxng_readiness(root)
    assert result["status"] == "BLOCKED"
    assert result["code"] == expected_code
    assert FakeConnection.instances == []


@pytest.mark.parametrize("failure", ["docker_cli_missing", "container_missing"])
def test_docker_or_local_service_unavailable_blocks(service_root, monkeypatch, failure):
    root, docker_result = service_root
    if failure == "docker_cli_missing":
        monkeypatch.setattr("dragon.local_search_readiness.shutil.which", lambda _: None)
    else:
        docker_result["container_returncode"] = 1
    result = check_local_searxng_readiness(root)
    assert result["status"] == "BLOCKED"
    assert result["code"] == "LOCAL_SEARXNG_SERVICE_UNAVAILABLE"
    assert FakeConnection.instances == []


def test_acceptance_specific_preflight_still_blocks_when_search_probe_fails(tmp_path, monkeypatch):
    from dragon.research_acceptance import ResearchAcceptanceError, audit_acceptance_environment

    root = tmp_path / "acceptance-root"
    root.mkdir()
    import subprocess
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    import shutil
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", root / "config")
    monkeypatch.setattr(
        "dragon.research_acceptance._git_output",
        lambda _root, args: "codex/preflight-test" if args == ["branch", "--show-current"] else "",
    )
    with pytest.raises(ResearchAcceptanceError) as caught:
        audit_acceptance_environment(
            root,
            edition_date="2099-01-01",
            run_id="preflight-health-test",
            service_probe=lambda _: {"status": "BLOCKED"},
        )
    assert caught.value.code == "GENERAL_SEARCH_UNHEALTHY"


@pytest.mark.parametrize("requested,allowance", [(1, 1), (4, 2)])
def test_scoped_root_reads_reservation_allowance_as_unknown_prefix(service_root, monkeypatch, requested, allowance):
    from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
    root, _ = service_root
    book = AcquisitionLedger(root / "accounting.sqlite3", searches=1, fetches=1,
        response_bytes=allowance, total_bytes=allowance)
    monkeypatch.setattr("dragon.local_search_readiness.HEALTH_RESPONSE_BYTES", requested)
    reads = []
    def request(self, method, path, headers):
        assert book.snapshot()["transfers"][0][1:] == ("fetch", allowance, None, "STARTED")
        self.requested = (method, path, headers)
    def read(cap):
        reads.append(cap)
        assert cap == allowance
        return b"x" * cap
    monkeypatch.setattr(FakeConnection, "request", request)
    FakeConnection.response = FakeResponse(body=b"longer root body")
    monkeypatch.setattr(FakeConnection.response, "read", read)
    with acquisition_scope(book):
        assert check_local_searxng_readiness(root)["status"] == "PASS"
    reopened = AcquisitionLedger(book.path, searches=1, fetches=1,
        response_bytes=allowance, total_bytes=allowance)
    assert reads == [allowance]
    assert reopened.snapshot()["transfers"][0][3:] == (None, "FAILED_UNKNOWN")
    assert reopened.snapshot()["charged_body_bytes"] == allowance
    assert FakeConnection.instances[0].closed


@pytest.mark.parametrize("kind", ["request", "bytes"])
def test_scoped_root_exhaustion_prevents_http_dispatch(service_root, kind):
    from dragon.acquisition_accounting import AcquisitionLedger, AcquisitionLimit, acquisition_scope
    root, _ = service_root
    book = AcquisitionLedger(root / "accounting.sqlite3", searches=1, fetches=1,
        response_bytes=1, total_bytes=1)
    identity, _ = book.reserve("fetch" if kind == "request" else "search", 1)
    book.finish(identity, 0 if kind == "request" else None)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="FETCH_LIMIT|BYTE_LIMIT"):
        check_local_searxng_readiness(root)
    assert FakeConnection.instances[0].requested is None and FakeConnection.instances[0].closed


@pytest.mark.parametrize("status,error", [(302, None), (200, TimeoutError()), (200, KeyboardInterrupt())])
def test_scoped_root_redirect_failure_and_interrupt_retain_prefix_reservation(service_root, status, error):
    from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
    root, _ = service_root
    book = AcquisitionLedger(root / "accounting.sqlite3", searches=1, fetches=1,
        response_bytes=1, total_bytes=1)
    FakeConnection.response = FakeResponse(status=status, read_error=error)
    with acquisition_scope(book):
        if isinstance(error, KeyboardInterrupt):
            with pytest.raises(KeyboardInterrupt):
                check_local_searxng_readiness(root)
        else:
            assert check_local_searxng_readiness(root)["status"] == "BLOCKED"
    assert len(FakeConnection.instances) == 1 and FakeConnection.instances[0].closed
    assert book.snapshot()["transfers"][0][3:] == (None, "FAILED_UNKNOWN")


def test_root_and_ordinary_query_share_bytes_but_distinct_request_kinds(service_root):
    from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
    from dragon.deep_research_executor import SearxngSearchAdapter
    from dragon.discovery import FetchResponse
    root, _ = service_root
    body = b'{"results":[]}'
    book = AcquisitionLedger(root / "accounting.sqlite3", searches=1, fetches=1,
        response_bytes=100, total_bytes=1 + len(body))
    calls = []
    def transport(url, timeout, cap):
        calls.append(cap)
        return FetchResponse(url, 200, "application/json", body)
    search = SearxngSearchAdapter(adapter_id="offline", base_url="http://127.0.0.1:8088",
        endpoint_policy="LOCAL_PRIVATE_ONLY", timeout_seconds=1, maximum_bytes=100,
        maximum_results=1, transport=transport)
    with acquisition_scope(book):
        assert check_local_searxng_readiness(root)["status"] == "PASS"
        search.execute({"action_type": "SEARCH_DISCOVERY", "query": "offline"})
    assert calls == [len(body)]
    assert [row[1] for row in book.snapshot()["transfers"]] == ["fetch", "search"]
    assert book.snapshot()["charged_body_bytes"] == 1 + len(body)
