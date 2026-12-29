from pathlib import Path
import json
import subprocess
import pytest
from dragon.claim_support import resolve_claim_support
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_qualification import qualify_pilot_evidence


def support(source, claim):
    return resolve_claim_support({'text': source, 'language':'fr'}, claim=claim)


@pytest.mark.parametrize('claim', [
    'Les dépenses atteignent 320.9 millions de dirhams.',
    'Les dépenses atteignent 320,9 millions de dirhams.',
])
def test_decimal_comma_preserves_value_currency_and_provenance(claim):
    result=support('Les dépenses atteignent 320,9 millions de dirhams.',claim)
    assert result['support_type']=='DIRECT_SUPPORT'
    source=result['numeric_grounding']['source_quantities'][0]
    assert source['original_token']=='320,9 millions de dirhams'
    assert source['value']=='320900000.0' and source['magnitude']=='million'
    assert source['currency']=='MAD' and source['unit']=='CURRENCY'
    assert 'UNAMBIGUOUS_DECIMAL_COMMA' in source['normalization']
    assert result['numeric_grounding']['source_language']=='fr'


def test_exact_magnitude_equivalence_and_french_space_grouping():
    assert support('La dépense atteint 1 500 millions de dirhams.',
                   'La dépense atteint 1.5 milliard de dirhams.')['support_type']=='DIRECT_SUPPORT'
    assert support('La dépense atteint 1\u202f500\u00a0000 dirhams.',
                   'La dépense atteint 1.5 million de dirhams.')['support_type']=='DIRECT_SUPPORT'


@pytest.mark.parametrize('claim', [
    'Les dépenses atteignent 320,9 milliards de dirhams.',
    'Les dépenses atteignent 320,8 millions de dirhams.',
    'Les dépenses atteignent 320,9 millions de dollars.',
    'Les dépenses atteignent 320,9%.',
])
def test_wrong_values_magnitudes_currency_or_percent_cannot_ground(claim):
    assert support('Les dépenses atteignent 320,9 millions de dirhams.',claim)['support_type']!='DIRECT_SUPPORT'


@pytest.mark.parametrize('value', ['1,500', '1.500', '1,500.00'])
def test_ambiguous_or_mixed_separators_remain_unresolved(value):
    r=support(f'La dépense atteint {value} dirhams.',f'La dépense atteint {value} dirhams.')
    assert r['support_type']!='DIRECT_SUPPORT'
    assert r.get('reason')=='NUMERIC_MISMATCH'


def test_unstated_percent_never_derived_from_amounts():
    r=support('Les dépenses atteignent 320,9 millions de dirhams sur 1,5 milliard de dirhams.',
              'Les dépenses atteignent 22%.')
    assert r['support_type']!='DIRECT_SUPPORT'


def test_original_cour_diagnostic_replay_preserves_gate_and_locator():
    common=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve()
    root=common/'dragon-document-diagnostics'/'c607490ac5fb458f8670d82ff0f677b2'
    if not (root/'analysis'/'claim-qualification.json').is_file():
        pytest.skip('Preserved real diagnostic artifact is not available in this checkout')
    before=json.loads((root/'analysis'/'claim-qualification.json').read_text(encoding='utf8'))
    raw=json.loads((root/'analysis'/'3e791bdf76e749aca21e283fd4b7c794.production.json').read_text(encoding='utf8'))
    raw['pilot_capsule']=before['capsule']
    store=PilotEvidenceStore.open(root/'capsules')
    result=resolve_claim_support(raw,claim=before['claim'])
    assert result['support_type']=='DIRECT_SUPPORT'
    assert result['locator']=={'page':11,'paragraph':5}
    store.verify_passage(before['capsule'],result['passage'],result['locator'])
    amounts=result['numeric_grounding']['source_quantities']
    assert [(a['number_token'],a['currency'],a['unit']) for a in amounts[:3]]==[
        ('320,9','MAD','CURRENCY'),('1,5','MAD','CURRENCY'),('22',None,'PERCENT')]
    qualification=qualify_pilot_evidence(raw,before['action'],store)
    assert not qualification['eligible']
    assert qualification['state']=='NATIVE_QUALIFICATION_NOT_PASSED'
    assert qualification['native_validation']['reason']=='PDF_NUMERIC_EXTRACTION_UNRESOLVED'
