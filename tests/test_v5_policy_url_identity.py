"""Policy-only URI equivalence and conservative rejection; entirely offline."""
import socket
import string

import pytest

from dragon.pilot_request_ledger import PilotRequestError
from dragon.source_request_policy import _policy_url_identity


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("URL identity attempted network access")
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


@pytest.mark.parametrize("left,right", [
    ("HTTPS://POLICY.example.org:443/downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org./downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org", "https://policy.example.org/"),
    ("https://policy.example.org/%64ownloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/download%73/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/%7eowner/", "https://policy.example.org/~owner/"),
    ("https://policy.example.org/x/../downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/%2e/downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/x/%2E%2e/downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/.", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads//../", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/a//../downloads/", "https://policy.example.org/a/downloads/"),
    ("https://policy.example.org/../../downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org///downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/#section", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/?%75tm_source=x&fbclid=x", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/?b=2&a=&a=1", "https://policy.example.org/downloads/?a=1&b=2&a="),
    ("https://policy.example.org/downloads/?q=a+b", "https://policy.example.org/downloads/?q=a%20b"),
    ("https://policy.example.org/downloads/?q=%2f%23%26%3d", "https://policy.example.org/downloads/?q=%2F%23%26%3D"),
    ("https://policy.example.org/بلاغات/", "https://policy.example.org/%d8%a8%d9%84%d8%a7%d8%ba%d8%a7%d8%aa/"),
    ("https://münich.example/downloads/", "https://xn--mnich-kva.example/downloads/"),
])
def test_policy_identity_equivalence_and_idempotence(left, right):
    identity = _policy_url_identity(left)
    assert identity == _policy_url_identity(right)
    assert _policy_url_identity(identity) == identity


def test_every_unreserved_ascii_character_has_one_policy_identity():
    # RFC 3986 unreserved is exactly ALPHA / DIGIT / '-' / '.' / '_' / '~'.
    for char in string.ascii_letters + string.digits + "-._~":
        plain = "https://policy.example.org/x" + char + "y/"
        for escape in (f"%{ord(char):02x}", f"%{ord(char):02X}"):
            assert _policy_url_identity("https://policy.example.org/x" + escape + "y/") == _policy_url_identity(plain)


@pytest.mark.parametrize("left,right", [
    ("https://policy.example.org/Downloads/", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/?page=1", "https://policy.example.org/downloads/?page=2"),
    ("https://policy.example.org/downloads/?page=", "https://policy.example.org/downloads/"),
    ("https://policy.example.org/downloads/?q=a%26b", "https://policy.example.org/downloads/?q=a&b="),
    ("https://policy.example.org/downloads/?q=%23part", "https://policy.example.org/downloads/?q=#part"),
    ("https://other.example.org/downloads/", "https://policy.example.org/downloads/"),
])
def test_meaningful_policy_identity_differences_are_preserved(left, right):
    assert _policy_url_identity(left) != _policy_url_identity(right)


@pytest.mark.parametrize("url", [
    None, "", " https://policy.example.org/", "https://policy.example.org/\t",
    "http://policy.example.org/", "https://user:password@policy.example.org/",
    "https://policy.example.org:444/", "https://policy.example.org:/",
    "https://%70olicy.example.org/", "https://policy..example.org/",
    "https://policy.example.org../", "https://bad_host.example.org/",
    "https://xn--x.example.org/", "https://xn--fa-hia.example.org/",
    "https://[2606:4700:4700::1111]/", "https://policy.example.org/%",
    "https://policy.example.org/%2", "https://policy.example.org/%GG",
    "https://policy.example.org/%FF", "https://policy.example.org/%D8",
    "https://policy.example.org/%C0%AF", "https://policy.example.org/%ED%A0%80",
    "https://policy.example.org/%00", "https://policy.example.org/%7F",
    "https://policy.example.org/%2Fdownloads/", "https://policy.example.org/downloads%2f",
    "https://policy.example.org/%3Fdownloads/", "https://policy.example.org/%23downloads/",
    "https://policy.example.org/%5Cdownloads/", "https://policy.example.org/%3Adownloads/",
    "https://policy.example.org/%3Bdownloads/", "https://policy.example.org/%2564ownloads/",
    "https://policy.example.org/?q=%252F", "https://policy.example.org/?q=%FF",
])
def test_ambiguous_or_unsupported_policy_identities_fail_conservatively(url):
    with pytest.raises(PilotRequestError, match="REQUEST_POLICY_URL_IDENTITY_INVALID"):
        _policy_url_identity(url)
