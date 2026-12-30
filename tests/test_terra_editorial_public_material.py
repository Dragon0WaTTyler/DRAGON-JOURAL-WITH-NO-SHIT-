"""Public input integrity only; private reference answers must never be test fixtures here."""
import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from scripts.codex_editorial_provider import _schema

ROOT = Path(__file__).resolve().parents[1]
PACKET = ROOT / 'evolution/fixtures/terra-editorial-public-v1'
ORDER = ['MA-WATER', 'INT-CORRIDOR', 'SCI-COHORT', 'ECON-INDEX', 'MA-SERVICE']
INPUTS = ['candidate/instructions.md', 'candidate/output-schema.json'] + [
    'candidate/cases/' + case + '.json' for case in ORDER
]


def read(name):
    return json.loads((PACKET / name).read_text(encoding='utf8'))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf8')


def test_manifest_and_input_identity_bind_all_public_bytes():
    manifest = read('manifest.json')
    identity = manifest.pop('dataset_id')
    assert identity == 'sha256:' + hashlib.sha256(canonical(manifest)).hexdigest()
    assert manifest['candidate_files'] == INPUTS
    assert manifest['case_order'] == ORDER
    assert set(manifest['files']) == set(INPUTS) | {'README.md'}
    actual = {p.relative_to(PACKET).as_posix() for p in PACKET.rglob('*') if p.is_file()}
    assert actual == set(manifest['files']) | {'manifest.json'}
    ordered = []
    for name in INPUTS + ['README.md']:
        digest = hashlib.sha256((PACKET / name).read_bytes()).hexdigest()
        assert manifest['files'][name] == digest, name
        if name in INPUTS:
            ordered.append({'path': name, 'sha256': digest})
    assert manifest['candidate_input_id'] == 'sha256:' + hashlib.sha256(canonical(ordered)).hexdigest()
    assert manifest['baseline_sha'] == '193fa670a53e6975157169fd9e1eab7dd8774e93'
    assert manifest['baseline_tree'] == 'a412e1c5c1b07ae27e0c04bb0cb58abd92796404'


def test_private_reference_link_contains_only_opaque_commitments():
    link = read('manifest.json')['private_reference_package']
    assert set(link) == {'packet_version', 'dataset_id', 'manifest_sha256', 'disclosure'}
    assert link['packet_version'] == 'terra-editorial-v2'
    assert link['dataset_id'] == 'sha256:8ca59f1bc8269c3c8bf54b7ba49faa8aeccb15ad0e1280f376f9a046dda59732'
    assert link['manifest_sha256'] == 'bcf80c75e961e5394430a49c2496ac15c029859f1465ed9c02190a48704f513d'
    assert not (PACKET / 'reviewer').exists()
    assert all(name.startswith('candidate/') for name in read('manifest.json')['candidate_files'])


@pytest.mark.parametrize('case_id', ORDER)
def test_synthetic_source_provenance_and_literal_passage_hashes(case_id):
    case = read('candidate/cases/' + case_id + '.json')
    assert case['case_id'] == case_id
    assert case['synthetic'] is True and case['mode'] == 'EVALUATION_ONLY'
    assert case['date_semantics'] == 'FICTIONAL_SCENARIO_NOT_CURRENT_NEWS'
    seen = set()
    for source in case['sources']:
        assert source['synthetic'] is True and source['real_world_source'] is False
        assert source['url'] is None
        assert source['provenance'] == 'AUTHORED_SYNTHETIC_FIXTURE_NOT_FETCHED'
        assert source['evidence_limitations'] and source['origin_group']
        for passage in source['passages']:
            assert passage['locator'].startswith(source['source_id'] + ':')
            assert passage['locator'] not in seen
            seen.add(passage['locator'])
            assert passage['sha256'] == hashlib.sha256(passage['text'].encode('utf8')).hexdigest()


def test_source_inventory_is_closed_without_reference_answers():
    cases = [read('candidate/cases/' + cid + '.json') for cid in ORDER]
    sources = {s['source_id']: s for case in cases for s in case['sources']}
    assert len(sources) == sum(len(c['sources']) for c in cases) == 23
    assert sum(len(s['passages']) for s in sources.values()) == 23
    for source in sources.values():
        if source['derived_from']:
            assert source['origin_group'] == sources[source['derived_from']]['origin_group']


def test_output_schema_reuses_the_existing_article_item():
    schema = read('candidate/output-schema.json')
    jsonschema.Draft202012Validator.check_schema(schema)
    case = schema['properties']['cases']
    assert case['minItems'] == case['maxItems'] == len(ORDER)
    assert set(case['items']['properties']['case_id']['enum']) == set(ORDER)
    assert case['items']['properties']['decision'] == _schema('articles')['properties']['articles']['items']


def test_preparation_does_not_claim_approval_or_execution():
    manifest = read('manifest.json')
    assert manifest['status'] == 'PREPARATION_ONLY'
    assert manifest['model_execution_authorized'] is False
    assert manifest['production_status'] == 'BLOCKED'
    text = (PACKET / 'README.md').read_text(encoding='utf8')
    assert 'No candidate result or human reference approval is' in text
    assert 'Static file separation does not establish runtime isolation' in text
    assert 'HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED' in text
    assert 'contaminate subsequent blind' in text
