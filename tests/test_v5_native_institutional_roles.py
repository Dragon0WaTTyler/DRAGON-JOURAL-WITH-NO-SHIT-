import copy
import json
import shutil
import subprocess
from pathlib import Path
import pytest
from dragon.deep_research_executor import _classification, resolve_exact_source_role, replay_exact_source_roles
from dragon.claim_support import resolve_claim_support
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.structured_extraction import extract_structured_document


def common():
    return Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip())


def direct_case(category):
    root=common()/'dragon-direct-source-diagnostic'
    if not root.exists(): pytest.skip('Preserved original required')
    records=json.loads((root/'records.json').read_text(encoding='utf8'))
    q=next(x for x in json.loads((root/'qualification.json').read_text(encoding='utf8')) if x['category']==category and x.get('claim'))
    raw=copy.deepcopy(next(x['raw'] for x in records if x['url']==q['url']))
    raw['pilot_capsule']=q['capsule']
    action={'action_type':'FETCH_URL','target':q['url'],'requested_claim':{'text':q['claim']},'event_context':{'research_date':'2026-12-11'},'provenance_requirements':{'required_role':'PRIMARY'}}
    return raw,action,PilotEvidenceStore.open(root/'capsules')


def test_genuine_announcement_native_binding_and_actor():
    raw,action,store=direct_case('court_positive_control')
    _,_,native=_classification(raw,action,set(),evidence_store=store)
    assert native['state']=='VALIDATED_EVIDENCE'
    role=native['source_role_resolution']
    assert role['evidence_role']=='PRIMARY'
    assert role['publisher_event_relation']=='PUBLISHER_IS_DOCUMENT_ISSUER'
    assert native['event_skeleton']['action']=='PUBLICATION_EVENT'
    assert native['event_skeleton']['actor']=='Cour des comptes'
    assert native['event_skeleton']['underlying_event_actor'] is None
    assert role['issuer_verification']['state']=='VERIFIED'
    # A serialized binding or a role label is not a verification capability.
    raw['verified_report_finding']={'state':'HASH_BOUND_LINKED_REPORT_FINDING', 'issuer':{'name':'Cour des comptes'}}
    assert resolve_exact_source_role(raw,action,None)['evidence_role']!='PRIMARY'


@pytest.mark.parametrize('change',['publisher','unrelated_title','wrong_decision_actor','unsupported','republication','body_hash'])
def test_original_announcement_negative_cases(change):
    raw,action,store=direct_case('court_positive_control')
    if change=='publisher':raw['article_metadata']['publisher']={'name':'Other institution'}
    if change=='unrelated_title':raw['title']='Another institutional publisher issued this document'
    if change=='wrong_decision_actor':action['requested_claim']={'text':'La Cour des comptes a prononcé 102 jugements et 67 amendes.'}
    if change=='unsupported':action['requested_claim']={'text':'La Cour des comptes a ordonné le remboursement de tous les fonds SEGMA.'}
    if change=='republication':
        raw['canonical_url']='https://other.example/copied-report'
        raw['article_attribution']={'wire_credit':'MAP','article_origin_state':'WIRE_REPUBLICATION'}
    if change=='body_hash':raw['response_body_sha256']='0'*64
    _,_,v=_classification(raw,action,set(),evidence_store=store)
    assert v['state']!='VALIDATED_EVIDENCE'
    assert v['source_role_resolution']['issuer_verification']['state']!='VERIFIED'


def test_genuine_press_release_claim_stays_unresolved_without_binding():
    raw,action,store=direct_case('court_linked_document')
    assert resolve_claim_support(raw,claim=action['requested_claim']['text'])['support_type']=='DIRECT_SUPPORT'
    _,_,v=_classification(raw,action,set(),evidence_store=store)
    assert v['state']=='SOURCE_UNKNOWN'
    assert v['source_role_resolution']['issuer_verification']['state']=='UNRESOLVED'
    assert v['source_role_resolution']['evidence_role']=='UNRESOLVED'


