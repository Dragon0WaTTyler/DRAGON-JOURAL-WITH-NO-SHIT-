"""Offline regressions for PR 8 review findings."""
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import time
import pytest
from dragon import poppler
from dragon.discovery import discover_rss
from dragon.preflight import _pdf_runtime


def ready(monkeypatch):
    monkeypatch.delenv("DRAGON_PDFTOPPM", raising=False)
    monkeypatch.setattr(poppler, "which", lambda name: "/fixture/pdftoppm")
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdout=b"", stderr=b"pdftoppm version fixture")
    monkeypatch.setattr(poppler.subprocess, "run", run)
    return calls


def test_poppler_available_and_same_render_executable(monkeypatch, tmp_path):
    calls = ready(monkeypatch)
    poppler.rasterize_pdf(tmp_path/"input.pdf", tmp_path/"page")
    assert [c[0][0] for c in calls] == ["/fixture/pdftoppm"] * 2
    assert calls[0][0][1:] == ["-v"]
    assert calls[1][1]["timeout"] == 60


def test_poppler_explicit_location_without_path(monkeypatch, tmp_path):
    calls = ready(monkeypatch)
    executable = tmp_path/"tool.exe"
    executable.touch()
    monkeypatch.setenv("DRAGON_PDFTOPPM", str(executable))
    monkeypatch.setattr(poppler, "which", lambda name: pytest.fail("explicit setting must win"))
    poppler.rasterize_pdf(tmp_path/"in.pdf", tmp_path/"page")
    assert all(c[0][0] == str(executable) for c in calls)


@pytest.mark.parametrize("configured", [None, "", "relative.exe", "/missing/pdftoppm"])
def test_poppler_missing_blocks_preflight(monkeypatch, configured):
    ready(monkeypatch)
    if configured is not None:
        monkeypatch.setenv("DRAGON_PDFTOPPM", configured)
    monkeypatch.setattr(poppler, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="DRAGON_PDFTOPPM"):
        _pdf_runtime()


@pytest.mark.parametrize("failure", [PermissionError(), subprocess.CalledProcessError(1, "fixture"),
                                    subprocess.TimeoutExpired("fixture", 10)])
def test_unusable_poppler_blocks(monkeypatch, failure):
    ready(monkeypatch)
    def fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(poppler.subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="Visual QA"):
        _pdf_runtime()


def test_wrong_executable_rejected(monkeypatch):
    ready(monkeypatch)
    monkeypatch.setattr(poppler.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=b"other", stderr=b""))
    with pytest.raises(RuntimeError, match="PDF_RASTERIZER"):
        poppler.resolve_pdftoppm()


def test_preflight_requires_actual_raster_output(monkeypatch):
    ready(monkeypatch)
    with pytest.raises(RuntimeError, match="PDF_RASTERIZER"):
        _pdf_runtime()


def test_real_pdf_preflight():
    assert "rasterization verified" in _pdf_runtime()


def atom(links, base=""):
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" {base}><entry><title>Article</title>{links}</entry></feed>').encode()


def discover(xml):
    return discover_rss(xml, provider_id="fixture", endpoint="https://example.org/feed")


@pytest.mark.parametrize("extra", ['<link rel="self" href="/feed"/>',
    '<link rel="enclosure" href="/audio.mp3"/>', '<link rel="related" href="/other"/>',
    '<link rel="alternate" type="application/pdf" href="/doc.pdf"/>',
    '<link rel="alternate" href="javascript:alert(1)"/>',
    '<link rel="alternate"/>', '<link rel="alternate" href="/article"/>'])
def test_atom_selects_article_with_other_links(extra):
    result = discover(atom('<link type="text/html" href="/article"/>'+extra))
    assert len(result) == 1
    assert result[0]["discovered_url"] == "https://example.org/article"
    assert result[0]["verification_status"] == "DISCOVERY_ONLY"
    assert result[0]["provider_id"] == "fixture"


@pytest.mark.parametrize("links", ['<link rel="self" href="/feed"/>', '<link/>',
    '<link href="http://127.0.0.1/private"/>',
    '<link href="/one"/><link href="/two"/>'])
def test_atom_missing_unsafe_or_ambiguous_articles_rejected(links):
    assert discover(atom(links)) == []


def test_atom_xml_base_and_prefixed_namespace():
    xml = b'<a:feed xmlns:a="http://www.w3.org/2005/Atom" xml:base="https://example.org/news/"><a:entry xml:base="local/"><a:title>Article</a:title><a:link xml:base="today/" href="story"/></a:entry></a:feed>'
    assert discover(xml)[0]["discovered_url"] == "https://example.org/news/local/today/story"


