"""Offline fixture proof: normal research stages and editorial validators, no AI calls."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from jsonschema import ValidationError

from scripts.codex_editorial_handoff import exchange
from dragon.config import load_local_config
from dragon.editorial_functions import classify_event_functions
from dragon.pipeline import build_stage_definitions
from dragon.providers import LocalCommandEditorialProvider, SECTION_HEADINGS, editorial_provider_from_config
from dragon.stages import StageContext
from dragon.state import atomic_write_json, sha256_file
from test_v5_provider_seed_acceptance import _nine_section_seed, _source, _candidate, DATE, ROOT


def submit(directory, operation, payload, response):
    with pytest.raises(ValueError, match='EDITORIAL_HANDOFF_REQUIRED') as caught:
        exchange(directory, operation, payload)
    request_path = Path(str(caught.value).split(': ', 1)[1])
    prepared = json.loads(request_path.read_text(encoding='utf-8'))
    # Populate only nullable/irrelevant fields demanded by the existing strict schema.
    def fill(value, schema):
        if value is None:
            if schema.get('type') == 'array':
                return []
            return None
        if isinstance(value, dict):
            return {key: fill(value.get(key), spec) for key, spec in schema['properties'].items()}
        if isinstance(value, list):
            return [fill(item, schema['items']) for item in value]
        return value
    response = fill(response, json.loads(prepared['schema_text']))
    atomic_write_json(request_path.with_name('response.json'), {
        'request_sha256': request_path.parent.name,
        'provenance': {'kind': 'OFFLINE_FIXTURE', 'evidence': 'tests/test_codex_editorial_handoff.py; reserved .example sources; no real reporting'},
        'response': response,
    })
    return exchange(directory, operation, payload)


def test_handoff_rejects_stale_response_and_changed_request(tmp_path):
    p = LocalCommandEditorialProvider(('unused',))
    payload = p.research_payload(DATE)
    with pytest.raises(ValueError, match='EDITORIAL_HANDOFF_REQUIRED'):
        exchange(tmp_path, 'research', payload)
    request = next(tmp_path.rglob('request.json'))
    atomic_write_json(request.with_name('response.json'), {'request_sha256': '0'*64})
    with pytest.raises(ValueError, match='HANDOFF_RESPONSE_REQUEST_MISMATCH'):
        exchange(tmp_path, 'research', payload)
    request.write_text('{}')
    with pytest.raises(ValueError, match='HANDOFF_REQUEST_CHANGED'):
        exchange(tmp_path, 'research', payload)


def test_arabic_handoff_with_cp1252_default(tmp_path, monkeypatch):
    read_text = Path.read_text

    def windows_default(path, encoding=None, errors=None, **kwargs):
        return read_text(path, encoding=encoding or 'cp1252', errors=errors, **kwargs)

    monkeypatch.setattr(Path, 'read_text', windows_default)
    assert len(run_fixture(tmp_path)['stages']) == 16


def test_handoff_healthcheck_cannot_qualify_unattended(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT/'scripts/codex_editorial_handoff.py'),
        '--handoff-directory', str(tmp_path), '--operation', 'healthcheck'], capture_output=True, text=True)
    assert result.returncode == 1
    assert 'INTERACTIVE_HANDOFF_NOT_UNATTENDED' in result.stderr
    assert not result.stdout


def test_handoff_requires_provenance_and_rejects_invalid_schema(tmp_path):
    payload = LocalCommandEditorialProvider(('unused',)).research_payload(DATE)
    with pytest.raises(ValueError, match='EDITORIAL_HANDOFF_REQUIRED'):
        exchange(tmp_path, 'research', payload)
    request = next(tmp_path.rglob('request.json'))
    response = {'request_sha256': request.parent.name, 'response': {}}
    atomic_write_json(request.with_name('response.json'), response)
    with pytest.raises(ValueError, match='HANDOFF_PROVENANCE_REQUIRED'):
        exchange(tmp_path, 'research', payload)
    response['provenance'] = {'kind': 'OFFLINE_FIXTURE', 'evidence': 'invalid-response test'}
    atomic_write_json(request.with_name('response.json'), response)
    with pytest.raises(ValidationError):
        exchange(tmp_path, 'research', payload)
    # A changed request cannot accidentally consume an earlier response.
    with pytest.raises(ValueError, match='EDITORIAL_HANDOFF_REQUIRED'):
        exchange(tmp_path, 'research', {**payload, 'edition_date': '2099-12-30'})


def run_fixture(root):
    """Also callable to retain the complete proof beneath ignored tools/."""
    shutil.copytree(ROOT/'config', root/'config')
    seed = _nine_section_seed()
    for source in seed['sources']:
        source['origin'] = source['publisher']
    # Three distinct world fixtures complete the inherited breadth requirements.
    for section_id in ('world', 'africa_sahel', 'filastin_middle_east'):
        primary = section_id+'-primary'
        source = _source(primary, 'official', section_id+'.official.example')
        source['origin'] = source['publisher']
        independent = _source(section_id+'-independent', 'independent', section_id+'.news.example')
        independent['origin'] = independent['publisher']
        seed['sources'].extend([source, independent])
        section = next(s for s in seed['sections'] if s['section_id'] == section_id)
        candidate = _candidate(section_id+'-recovery', primary, primary, 1)
        candidate['title'] = {'world': 'Distinct world recovery event', 'africa_sahel': 'Distinct Sahel recovery event', 'filastin_middle_east': 'Distinct Middle East recovery event'}[section_id]
        candidate['independent_evidence_source_ids'] = [independent['id']]
        candidate['discovery_source_ids'] = [primary]
        candidate['verification_source_ids'] = [primary, independent['id']]
        candidate.pop('evidence_eligibility')
        # Both candidates reference explicit primary and independent fixture records.
        section.update(status='ACTIVE', candidates=[candidate, {**deepcopy(candidate), 'id':candidate['id']+'-alt','rank':2}],
            selected_candidate_id=candidate['id'], selection_reason='بذرة اختبار لاستكمال الدليل المستقل', no_news_reason=None, fallback_action=None)
    for source in seed['sources']:
        source['claim_supported'] = 'المادة اختبارية ولا تمثل أخبارا حقيقية'
    for section in seed['sections']:
        for candidate in section.get('candidates', []):
            candidate.pop('evidence_eligibility', None)
    # Preserve explicit hard-target decisions required by the shared Codex schema.
    seed['hard_target_results'] = [dict(target_id=t, status='NO_QUALIFYING_CANDIDATE_FOUND',
        search_intent='Offline fixture search only', search_attempts=[{'query':'fixture', 'purpose':'offline test'}],
        candidate_matches=[], no_qualifying_reason='Fixture has no live discovery')
        for t in ('HARD:ACCOUNTABILITY','HARD:SERVICE')]

    class FixtureHandoffProvider(LocalCommandEditorialProvider):
        def _invoke(self, operation, payload):
            if operation == 'research':
                submit(root/'handoff', operation, payload, seed)
                return super()._invoke(operation, payload)
            decisions = []
            for section in payload['research']['sections']:
                key = section['section_id']
                heading = dict(SECTION_HEADINGS)[key]
                if section['status'] != 'ACTIVE':
                    decisions.append(dict(section_id=key, section=heading, status='SKIPPED', skip_reason='لا توجد مادة مؤهلة في أدلة الاختبار لهذا القسم.'))
                    continue
                selected = next(c for c in section['candidates'] if c['id'] == section['selected_candidate_id'])
                ids = selected['verification_source_ids']
                # Length fixture explicitly describes test behavior; no reported facts.
                paragraph = 'هذه مادة اختبار محلية تستخدم أدلة مصطنعة على نطاقات محجوزة ولا تصف أحداثا حقيقية. يختبر النص انتقال القرار التحريري مع بقاء التحقق والحساب والتنفيذ داخل البرنامج. لا يجوز نشر هذا المحتوى بوصفه تغطية صحفية.'
                decisions.append(dict(id=key+'-article', section_id=key, section=heading, status='ACTIVE',
                    headline='اختبار تحريري لقسم '+heading, standfirst='أدلة اصطناعية موضحة لا تمثل أخبارا حقيقية للنشر.',
                    byline='تحرير: DRAGON', body=[paragraph for _ in range(12)], source_ids=ids,
                    research_candidate_id=selected['id'], story_key=key+'-fixture', story_type='NEWS',
                    claims=[dict(text='المادة اختبارية ولا تمثل أخبارا حقيقية', claim_type='general', classification='FACT',
                        source_ids=ids, attribution='سجل الأدلة الاصطناعي', material=True)],
                    editorial_elements={k:'نص اختباري صريح لا يضيف وقائع إلى الأدلة.' for k in
                        ('lead','nut_graf','verified_facts','context','uncertainty','consequences','next_steps')}))
            submit(root/'handoff', operation, payload, {'articles':decisions})
            return super()._invoke(operation, payload)

    configured = editorial_provider_from_config(load_local_config(ROOT), require_proven=False)
    from dataclasses import fields, replace
    provider = FixtureHandoffProvider(**{f.name:getattr(configured,f.name) for f in fields(configured)})
    provider = replace(provider, capture_directory=root/'capture', command=(sys.executable,
        str(ROOT/'scripts/codex_editorial_handoff.py'), '--handoff-directory', str(root/'handoff')))
    packet = provider.research(DATE)
    # Fixture evidence annotations are LOCAL enrichment, never provider fields.
    # These are simulated exact-page records, the same explicit fixture boundary
    # used by test_v5_provider_seed_acceptance._nine_section_seed.
    for section in packet['sections']:
        for candidate in section.get('candidates', []):
            candidate['editorial_functions'] = classify_event_functions(
                title=candidate['title'], facts=candidate['facts'],
                evidence_source_ids=candidate['verification_source_ids'], exact_page_validated=True)
    class ExactFixtureAdapter:
        calls = 0
        def execute(self, action):
            self.calls += 1
            candidate = action.get('recovery_candidate_id')
            if not candidate:
                return [{'result_type':'DEAD_END', 'reason':'OFFLINE_FIXTURE_NO_OTHER_RESULT'}]
            return [dict(url='https://independent.example/'+candidate, title='Independent recovery report '+candidate,
                source_class='independent', claim='Independent exact-page recovery evidence.', published_at=DATE,
                retrieved_at=DATE+'T08:00:00+00:00', content_hash=__import__('hashlib').sha256(candidate.encode()).hexdigest(),
                verification_provenance='FIXTURE_VERIFIED_EXACT_PAGE')]
    adapter = ExactFixtureAdapter()
    definitions = {s.name:s for s in build_stage_definitions(provider, seed_research_packet=packet,
        research_adapter=adapter, offline_replay=True)}
    context = StageContext(root, DATE, root/'run', root/'edition', 1)
    executed = []
    for name in ('source_monitoring','research','source_intelligence','research_planning','deep_research',
                 'deep_research_execution','research_recovery','article_generation','claim_evidence_graph',
                 'media_critic','science_integrity','investigation_engine','adversarial_review','factcheck',
                 'chief_editor','arabic_language_qa'):
        result = definitions[name].runner(context)
        assert definitions[name].validator(context,result) == []
        executed.append(name)
    assert adapter.calls > 0
    receipt = dict(scope='OFFLINE_FIXTURE_ONLY', production_owner='Windows', production_status='PRODUCTION_BLOCKED',
        unattended_qualified=False, live_provider_calls=0, fixture_adapter_calls=adapter.calls, stages=executed,
        evidence='Generated reserved-domain fixtures in tests/test_codex_editorial_handoff.py; exact-page metadata is simulated, not fetched',
        artifacts={str(p.relative_to(root)):sha256_file(p) for p in sorted(root.rglob('*.json'))})
    atomic_write_json(root/'receipt.json',receipt)
    return receipt


def test_complete_offline_handoff_through_existing_stages(tmp_path):
    assert len(run_fixture(tmp_path)['stages']) == 16