def test_genuine_press_release_uses_verified_linked_publication_provenance():
    raw,action,store=direct_case('court_linked_document')
    parent,_,_=direct_case('court_positive_control')
    action['publication_parent_reference']=parent['pilot_capsule']
    provenance=store.linked_publication_date(parent['pilot_capsule'],raw['pilot_capsule'])
    assert provenance['attachment_url']==raw['canonical_url']
    assert provenance['page_date_source']=='JSON_LD_DATE_PUBLISHED'
    assert provenance['normalized']=='2026-12-08T16:05:58+00:00'
    assert provenance['cover_document_date']=={
        'raw':'Rabat, le 8 décembre 2026','normalized':'2026-12-08',
        'source':'ATTACHMENT_COVER_DATED_PLACE_V1','locator':{'page':1,'line':4}}
    _,_,native=_classification(raw,action,set(),evidence_store=store)
    assert native['state']=='VALIDATED_EVIDENCE'
    role=native['source_role_resolution']
    assert role['evidence_role']=='PRIMARY'
    assert role['publisher_event_relation']=='PUBLISHER_IS_REPORTING_AUTHORITY_FOR_FINDING'
    assert role['claim_locator']=={'paragraph':3,'page':2}
    assert role['issuer_verification']['issuer']=='Cour des comptes'
    assert role['issuer_verification']['publication_provenance']['attachment_url']==raw['canonical_url']
    assert role['issuer_verification']['publication_provenance']['cover_document_date']['normalized']=='2026-12-08'
    assert native['event_skeleton']['actor'] is None
    assert native['event_skeleton']['underlying_event_actor'] is None


def test_genuine_press_release_rejects_unrelated_parent_page():
    raw,action,store=direct_case('court_linked_document')
    root=common()/'dragon-direct-source-diagnostic'
    listing=json.loads((root/'records.json').read_text(encoding='utf8'))[0]
    action['publication_parent_reference']=listing['capsule']
    _,_,native=_classification(raw,action,set(),evidence_store=store)
    assert native['source_role_resolution']['issuer_verification']['state']=='UNRESOLVED'
    assert native['source_role_resolution']['evidence_role']=='UNRESOLVED'


def test_linked_press_release_identity_requires_matching_cover_date(tmp_path):
    raw,_,source_store=direct_case('court_linked_document')
    parent,_,_=direct_case('court_positive_control')
    target=PilotEvidenceStore(tmp_path/'capsules')
    for suffix in ('.body','.response.json','.text.utf8','.extraction.json'):
        source=source_store.root/f"{raw['pilot_capsule']['artifact_id']}{suffix}"
        if source.exists(): shutil.copyfile(source,target.root/source.name)
    _,parent_body=source_store.verify_capture(parent['pilot_capsule'])
    changed=parent_body.replace(b'2026-12-08T16:05:58+00:00',b'2026-12-09T16:05:58+00:00')
    assert changed!=parent_body
    parent_ref=target.capture(body=changed,requested_url='https://www.courdescomptes.ma/communique/la-cour-des-comptes-publie-son-rapport-annuel-au-titre-de-2025-2026/',
        final_url='https://www.courdescomptes.ma/communique/la-cour-des-comptes-publie-son-rapport-annuel-au-titre-de-2025-2026/',
        redirects=[],retrieved_at='2026-12-11T14:22:11+00:00',content_type='text/html',status=200)
    with pytest.raises(ValueError,match='PUBLICATION_DOCUMENT_IDENTITY_UNRESOLVED'):
        target.linked_publication_date(parent_ref,raw['pilot_capsule'])


def test_genuine_question_cannot_supply_answer():
    raw,action,store=direct_case('parliament_question')
    action['requested_claim']={'text':'Le ministre a annoncé la mise en service de nouveaux autobus à Meknès.'}
    assert resolve_claim_support(raw,claim=action['requested_claim']['text'])['support_type']!='DIRECT_SUPPORT'
    assert _classification(raw,action,set(),evidence_store=store)[2]['state']!='VALIDATED_EVIDENCE'


def test_genuine_segma_native_binding_remains_primary():
    root=common()/'dragon-document-diagnostic-replays'/'6d0d13fca9b64de1bfa4beb108ea6866'
    if not root.exists():pytest.skip('Preserved synthesis replay required')
    old=json.loads((root/'qualification-replay.json').read_text(encoding='utf8'))
    raw=old['raw']; claim=old['qualification']['claim_support']['claim']['text']
    action={'action_type':'FETCH_URL','target':raw['canonical_url'],'requested_claim':{'text':claim},'event_context':{'research_date':'2026-12-11'},'provenance_requirements':{'required_role':'PRIMARY'}}
    _,_,v=_classification(raw,action,set(),evidence_store=PilotEvidenceStore.open(root/'capsules'))
    assert v['state']=='VALIDATED_EVIDENCE'
    assert v['source_role_resolution']['publisher_event_relation']=='PUBLISHER_IS_REPORTING_AUTHORITY_FOR_FINDING'
    assert v['event_skeleton']['actor'] is None
    assert v['event_skeleton']['reporting_institution']=='Cour des comptes'


