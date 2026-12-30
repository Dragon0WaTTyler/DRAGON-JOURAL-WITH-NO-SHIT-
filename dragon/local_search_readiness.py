"""Provider-free identity and health checks for the configured local SearXNG."""

from __future__ import annotations

from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit

import yaml


DOCKER_TIMEOUT_SECONDS = 2.0
HTTP_TIMEOUT_SECONDS = 2.0
HEALTH_RESPONSE_BYTES = 1
_INSPECT_FORMAT = (
    "{{.Name}}|{{.State.Status}}|"
    "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|"
    "{{.Config.Image}}|{{.Image}}|{{json .HostConfig.PortBindings}}"
)


def _blocked(code: str, detail: str, *, port: int | None = None) -> dict:
    result = {"status": "BLOCKED", "code": code, "detail": detail}
    if port is not None:
        result.update({"endpoint_host": "127.0.0.1", "endpoint_port": port})
    return result


def _deployment(root: Path, port: int) -> tuple[str, str, str] | dict:
    compose_path = root / "infra" / "searxng" / "compose.yaml"
    try:
        compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Pinned local SearXNG deployment could not be read.", port=port)
    if not isinstance(compose, dict):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Pinned local SearXNG deployment is invalid.", port=port)

    project = compose.get("name")
    services = compose.get("services")
    service = services.get("searxng") if isinstance(services, dict) else None
    if not isinstance(project, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Pinned local SearXNG project identity is invalid.", port=port)
    if not isinstance(service, dict):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Pinned local SearXNG service identity is missing.", port=port)

    image = service.get("image")
    if not isinstance(image, str) or not re.search(r"@sha256:[0-9a-f]{64}$", image):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Local SearXNG image must be pinned by digest.", port=port)
    ports = service.get("ports")
    if not isinstance(ports, list) or len(ports) != 1 or not isinstance(ports[0], str):
        return _blocked("LOCAL_SEARXNG_BINDING_INVALID", "Local SearXNG must declare one loopback port binding.", port=port)
    match = re.fullmatch(r"127\.0\.0\.1:(\d+):8080(?:/tcp)?", ports[0])
    if match is None or int(match.group(1)) != port:
        return _blocked("LOCAL_SEARXNG_BINDING_INVALID", "Configured endpoint does not match the pinned loopback deployment binding.", port=port)

    container_name = service.get("container_name")
    if container_name is None:
        container_name = f"{project}-searxng-1"
    if not isinstance(container_name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", container_name):
        return _blocked("LOCAL_SEARXNG_DEPLOYMENT_INVALID", "Local SearXNG container identity is invalid.", port=port)
    return image, container_name, "127.0.0.1"


def check_local_searxng_readiness(root: Path) -> dict:
    """Verify the configured pinned container and its local, non-search health URL."""
    root = Path(root).resolve()
    try:
        config = yaml.safe_load((root / "config" / "general-search.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return _blocked("LOCAL_SEARXNG_CONFIGURATION_INVALID", "General-search configuration could not be read.")
    if not isinstance(config, dict) or config.get("enabled") is not True or config.get("endpoint_policy") != "LOCAL_PRIVATE_ONLY":
        return _blocked("LOCAL_SEARXNG_CONFIGURATION_INVALID", "General-search configuration is not enabled for the private local service.")

    try:
        parsed = urlsplit(str(config.get("base_url") or ""))
        port = parsed.port
    except ValueError:
        return _blocked("LOCAL_SEARXNG_ENDPOINT_INVALID", "Configured local search endpoint is invalid.")
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or port is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        return _blocked("LOCAL_SEARXNG_ENDPOINT_INVALID", "Configured endpoint must be plain HTTP on the documented loopback root.", port=port)

    deployment = _deployment(root, port)
    if isinstance(deployment, dict):
        return deployment
    image, container_name, host_ip = deployment

    docker = shutil.which("docker")
    if not docker:
        return _blocked("LOCAL_SEARXNG_SERVICE_UNAVAILABLE", "Docker CLI is unavailable; local service identity cannot be verified.", port=port)
    try:
        inspected = subprocess.run(
            [docker, "inspect", "--type", "container", "--format", _INSPECT_FORMAT, container_name],
            capture_output=True, text=True, timeout=DOCKER_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired:
        return _blocked("LOCAL_SEARXNG_SERVICE_UNAVAILABLE", "Docker container inspection timed out.", port=port)
    except OSError:
        return _blocked("LOCAL_SEARXNG_SERVICE_UNAVAILABLE", "Docker container inspection could not run.", port=port)
    if inspected.returncode != 0:
        return _blocked("LOCAL_SEARXNG_SERVICE_UNAVAILABLE", "The pinned local SearXNG container is unavailable.", port=port)

    fields = inspected.stdout.strip().split("|", 5)
    if len(fields) != 6:
        return _blocked("LOCAL_SEARXNG_IDENTITY_UNVERIFIED", "Docker returned incomplete local service identity.", port=port)
    name, state, health, configured_image, image_id, port_bindings_json = fields
    try:
        port_bindings = json.loads(port_bindings_json)
    except json.JSONDecodeError:
        return _blocked("LOCAL_SEARXNG_IDENTITY_UNVERIFIED", "Docker returned invalid local port-binding identity.", port=port)
    expected_name = container_name if container_name.startswith("/") else f"/{container_name}"
    expected_binding = {"8080/tcp": [{"HostIp": host_ip, "HostPort": str(port)}]}
    if name != expected_name or configured_image != image or port_bindings != expected_binding:
        return _blocked("LOCAL_SEARXNG_IDENTITY_MISMATCH", "Listener is not the pinned SearXNG container on the configured loopback binding.", port=port)
    if state != "running" or health != "healthy":
        return _blocked("LOCAL_SEARXNG_UNHEALTHY", "Pinned local SearXNG container is not running and healthy.", port=port)

    try:
        image_info = subprocess.run(
            [docker, "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True, text=True, timeout=DOCKER_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired:
        return _blocked("LOCAL_SEARXNG_IDENTITY_UNVERIFIED", "Pinned SearXNG image verification timed out.", port=port)
    except OSError:
        return _blocked("LOCAL_SEARXNG_IDENTITY_UNVERIFIED", "Pinned SearXNG image verification could not run.", port=port)
    if image_info.returncode != 0 or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_info.stdout.strip()) or image_id != image_info.stdout.strip():
        return _blocked("LOCAL_SEARXNG_IDENTITY_MISMATCH", "Running container image does not match the locally pinned SearXNG image.", port=port)

    connection = HTTPConnection("127.0.0.1", port, timeout=HTTP_TIMEOUT_SECONDS)
    from dragon.acquisition_accounting import active_ledger
    ledger = active_ledger()
    reservation = None
    allowance = HEALTH_RESPONSE_BYTES
    try:
        if ledger is not None:
            reservation, allowance = ledger.reserve("fetch", HEALTH_RESPONSE_BYTES, destination=f"http://127.0.0.1:{port}/")
        connection.request("GET", "/", headers={"Accept": "text/html"})
        if connection.sock is not None:
            connection.sock.settimeout(HTTP_TIMEOUT_SECONDS)
        response = connection.getresponse()
        body = response.read(allowance)
        # This readiness probe intentionally reads a prefix, not a complete
        # body. Keep its reservation; do not label a sampled byte a full GET.
        if response.status != 200 or len(body) != allowance:
            return _blocked("LOCAL_SEARXNG_UNHEALTHY", f"Documented local root health check returned HTTP {response.status} or an empty body.", port=port)
    except TimeoutError:
        return _blocked("LOCAL_SEARXNG_TIMEOUT", "Local SearXNG root health check timed out.", port=port)
    except (OSError, HTTPException):
        return _blocked("LOCAL_SEARXNG_UNAVAILABLE", "Local SearXNG root health check could not connect.", port=port)
    finally:
        if reservation is not None:
            ledger.finish(reservation)
        connection.close()

    return {
        "status": "PASS",
        "code": None,
        "endpoint_host": "127.0.0.1",
        "endpoint_port": port,
        "service": container_name,
        "image_digest": image.rsplit("@", 1)[1],
        "health_path": "/",
        "http_status": 200,
    }
