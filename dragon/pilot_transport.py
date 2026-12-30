"""Single-hop, byte-preserving transport for the proposed source-only pilot.

Creating this object does not authorize or initiate network access.  It has no
browser, proxy, search, automatic redirect, or automatic retry path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit

from dragon.discovery import DiscoveryError, FetchResponse, _encode_request_url
from dragon.pilot_evidence import PilotEvidenceError, PilotEvidenceStore
from dragon.pilot_request_ledger import ALLOWED_HOSTS, PilotRequestError, PilotRequestLedger, validate_destination


@dataclass(frozen=True)
class HopResponse:
    status: int
    content_type: str
    content_encoding: str
    body: bytes
    location: str | None = None


def _single_hop(url: str, timeout: int, limit: int, check_dispatch=None) -> HopResponse:
    """Make exactly one HTTPS request to an address validated and pinned here."""
    if check_dispatch:
        check_dispatch()
    parts = urlsplit(_encode_request_url(url))
    addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0].split("%", 1)[0]).is_global for row in addresses):
        raise PilotRequestError("DNS_UNSAFE")
    family, socktype, proto, _, sockaddr = addresses[0]

    class PinnedConnection(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.socket(family, socktype, proto)
            try:
                raw.settimeout(timeout)
                raw.connect(sockaddr)
                self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname)
                if check_dispatch:
                    check_dispatch()
            except BaseException:
                raw.close()
                raise

    connection = PinnedConnection(parts.hostname, 443, timeout=timeout)
    try:
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        connection.request("GET", target, headers={"User-Agent": "DRAGON/5 source-only pilot",
                                                   "Accept-Encoding": "identity", "Connection": "close"})
        response = connection.getresponse()
        declared = response.getheader("Content-Length")
        if declared is not None:
            try:
                size = int(declared)
            except ValueError as exc:
                raise PilotRequestError("CONTENT_LENGTH_INVALID") from exc
            if size < 0 or size > limit:
                raise PilotRequestError("RESPONSE_LIMIT")
        body = response.read(limit)
        # Without a reliable smaller Content-Length, a full buffer might be
        # truncated. Do not read an extra byte beyond the aggregate allowance.
        if len(body) == limit and (declared is None or int(declared) != len(body)):
            raise PilotRequestError("RESPONSE_COMPLETENESS_UNKNOWN")
        if declared is not None and len(body) != int(declared):
            raise PilotRequestError("RESPONSE_INCOMPLETE")
        return HopResponse(response.status, response.headers.get_content_type(),
                           response.getheader("Content-Encoding") or "identity", body,
                           response.getheader("Location"))
    finally:
        connection.close()


class PilotTransport:
    def __init__(self, ledger: PilotRequestLedger, store: PilotEvidenceStore, *,
                 initially_blocked_sources=frozenset(), allow_redirects=False):
        self.ledger, self.store = ledger, store
        self._dispatch = _single_hop
        self.stop_reason = None
        self.blocked_sources: set[str] = set(initially_blocked_sources)
        self.failed_urls: set[str] = set()
        self.source_failures: list[dict] = []
        self.allow_redirects = allow_redirects

    @staticmethod
    def _source_domain(url: str) -> str:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        return max((domain for domain in ALLOWED_HOSTS if host == domain or host.endswith("." + domain)),
                   key=len, default=host)

    def _record_source_failure(self, url: str, reason: str, *, status: int | None = None,
                               reference: dict | None = None, block_source: bool = False,
                               transfer_state: str | None = None,
                               reserved_bytes: int | None = None,
                               actual_bytes: int | None = None) -> None:
        domain = self._source_domain(url)
        self.failed_urls.add(url)
        if block_source:
            self.blocked_sources.add(domain)
        failure = {"url": url, "source": domain, "reason": reason,
                   "status": status, "capsule": reference}
        if transfer_state is not None:
            failure["transfer_state"] = transfer_state
        if reserved_bytes is not None:
            failure["reserved_bytes"] = reserved_bytes
        if actual_bytes is not None:
            failure["actual_bytes"] = actual_bytes
        self.source_failures.append(failure)

    def fetch(self, url: str, timeout: int, maximum_bytes: int) -> tuple[FetchResponse, dict, list[dict]]:
        """Count, capture and follow each authorized redirect, returning its final capsule."""
        current, chain, captures = url, [], []
        try:
            if self.stop_reason:
                raise PilotRequestError("PILOT_STOPPED")
            if type(timeout) is not int or timeout <= 0 or type(maximum_bytes) is not int or maximum_bytes <= 0:
                raise PilotRequestError("REQUEST_PARAMETERS_INVALID")
            while True:
                if self.stop_reason:
                    raise PilotRequestError("PILOT_STOPPED")
                policy = getattr(self.ledger, "request_policy", None)
                (policy.validate_destination if policy else validate_destination)(current)
                if policy:
                    policy.validate_request_parameters(current, timeout, maximum_bytes)
                source = self._source_domain(current)
                if source in self.blocked_sources or current in self.failed_urls:
                    self.source_failures.append({"url": current, "source": source,
                        "reason": "SOURCE_PREVIOUSLY_BLOCKED", "status": None, "capsule": None})
                    raise DiscoveryError("PILOT_SOURCE_BLOCKED", current)
                request_id, allowance = self.ledger.reserve(current)
                try:
                    from dragon.acquisition_accounting import transfer
                    if self._dispatch is _single_hop:
                        result = transfer(lambda cap: self._dispatch(current, timeout, cap, self.ledger.check_window), min(maximum_bytes, allowance), destination=current)
                    else:
                        # Offline fixtures stand in for exactly one hop.
                        self.ledger.check_window()
                        result = transfer(lambda cap: self._dispatch(current, timeout, cap), min(maximum_bytes, allowance), destination=current)
                except OSError as exc:
                    # A timeout/connection failure is terminal for this attempt,
                    # even when the stage or number of partial bytes is unknown.
                    self.ledger.fail_unknown(request_id)
                    detail = str(exc) or current
                    lowered = detail.casefold()
                    code = ("TIMEOUT" if isinstance(exc, TimeoutError) else
                            "TLS_FAILED" if any(item in lowered for item in ("ssl", "tls", "certificate")) else
                            "DNS_FAILED" if any(item in lowered for item in ("name or service", "resolve")) else
                            "CONNECTION_FAILED")
                    self._record_source_failure(current, code, transfer_state="FAILED_UNKNOWN",
                                                reserved_bytes=allowance)
                    self.failed_urls.add(url)
                    raise DiscoveryError(code, detail) from exc
                if not isinstance(result, HopResponse) or not isinstance(result.body, bytes) or len(result.body) > min(maximum_bytes, allowance):
                    raise PilotRequestError("TRANSPORT_RESULT_INVALID")
                reference = self.store.capture(body=result.body, requested_url=url, final_url=current,
                    redirects=chain, retrieved_at=datetime.now(timezone.utc).isoformat(),
                    content_type=result.content_type, status=result.status, content_encoding=result.content_encoding,
                    location=result.location)
                self.ledger.finish(request_id, len(result.body), "COMPLETE", reference)
                captures.append({"request_id": request_id, "reference": reference})
                if result.status in {301, 302, 303, 307, 308}:
                    if not self.allow_redirects:
                        raise PilotRequestError("REDIRECT_FORBIDDEN")
                    if not result.location:
                        raise PilotRequestError("REDIRECT_LOCATION_MISSING")
                    destination = urljoin(current, result.location)
                    (policy.validate_destination if policy else validate_destination)(destination)
                    chain.append({"from": current, "status": result.status, "to": destination})
                    current = destination
                    continue
                # Preserve and verify denied/error responses for audit, then let
                # the ordinary discovery path classify the HTTP status. A 403
                # blocks this source domain without trying another URL on it.
                self.store.verify_capture(reference, require_qualifying_response=False)
                if result.status == 403:
                    self._record_source_failure(current, "HTTP_403_SOURCE_BLOCKED", status=403,
                                                reference=reference, block_source=True)
                    self.failed_urls.add(url)
                elif result.status in {401, 404, 429}:
                    self._record_source_failure(current, f"HTTP_{result.status}", status=result.status,
                                                reference=reference)
                    self.failed_urls.add(url)
                elif result.status >= 500:
                    self._record_source_failure(current, "HTTP_5XX", status=result.status,
                                                reference=reference)
                    self.failed_urls.add(url)
                return FetchResponse(current, result.status, result.content_type, result.body, len(chain)), reference, captures
        except DiscoveryError:
            raise
        except (PilotRequestError, PilotEvidenceError) as exc:
            self.stop_reason = self.stop_reason or str(exc)
            raise DiscoveryError("PILOT_TRANSPORT_BLOCKED", str(exc)) from exc
        except Exception as exc:
            # Unexpected extraction-capture, filesystem or ledger failures are
            # global integrity failures; never treat them as source-local.
            self.stop_reason = self.stop_reason or f"PILOT_TRANSPORT_FATAL:{type(exc).__name__}"
            raise DiscoveryError("PILOT_TRANSPORT_FATAL", type(exc).__name__) from exc
