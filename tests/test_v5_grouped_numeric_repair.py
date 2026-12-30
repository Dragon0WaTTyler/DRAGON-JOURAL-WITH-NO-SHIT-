import json
import subprocess
from pathlib import Path
import pytest
from dragon.claim_support import _quantities, resolve_claim_support
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_qualification import qualify_pilot_evidence

@pytest.mark.parametrize('token,value', [('2.204.500','2204500'),('320.939.097,64','320939097.64'),('1.469.784.664,23','1469784664.23'),('1.500,00','1500.00')])
def test_exact_grouped_syntax(token,value):
    q = _quantities(token+' MAD')[0]
    assert q['value'] == value and q['currency'] == 'MAD'
    assert q['number_token'] == token
    assert q['grouping_convention'] == 'DOT_THOUSANDS_DECIMAL_COMMA'
    assert 'STRICT_THREE_DIGIT_DOT_GROUPING' in q['normalization']
    result = resolve_claim_support({'text':f'Les dépenses atteignent {token} MAD.', 'language':'fr'},claim=f'Les dépenses atteignent {value} MAD.')
    assert result['support_type'] == 'DIRECT_SUPPORT'

@pytest.mark.parametrize('token',['1.500','1,500','32.0939.097,64','320.939.09,64','320.939.097.64','1,500.00'])
def test_ambiguous_or_bad_grouping(token):
    assert _quantities(token)[0]['status'] == 'AMBIGUOUS'

@pytest.mark.parametrize('claim',['Les dépenses atteignent 320939097.63 MAD.','Les dépenses atteignent 320.9 millions de dirhams.','Les dépenses atteignent 320939097.64%.','Les dépenses atteignent 320939097.64 USD.'])
def test_no_tolerance_or_unit_weakening(claim):
    assert resolve_claim_support({'text':'Les dépenses atteignent 320.939.097,64 MAD.','language':'fr'},claim=claim)['support_type'] != 'DIRECT_SUPPORT'


def test_genuine_court_claim_and_ministry_tokens():
    common = Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip())
    root = common/'dragon-direct-source-diagnostic'
    if not root.exists(): pytest.skip('Preserved genuine artifact required')
    rows = json.loads((root/'records.json').read_text(encoding='utf8'))
    record = next(x for x in rows if x['url'].endswith('/RA-2025-2026_CP_FR.pdf'))
    raw = record['raw']
    before = next(x for x in json.loads((root/'qualification.json').read_text(encoding='utf8')) if x['url']==record['url'])
    assert before['support']['reason'] == 'NUMERIC_MISMATCH'
    same_claim = resolve_claim_support(raw, claim=before['claim'])
    assert same_claim['support_type'] == 'DIRECT_SUPPORT'
    raw['pilot_capsule'] = before['capsule']
    store = PilotEvidenceStore.open(root/'capsules')
    store.verify_passage(before['capsule'],same_claim['passage'],same_claim['locator'])
    gate = qualify_pilot_evidence(raw, {'action_type':'FETCH_URL','target':record['url'],'requested_claim':{'text':before['claim']},'event_context':{'entities':['Cour des comptes'],'research_date':'2026-12-11'},'provenance_requirements':{'required_role':'PRIMARY'}}, store)
    assert gate['state'] == 'NATIVE_QUALIFICATION_NOT_PASSED'
    assert gate['native_validation']['state'] == 'SOURCE_UNKNOWN'
    claim = 'En matière de discipline budgétaire et financière, les juridictions financières ont rendu un total de 102 arrêts et jugements, dont 67 assortis d’amendes d’un montant global de 2204500 DH'
    support = resolve_claim_support(raw,claim=claim)
    assert support['support_type'] == 'DIRECT_SUPPORT'
    assert support['locator']['page'] == 2
    assert any(q['value']=='2204500.00' and q['currency']=='MAD' for q in support['numeric_grounding']['source_quantities'])
    # Original PDF page/extraction gates still apply; no synthetic role.
    assert raw['structured_fields']['pdf_extraction_integrity']['state'] == 'CONSISTENT'
    ministry = common/'dragon-segma-ministry-diagnostic'/'pypdf-inspection.json'
    if ministry.exists():
        text = next(p['text'] for p in json.loads(ministry.read_text(encoding='utf8'))['pages'] if p['pdf_page']==68)
        quantities = _quantities(text)
        assert any(q['value']=='320939097.64' for q in quantities)
        assert any(q['value']=='1469784664.23' for q in quantities)


def test_preserved_arabic_page32_corruption_remains_blocked():
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter
    from dragon.structured_extraction import _pdf
    common = Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip())
    root = common/'dragon-document-diagnostics'/'c607490ac5fb458f8670d82ff0f677b2'/'capsules'
    receipts = list(root.glob('*.response.json'))
    target = next((p for p in receipts if json.loads(p.read_text(encoding='utf8'))['requested_url'].endswith('/RELF-2024-VD.pdf')),None)
    if target is None: pytest.skip('Preserved Arabic original required')
    receipt = json.loads(target.read_text(encoding='utf8'))
    original = root/(receipt['artifact_id']+'.body')
    writer = PdfWriter(); writer.add_page(PdfReader(original).pages[31]); stream=BytesIO();writer.write(stream)
    _,_,pages,_,checks = _pdf(stream.getvalue())
    assert checks[0]['state'] != 'CONSISTENT'
    assert checks[0]['ordering_correction'] is None
    assert resolve_claim_support({'text':pages[0]},claim='692.238,4')['support_type'] != 'DIRECT_SUPPORT'