def test_genuine_ministry_integrity_and_provenance_still_unresolved():
    root=common()/'dragon-segma-ministry-diagnostic'
    if not root.exists():pytest.skip('Preserved Ministry original required')
    capsule=next((root/'capsules-network').glob('*.response.json'))
    receipt=json.loads(capsule.read_text(encoding='utf8'))
    body=(root/'capsules-network'/(receipt['artifact_id']+'.body')).read_bytes()
    raw=extract_structured_document(body,content_type='application/pdf',source_url=receipt['final_url'])
    assert raw['structured_fields']['pdf_extraction_integrity']['state']=='UNRESOLVED'
    assert not raw['publication_date'].get('normalized')
    action={'action_type':'FETCH_URL','target':receipt['final_url'],'event_context':{'research_date':'2026-12-11'}}
    v=_classification(raw,action,set())[2]
    assert v['state']=='EXTRACTION_FAILED'
    assert v['reason']=='PDF_NUMERIC_EXTRACTION_UNRESOLVED'


def test_native_role_replay_reverifies_originals():
    raw,action,store=direct_case('court_positive_control')
    action['action_id']='replay-announcement'
    observation={'observed_at':raw['retrieved_at'],'claim':action['requested_claim']['text'],'origin':'www.courdescomptes.ma','source_id':'preserved-announcement','observation_id':'observed-announcement','url':raw['canonical_url'],'title':raw['title'],'extracted_text':raw['text'],
        'content_hash':raw['content_hash'],'extraction_status':'FETCHED','published_at':raw.get('published_at'),
        'publication_date':raw.get('publication_date'),'article_metadata':raw.get('article_metadata'),
        'article_attribution':raw.get('article_attribution'),'content_type':raw.get('content_type'),
        'source_class':'unknown','provenance':{'action_id':action['action_id'],'pilot_capsule':raw['pilot_capsule'],
        'response_body_sha256':raw['response_body_sha256']}}
    replayed,_=replay_exact_source_roles([observation],[action],evidence_store=store)
    assert replayed[0]['validation_state']=='VALIDATED_EVIDENCE'
    assert replayed[0]['source_role_resolution']['issuer_verification']['state']=='VERIFIED'


def test_secondary_original_statement_cannot_gain_issuer_role(tmp_path):
    from dragon.discovery import extract_article_metadata
    import hashlib
    url='https://www.courdescomptes.ma/fixture'
    title='La Cour des comptes publie son rapport annuel'
    text=title+'\nSelon un communiqué externe, cette annonce reprend une déclaration tierce.'
    html=('<meta property="og:site_name" content="Cour des comptes"><h1>'+title+'</h1><p>'+text+'</p>').encode()
    store=PilotEvidenceStore(tmp_path/'capsules')
    reference=store.capture(body=html,requested_url=url,final_url=url,redirects=[],retrieved_at='2026-12-11T00:00:00Z',content_type='text/html',status=200)
    reference=store.bind_extraction(reference,text=text,passages=[{'text':text,'locator':{'paragraph':1}}])
    metadata=extract_article_metadata(html,canonical_url=url)
    raw={'canonical_url':url,'title':metadata['title'],'text':text,'content_hash':hashlib.sha256(text.encode()).hexdigest(),
        'response_body_sha256':hashlib.sha256(html).hexdigest(),'pilot_capsule':reference,'article_metadata':metadata}
    action={'action_type':'FETCH_URL','requested_claim':{'text':title}}
    role=resolve_exact_source_role(raw,action,None,evidence_store=store)
    assert role['evidence_role']!='PRIMARY'
    assert role['issuer_verification']['reason'] in {'THIRD_PARTY_STATEMENT_REQUIRES_ROLE_RESOLUTION','DIRECT_CLAIM_SUPPORT_REQUIRED'}