def test_posix_group_leader_reaped_survivors_checked_and_errors_retained(monkeypatch):
    from dragon.provider_process import _PosixTree
    tree = _PosixTree()
    assert tree.empty()
    events = []
    tree.start(SimpleNamespace(pid=42, poll=lambda: events.append("poll")))
    def alive(pid, sig):
        assert events[-1] == "poll"
        assert (pid, sig) == (42, 0)
    monkeypatch.setattr(os, "killpg", alive, raising=False)
    assert tree.empty() is False
    def gone(*args):
        raise ProcessLookupError
    monkeypatch.setattr(os, "killpg", gone)
    assert tree.empty()
    import signal
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    tree.terminate()
    tree.terminate()
    def denied(*args):
        raise PermissionError("cannot inspect group")
    monkeypatch.setattr(os, "killpg", denied)
    with pytest.raises(PermissionError):
        tree.empty()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process group reproduction runs on Linux CI")
def test_actual_posix_timeout_is_not_cleanup_failure(tmp_path):
    from dragon.provider_process import run_provider_process, ProviderProcessTimeout, CLEANUP_SECONDS
    start = time.monotonic()
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, "-c", "import time;time.sleep(60)"],
                             timeout=0.2, diagnostic_directory=tmp_path)
    assert caught.value.diagnostics["tree_terminated"]
    assert caught.value.diagnostics["drain_complete"]
    assert time.monotonic() - start < CLEANUP_SECONDS + 3


def test_posix_termination_failure_propagates(monkeypatch):
    import signal
    from dragon.provider_process import _PosixTree
    tree = _PosixTree()
    tree.start(SimpleNamespace(pid=42, poll=lambda: None))
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    def denied(*args):
        raise PermissionError("termination denied")
    monkeypatch.setattr(os, "killpg", denied, raising=False)
    with pytest.raises(PermissionError):
        tree.terminate()
    assert not tree.terminated


def test_poppler_render_failure_is_actionable(monkeypatch, tmp_path):
    calls = ready(monkeypatch)
    def run(command, **kwargs):
        if command[1] == "-v":
            return SimpleNamespace(stdout=b"pdftoppm", stderr=b"")
        raise subprocess.CalledProcessError(1, command)
    monkeypatch.setattr(poppler.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="DRAGON_PDFTOPPM"):
        poppler.rasterize_pdf(tmp_path/"in.pdf", tmp_path/"page")


@pytest.mark.parametrize("href", ["#section", "bad destination", "%ZZ", "file:///private"])
def test_atom_invalid_href_does_not_become_feed_url(href):
    assert discover(atom('<link href="' + href + '"/>')) == []


@pytest.mark.parametrize("probe_error", [False, True])
def test_unproven_cleanup_is_bounded_failure(tmp_path, monkeypatch, probe_error):
    from dragon import provider_process as module
    factory = module._WindowsTree if os.name == "nt" else module._PosixTree
    class UnprovenTree:
        def __init__(self):
            self.real = factory()
        def __getattr__(self, key):
            return getattr(self.real, key)
        def empty(self):
            if probe_error:
                raise PermissionError("fixture probe denied")
            return False
    monkeypatch.setattr(module, "_WindowsTree" if os.name == "nt" else "_PosixTree", UnprovenTree)
    monkeypatch.setattr(module, "CLEANUP_SECONDS", 0.3)
    start = time.monotonic()
    with pytest.raises(module.ProviderProcessFailure) as caught:
        module.run_provider_process([sys.executable, "-c", "print('offline')"],
                                    timeout=2, diagnostic_directory=tmp_path)
    assert caught.value.diagnostics["failure_code"] == "PROVIDER_PROCESS_CLEANUP_FAILED"
    assert time.monotonic() - start < 3


@pytest.mark.parametrize("href", ["https://[invalid]/article", "https://", "//[invalid]/x", "javascript:alert(1)"])
@pytest.mark.parametrize("method", ["feed_results", "execute"])
def test_atom_bad_reference_preserves_neighbors(href, method):
    from dragon.deep_research_executor import RssSearchAdapter
    from types import SimpleNamespace
    xml = (f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Before</title><link href="/before"/></entry><entry><title>Bad</title><link href="{href}"/></entry><entry><title>After</title><link href="/after"/></entry></feed>').encode()
    response = SimpleNamespace(status=200, url="https://example.org/feed", body=xml)
    adapter = RssSearchAdapter(adapter_id="fixture", endpoint_template="https://example.org/feed?q={query}", transport=lambda *args: response)
    action = {"action_type": "SEARCH_DISCOVERY", "query": "offline"}
    result = adapter.feed_results(response, action) if method == "feed_results" else adapter.execute(action)
    assert [item["canonical_url"] for item in result] == ["https://example.org/before", "https://example.org/after"]
    assert all(item["verification_provenance"] == "DISCOVERY_ONLY_RSS" for item in result)


def test_atom_invalid_bases_are_isolated():
    xml = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry xml:base="https://[invalid]/"><link href="story"/></entry><entry><link xml:base="https://" href="story"/></entry><entry><link href="/valid"/></entry></feed>'
    assert [x["discovered_url"] for x in discover(xml)] == ["https://example.org/valid"]
