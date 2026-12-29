"""Genuine response bytes; offline transport is replay infrastructure only."""
import json
import socket
import subprocess
from pathlib import Path

import pytest
import yaml
from dragon.deep_research import create_lead, start_research_job, load_deep_research_config
from dragon.deep_research_executor import create_research_action, execute_research_round
from dragon.discovery import FetchResponse
from dragon.pilot_adapter import PilotResearchAdapter
from dragon.pilot_evidence import PilotEvidenceStore, PilotEvidenceError
from dragon.provider_targeting import build_research_targeting
from dragon.research_finality import build_research_finality


def run_captured_pipeline(tmp_path, monkeypatch, start_index=0, claim_question=False):
    def forbidden(*args, **kwargs):
        raise AssertionError('Network forbidden in captured replay')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    common=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve()
    root=common/'dragon-direct-source-diagnostic'
    if not root.exists(): pytest.skip('Preserved genuine responses required')
    records=json.loads((root/'records.json').read_text(encoding='utf8'))
    originals=PilotEvidenceStore.open(root/'capsules')
    replay_store=PilotEvidenceStore(tmp_path/'capsules')
    by_url={r['url']:r for r in records}
    calls=[]
    class Transport:
        store=replay_store
        def fetch(self,url,timeout,maximum):
            calls.append(url)
            if url not in by_url:
                from dragon.discovery import DiscoveryError
                raise DiscoveryError('REPLAY_RESPONSE_UNAVAILABLE',url)
            record=by_url[url]
            receipt,body=originals.verify_capture(record['capsule'])
            assert len(body)<=maximum
            ref=replay_store.capture(body=body,requested_url=url,final_url=receipt['final_url'],
                redirects=receipt['redirects'],retrieved_at=receipt['retrieved_at'],
                content_type=receipt['content_type'],status=receipt['status'])
            return FetchResponse(receipt['final_url'],receipt['status'],receipt['content_type'],body,0),ref,[]
    class Adapter(PilotResearchAdapter):
        store=replay_store
    config=load_deep_research_config(Path('config/deep-research.yaml'))
    lead=create_lead(desk='investigations',topic='Institutional annual report and public accountability',
        discovery_source={'url':records[start_index]['url']},observed_at='2026-12-11T14:22:10+00:00',reason_interesting='Captured institutional publication replay')
    job=start_research_job(lead,config,budget_class='STANDARD')
    action=create_research_action(job,job['branches'][0],action_type='FETCH_URL',target=records[start_index]['url'],
        query_strategy={'query':'rapport annuel accountability','intent':'CAPTURED_REPLAY','variant':'DIRECT_LISTING'})
    action.update(target_editorial_function='ACCOUNTABILITY',event_context={'research_date':'2026-12-11'})
    if start_index==0:
        registry=yaml.safe_load(Path('config/source-coverage.yaml').read_text(encoding='utf8'))
        route=next(r for r in registry['institution_routes'] if r['route_url']==records[start_index]['url'])
        action.update(discovery_only=True,source_route={**route,'url':route['route_url']})
    if claim_question:
        # Explicit operator question from the preserved diagnostic, never a
        # support verdict or provider-generated research record.
        questions=json.loads((root/'qualification.json').read_text(encoding='utf8'))
        action['requested_claim']={'text':next(q['claim'] for q in questions
            if q['category']=='court_linked_document' and q.get('claim'))}
    execution=execute_research_round(job,Adapter(Transport()),config,actions=[action])
    packet={'edition_date':'2026-12-11','sources':execution['source_packet_patch'].get('sources',[]),'sections':[]}
    targeting=build_research_targeting('2026-12-11',{'coverage_rules':[{'id':'accountability_and_service','minimum_active':2,'sections':['investigations','service']}]})
    finality=build_research_finality(packet,targeting=targeting,epochs=[{'epoch':0,'execution':{'jobs':[execution]}}],config=config,closed_at='2026-12-11T15:00:00+00:00')
    report={'start':records[start_index]['url'],'calls':calls,'actions':execution['actions'],
        'observations':execution['observations'],'source_packet_patch':execution['source_packet_patch'],'finality':finality,
        'operator_claim_question':claim_question,'replay_capsule_directory':str(replay_store.root)}
    for child in execution['actions']:
        if (child.get('target') or '').endswith('RA-2025-2026_CP_FR.pdf'):
            obs=next(o for o in execution['observations'] if o.get('url')==child['target'])
            reference=obs['provenance']['pilot_capsule']
            try:
                report['automatic_linked_provenance']=replay_store.linked_publication_date(child['publication_parent_reference'],reference)
            except PilotEvidenceError as exc:
                report['automatic_linked_provenance_failure']=str(exc)
    return report


def test_genuine_listing_native_pipeline(tmp_path,monkeypatch):
    report=run_captured_pipeline(tmp_path,monkeypatch)
    print(json.dumps({'calls':report['calls'],'observations':[{k:o.get(k) for k in ['url','validation_state','listing_resolution_state','selected_target','artifact_candidates']} for o in report['observations']]},ensure_ascii=True))
    assert report['calls']
    assert report['calls'][1].endswith('RA-2025-2026_CP_FR.pdf')
    assert report['automatic_linked_provenance_failure']=='PUBLICATION_DOCUMENT_IDENTITY_UNRESOLVED'
    assert all(o.get('validation_state')!='VALIDATED_EVIDENCE' for o in report['observations'])
    assert report['finality']['research_finality']=='BLOCKED'
    out=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve()/'dragon-native-pipeline-replay'
    out.mkdir(exist_ok=True)
    (out/'listing.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')


def test_genuine_publication_navigation_pipeline(tmp_path,monkeypatch):
    report=run_captured_pipeline(tmp_path,monkeypatch,start_index=1)
    print(json.dumps({'calls':report['calls'],'observations':[{k:o.get(k) for k in ['url','validation_state','listing_resolution_state','selected_target']} for o in report['observations']]},ensure_ascii=True))
    assert report['finality']['research_finality']=='BLOCKED'
    assert report['automatic_linked_provenance']['cover_document_date']['normalized']=='2026-12-08'
    assert all(o.get('validation_state')!='VALIDATED_EVIDENCE' for o in report['observations'])
    out=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve()/'dragon-native-pipeline-replay'
    out.mkdir(exist_ok=True)
    (out/'publication.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')


def test_operator_question_uses_automatic_parent_handoff(tmp_path,monkeypatch):
    report=run_captured_pipeline(tmp_path,monkeypatch,start_index=1,claim_question=True)
    document=next(o for o in report['observations'] if (o.get('url') or '').endswith('RA-2025-2026_CP_FR.pdf'))
    assert document['validation_state']=='VALIDATED_EVIDENCE'
    assert document['source_role_resolution']['evidence_role']=='PRIMARY'
    assert document['published_at']=='2026-12-08T16:05:58+00:00'
    assert len(report['source_packet_patch']['sources'])==1
    assert document['source_role_resolution']['issuer_verification']['publication_provenance']['cover_document_date']['normalized']=='2026-12-08'
    assert report['finality']['research_finality']=='BLOCKED'
    out=Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip()).resolve()/'dragon-native-pipeline-replay'
    out.mkdir(exist_ok=True)
    (out/'operator-question.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
