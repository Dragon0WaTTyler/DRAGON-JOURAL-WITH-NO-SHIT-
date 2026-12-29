import socket
import pytest
from dragon.document_diagnostic import DocumentLedger, URLS
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_transport import PilotTransport, HopResponse
from dragon.pilot_request_ledger import PilotRequestError
from dragon.discovery import DiscoveryError

@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a,**k: pytest.fail('network'))

def test_exact_one_attempt_and_reservation(tmp_path):
    ledger=DocumentLedger(tmp_path/'ledger.db'); a,b=sorted(URLS)
    with pytest.raises(PilotRequestError,match='SCOPE'):
        ledger.reserve(a+'?other=1')
    with pytest.raises(PilotRequestError,match='SCOPE'):
        ledger.reserve(a,'POST')
    one,amount=ledger.reserve(a); assert amount==10_000_000
    ledger.fail_unknown(one)
    with pytest.raises(PilotRequestError,match='REQUEST_LIMIT'):
        ledger.reserve(a)
    two,amount=ledger.reserve(b); assert amount==10_000_000
    ledger.finish(two,4,'COMPLETE')
    assert ledger.entries()[0][4] is None
    with pytest.raises(PilotRequestError,match='REQUEST_LIMIT'):
        ledger.reserve(b)

def test_redirect_stops_after_capture_without_second_dispatch(tmp_path):
    ledger=DocumentLedger(tmp_path/'ledger.db');store=PilotEvidenceStore(tmp_path/'capsules')
    transport=PilotTransport(ledger,store,allow_redirects=False);calls=[]
    def dispatch(url,*args):
        calls.append(url); return HopResponse(302,'text/html','identity',b'redirect',sorted(URLS)[1])
    transport._dispatch=dispatch
    with pytest.raises(DiscoveryError): transport.fetch(sorted(URLS)[0],10,10_000_000)
    assert transport.stop_reason=='REDIRECT_FORBIDDEN'
    assert len(calls)==len(ledger.entries())==len(ledger.captures())==1
    with pytest.raises(DiscoveryError): transport.fetch(sorted(URLS)[1],10,10_000_000)
    assert len(calls)==1
