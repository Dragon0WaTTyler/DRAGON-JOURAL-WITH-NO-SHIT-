"""Offline boundary evidence; no browser launch and no new accounting route."""
import ast
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from dragon.acquisition_accounting import AcquisitionLedger, AcquisitionLimit, acquisition_scope, transfer
from dragon.browser_protocol import BrowserFailure, safe_url
from dragon.discovery import FetchResponse
from dragon.dynamic_browser import DynamicBrowserExtractor

ROOT = Path(__file__).resolve().parents[1]


def book(path):
    return AcquisitionLedger(path, searches=1, fetches=2, response_bytes=10, total_bytes=10)


@pytest.mark.parametrize('diagnostic', [False, True, 'offline'])
@pytest.mark.parametrize('exhausted', [False, True])
def test_browser_refusal_precedes_readiness_worker_and_budget_changes(tmp_path, monkeypatch, diagnostic, exhausted):
    calls = []
    ledger = book(tmp_path / 'accounting.db')
    browser = DynamicBrowserExtractor(root=tmp_path, runtime=tmp_path/'absent', directory=tmp_path/'browser',
        diagnostic=diagnostic, runner=lambda *a, **k: calls.append('worker'))
    monkeypatch.setattr(browser, 'readiness', lambda: calls.append('readiness') or {'state':'DYNAMIC_ADAPTER_READY'})
    monkeypatch.setattr(browser, '_extract', lambda *a, **k: calls.append('extract'))
    if exhausted:
        identity, cap = ledger.reserve('fetch', 10)
        ledger.finish(identity, cap)
    before = ledger.snapshot()
    with acquisition_scope(ledger), pytest.raises(AcquisitionLimit, match='ACQUISITION_BROWSER_ACCOUNTING_UNQUALIFIED'):
        browser.extract(FetchResponse('https://example.org/a',200,'text/html',b''), 'synthetic')
    assert calls == []
    assert ledger.snapshot() == before
    assert book(tmp_path/'accounting.db').snapshot() == before


def existing_route_guard():
    # Compile only the actual nested policy function. This does NOT exercise
    # Playwright, redirects in Chromium or runtime interception coverage.
    tree = ast.parse((ROOT/'dragon/browser_worker.py').read_text(encoding='utf8'))
    acquire = next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='acquire')
    guard = next(n for n in acquire.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='guard')
    namespace = dict(safe_url=safe_url, BrowserFailure=BrowserFailure, fixture_url=None,
                     request={'operation':'acquire'}, target={'host':'example.org'}, policy_blocks=[])
    exec(compile(ast.Module(body=[guard],type_ignores=[]), '<existing worker guard>', 'exec'),namespace)
    return namespace


@pytest.mark.parametrize('url,allowed', [
    ('https://example.org/document',True), ('https://example.org/image',True),
    ('https://example.org/fetch-api',True), ('https://other.example/redirect',False),
    ('http://example.org/a',False), ('https://127.0.0.1/a',False),
    ('https://user:pass@example.org/a',False), ('https://example.org:444/a',False),
])
def test_existing_route_policy_excerpt_has_no_accounting_claim(tmp_path,url,allowed):
    namespace = existing_route_guard()
    events=[]
    class Route:
        request=SimpleNamespace(url=url)
        async def continue_(self): events.append('continue')
        async def abort(self,reason): events.append('abort')
    ledger = book(tmp_path/'accounting.db')
    with acquisition_scope(ledger):
        # These recording coroutines complete without suspension; advancing
        # directly avoids Windows asyncio's loopback self-pipe sockets.
        with pytest.raises(StopIteration):
            namespace['guard'](Route()).send(None)
    assert events == ['continue' if allowed else 'abort']
    # Even with a parent ledger, the existing hook is policy only. The real
    # extractor prevents reaching it in scope, as verified above.
    assert ledger.snapshot()['transfers'] == []


def test_shared_sqlite_reservation_survives_child_exit_but_scope_is_not_inherited(tmp_path):
    path=tmp_path/'accounting.db';ledger=book(path)
    code='''import os,sys
from pathlib import Path
from dragon.acquisition_accounting import AcquisitionLedger,active_ledger
assert active_ledger() is None
b=AcquisitionLedger(Path(sys.argv[1]),searches=1,fetches=2,response_bytes=10,total_bytes=10)
b.reserve('fetch',6)
os._exit(0)
'''
    with acquisition_scope(ledger):
        result=subprocess.run([sys.executable,'-c',code,str(path)],cwd=ROOT,capture_output=True,timeout=10)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        seen=[]
        transfer(lambda cap: seen.append(cap) or FetchResponse('https://example.org/a',200,'text/plain',b'x'*cap),10)
        with pytest.raises(AcquisitionLimit,match='FETCH_LIMIT'):
            transfer(lambda cap: pytest.fail('exhausted budget dispatched'),1)
    snapshot=book(path).snapshot()
    assert seen == [4]
    assert snapshot['charged_body_bytes']==10
    assert snapshot['transfers'][0][2:] == (6,None,'STARTED')
    assert snapshot['transfers'][1][2:] == (4,4,'COMPLETE')
