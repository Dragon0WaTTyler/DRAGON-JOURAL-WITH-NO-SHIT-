import json,subprocess,shutil
from pathlib import Path
import pytest
from dragon.structured_extraction import _footer_order_correction,extract_structured_document
from dragon.discovery import extract_article_metadata
from dragon.pilot_evidence import PilotEvidenceStore,PilotEvidenceError
from dragon.pilot_qualification import qualify_pilot_evidence


def test_footer_requires_geometry_and_identical_ordered_body():
    assert _footer_order_correction('10\nA 20 MAD B 30 MAD','A 20 MAD B 30 MAD\n10','10')
    assert not _footer_order_correction('10\nA 20 MAD B 30 MAD','A 20 MAD B 30 MAD\n10',None)
    assert not _footer_order_correction('10\nA 20 MAD B 30 MAD','A 30 MAD B 20 MAD\n10','10')
    assert not _footer_order_correction('10\nA 20 MAD','A 21 MAD\n10','10')


def html(date='2026-07-08',identity='https://hcp.ma/report',title='Rapport sur les comptes pour 2024',link='https://hcp.ma/report.pdf',kind='datePublished'):
    return ('<meta property="og:site_name" content="Issuer"><h1>'+title+'</h1><script type="application/ld+json">'+json.dumps({'@type':'WebPage','@id':identity,kind:date})+'</script><a href="'+link+'">PDF</a>').encode()


def test_webpage_date_requires_self_identity_and_publication_kind():
    assert extract_article_metadata(html(),canonical_url='https://hcp.ma/report')['publication_date']['kind']=='PUBLICATION'
    assert extract_article_metadata(html(identity='https://hcp.ma/unrelated'),canonical_url='https://hcp.ma/report')['publication_date']['normalized'] is None
    assert extract_article_metadata(html(kind='dateModified'),canonical_url='https://hcp.ma/report')['publication_date']['kind']!='PUBLICATION'


@pytest.mark.parametrize('change',['unrelated','missing_link','modified','issuer'])
def test_date_inheritance_rejects_unverified_relationship(tmp_path,change):
    store=PilotEvidenceStore(tmp_path/'capsules'); doc=store.capture(body=b'PDF placeholder offline negative',requested_url='https://hcp.ma/report.pdf',final_url='https://hcp.ma/report.pdf',redirects=[],retrieved_at='2026-12-11T00:00:00Z',content_type='application/pdf',status=200)
    text='Issuer\nRapport sur les comptes pour 2024\nJuin 2026';doc=store.bind_extraction(doc,text=text,pages=[{'page':1,'text':text}],passages=[{'text':'Issuer','locator':{'page':1,'line':1}}])
    data=html(title='Other unrelated document' if change=='unrelated' else 'Rapport sur les comptes pour 2024',link='https://hcp.ma/other.pdf' if change=='missing_link' else 'https://hcp.ma/report.pdf',kind='dateModified' if change=='modified' else 'datePublished')
    if change=='issuer':data=data.replace(b'content="Issuer"',b'content="Other authority"')
    parent=store.capture(body=data,requested_url='https://hcp.ma/report',final_url='https://hcp.ma/report',redirects=[],retrieved_at='2026-12-11T00:00:00Z',content_type='text/html',status=200)
    with pytest.raises(PilotEvidenceError): store.linked_publication_date(parent,doc)


def test_real_synthesis_date_integrity_and_native_role(tmp_path):
    common=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve();root=common/'dragon-document-diagnostics'/'c607490ac5fb458f8670d82ff0f677b2'
    if not root.exists():pytest.skip('Real preserved diagnostic required')
    before=json.loads((root/'analysis'/'claim-qualification.json').read_text(encoding='utf8'));parent=next((common/'dragon-source-pilots').glob('7e*'));record=json.loads(next((parent/'records').glob('792*.json')).read_text(encoding='utf8'));store=PilotEvidenceStore(tmp_path/'capsules')
    for directory,reference in [(root/'capsules',before['capsule']),(parent/'capsules',record['raw']['pilot_capsule'])]:
        for f in directory.glob(reference['artifact_id']+'.*'):shutil.copyfile(f,store.root/f.name)
    provenance=store.linked_publication_date(record['raw']['pilot_capsule'],before['capsule']);assert provenance['normalized']=='2026-07-08T11:12:24+00:00'
    raw=extract_structured_document((root/'capsules'/'3e791bdf76e749aca21e283fd4b7c794.body').read_bytes(),content_type='application/pdf',source_url=before['action']['target'])
    assert raw['structured_fields']['pdf_extraction_integrity']['state']=='CONSISTENT'
    assert sum(bool(c['ordering_correction']) for c in raw['structured_fields']['pdf_extraction_integrity']['pages'])==13
    raw.update(pilot_capsule=before['capsule'],title=provenance['document_title'],published_at=provenance['normalized'],publication_date=provenance,article_metadata={'publisher':provenance['publisher']})
    decision=qualify_pilot_evidence(raw,before['action'],store)
    assert decision['claim_support']['support_type']=='DIRECT_SUPPORT'
    assert decision['eligible'] and decision['state']=='QUALIFIED'
    native=decision['native_validation']
    role=native['source_role_resolution']
    assert role['evidence_role']=='PRIMARY'
    assert role['publisher_event_relation']=='PUBLISHER_IS_REPORTING_AUTHORITY_FOR_FINDING'
    assert role['reporting_institution']=='Cour des comptes'
    assert native['event_skeleton']['actor'] is None
    assert native['event_skeleton']['reporting_institution']=='Cour des comptes'
    assert native['event_skeleton']['reported_finding']==before['action']['requested_claim']['text']
    raw['source_class']='primary'  # A caller's role label cannot establish issuer/event identity.
    assert qualify_pilot_evidence(raw,before['action'],store)['eligible']
    raw['article_metadata']['publisher']={'name':'Incorrect issuer'}
    assert not qualify_pilot_evidence(raw,before['action'],store)['eligible']
    # The role is tied to the publisher and report identity revalidated from
    # the linked page and sealed PDF, not a title or caller-supplied role label.
    raw['article_metadata']['publisher']=provenance['publisher']
    raw['title']='Secondary article reproducing an official audit finding'
    raw['article_metadata']['jsonld_article_types']=['NewsArticle']
    assert not qualify_pilot_evidence(raw,before['action'],store)['eligible']
    raw['title']=provenance['document_title']
    raw['article_metadata'].pop('jsonld_article_types')
    raw['publication_date']['document_title']='Unrelated institutional document'
    assert not qualify_pilot_evidence(raw,before['action'],store)['eligible']
    raw['publication_date']=provenance
    raw['requested_claim']={'text': before['action']['requested_claim']['text']+' and the Court ordered SEGMA to repay the funds'}
    assert not qualify_pilot_evidence(raw,before['action'],store)['eligible']
    original=json.loads((root/'analysis'/'07b509407ce94fb68726c30556153d92.production.json').read_text(encoding='utf8'));check=original['structured_fields']['pdf_extraction_integrity']['pages'][31];plain=original['structured_fields']['pdf_pages'][31]['text']
    assert not _footer_order_correction(plain,check['layout_text'],'6')
