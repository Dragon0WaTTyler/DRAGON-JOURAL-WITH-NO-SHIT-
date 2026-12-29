"""Offline regression verification against immutable captured acceptance inputs.

This is never an acceptance entrypoint. New code is expected to differ from
the frozen run; neither replay output nor copied material is live evidence.
"""
from argparse import ArgumentParser
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
from unittest.mock import patch


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--audit-directory', type=Path, required=True)
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args()
    audit, output = args.audit_directory.resolve(), args.output_directory.resolve()
    data = read(audit / 'audit-data.json')
    run = Path(data['run']).resolve()
    if output == audit or audit in output.parents or output == run or run in output.parents:
        raise ValueError('Verification output must be separate from historical artifacts')
    original_hashes = read(audit / 'historical-input-hashes.json')
    assert len(original_hashes) == 67 and hashes(run) == original_hashes
    code_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(code_root))
    from dragon.deep_research_executor import replay_exact_source_roles, _breadth_event_queries, schedule_research_actions, RoundActionBudget
    from dragon.hard_acquisition import HardAcquisition, CAPACITY_BLOCK
    from dragon.provider_research_acceptance import acquisition_metrics
    from dragon.providers import LocalCommandEditorialProvider
    from dragon.research_finality import build_research_finality

    denied = []
    def forbid(*arguments, **kwargs):
        denied.append('FORBIDDEN_EXTERNAL_EXECUTION')
        raise AssertionError('Offline verification attempted network/provider execution')

    with patch.object(socket.socket, 'connect', forbid), patch.object(socket.socket, 'connect_ex', forbid), \
         patch.object(socket, 'getaddrinfo', forbid), patch.object(LocalCommandEditorialProvider, '_invoke', forbid), \
         patch.object(subprocess, 'Popen', forbid):
        reports = [read(run / 'deep-research' / name) for name in ('execution-report.json', 'epoch-1-execution-report.json')]
        finality = read(run / 'research-recovery/finality.json')
        packet = read(run / 'research/recovered-research-packet.json')
        normalized = read(run / 'provider-research/normalized-research-packet.json')
        actions = [deepcopy(item['action']) for item in data['actions']]
        pages = [deepcopy(item['observation']) for item in data['pages']]
        recorded = acquisition_metrics(reports)['counts']
        by_url = {s['url']:s for s in normalized['sources']}
        # Restore only recorded source-specific targets omitted by old code.
        # These targets remain explicitly unverified, with no translation.
        for action in actions:
            source = by_url.get(action.get('provider_supplied_url'))
            if source:
                action['requested_claim'] = {'text':source.get('claim_supported'), 'source_id':source['id'],
                    'candidate_id':action.get('provider_candidate_id'), 'language':source.get('claim_language'),
                    'provenance':'PROVIDER_REQUESTED_UNVERIFIED'}
        replayed, patches = replay_exact_source_roles(pages, actions)
        repeated, repeated_patches = replay_exact_source_roles(pages, actions)
        assert replayed == repeated and patches == repeated_patches
        after = acquisition_metrics([{'jobs':[{'observations':replayed, 'source_packet_patch':{'sources':patches}}]}])['counts']
        assert recorded['successfully_acquired_pages'] == after['successfully_acquired_pages'] == 8
        assert not patches and after['potential_primary_evidence'] == after['validated_evidence'] == 0
        audit_pdf = next(o for o in replayed if o['provenance']['action_id'] == 'ACT-09A69D3A0669')
        assert audit_pdf['page_type'] == 'REPORT_DETAIL' and audit_pdf['published_at'] is None
        replanned = build_research_finality(packet, **deepcopy(finality['inputs']))
        # New temporal/route requests cannot be claimed executed by old run
        # receipts. Inspect accounting separately against the sealed requests,
        # using an offline-only injection; production validation is unchanged.
        def recorded_plan(job, *args, **kwargs):
            return [deepcopy(a) for lane in finality['lanes'].values() for a in lane['required_actions']
                    if a['job_id'] == job['job_id']]
        with patch('dragon.research_finality.plan_research_actions', side_effect=recorded_plan):
            rebuilt = build_research_finality(packet, **deepcopy(finality['inputs']))
            assert rebuilt == build_research_finality(packet, **deepcopy(finality['inputs']))
        service = rebuilt['lanes']['SERVICE']
        assert service['action_counts']['required'] == service['action_counts']['executed'] == 6
        assert service['action_counts']['missing'] == service['minimum_remaining_required_actions'] == 0
        assert service['state'] == 'UNRESOLVED' and not rebuilt['editorial_handoff_eligible']
        receipt = deepcopy(finality['inputs']['epochs'][-1]['execution']['round_execution_budget']['hard_acquisition'])
        failed = next(a for a in actions if a['action_id'] == 'ACT-DFE3797123DD')
        acquisition = HardAcquisition(('ACCOUNTABILITY','SERVICE'), receipt=receipt)
        recorded_transition = receipt['transport_failure_transitions'][0]
        assert recorded_transition['promoted_action_ids'] == ['ACT-6205824C1243']
        assert recorded_transition['remaining_capacity'] == 0
        assert acquisition.check_capacity(0) == CAPACITY_BLOCK and acquisition.minimum() == 3
        fallback = next(a for a in acquisition.actions() if a['action_id'] == 'ACT-6205824C1243')
        budget = RoundActionBudget(8, [fallback], acquisition=acquisition.report(),
                                  mandatory_lanes=('ACCOUNTABILITY','SERVICE'), remaining_total_actions=0)
        assert not budget.admit(fallback) and not budget.executed
        transition = {'recorded_transition':recorded_transition, 'current_minimum':acquisition.minimum(),
                      'current_admission':'BLOCKED_INSUFFICIENT_CAPACITY', 'fallback_executed':False,
                      'current_budget_deferred_reason':budget.deferred[-1]['reason']}
        # A different order of the same captured qualification inputs cannot
        # establish new retrieval outcomes or make an unfetched alternative valid.
        initial = [item['action'] for item in data['actions'] if item['epoch'] == 0]
        pending = sorted((deepcopy(item['action']) for item in data['actions'] if item['epoch'] == 1),
                         key=lambda a:(a.get('lead_origin') != 'PROVIDER_EXACT', a['action_id']))
        parent_actions = {o['observation_id']:o['provenance']['action_id']
                          for report in reports for job in report['jobs'] for o in job.get('observations', [])}
        order, done = initial[:], {a['action_id'] for a in initial}
        while pending:
            next_action = next(a for a in pending if not a.get('originating_observation_id')
                               or parent_actions.get(a['originating_observation_id']) in done)
            order.append(next_action)
            done.add(next_action['action_id'])
            pending.remove(next_action)
        page_by_action = {o['provenance']['action_id']:o for o in pages}
        ordered_pages = [page_by_action[a['action_id']] for a in order if a['action_id'] in page_by_action]
        alternative, alternative_patches = replay_exact_source_roles(ordered_pages, actions)
        assert {o['observation_id']:o for o in alternative} == {o['observation_id']:o for o in replayed}
        assert alternative_patches == patches
        assert len(order[:8]) == len(order[8:]) == 8
        assert {a['action_id'] for a in order[:8]} == set(receipt['core_action_ids'])
        alternatives = {'mode':'COPIED_CANDIDATE_FIRST_ORDER_AND_QUALIFICATION', 'same_16_actions':len(order) == 16,
            'action_order':[a['action_id'] for a in order], 'core_actions_preserved':8,
            'per_round_cap':8, 'total_cap':16, 'dependencies_preserved':True,
            'per_lane_consumption_unchanged':True,
            'validated_source_patches':len(alternative_patches), 'improvement_demonstrated':False,
            'full_executor_transport_counterfactual':False, 'optimization_adopted':False}
        state = read(run / 'deep-research/state.json')
        temporal_changes, route_checks = [], []
        for job in state['jobs']:
            for need in job.get('recovery_needs', []):
                if need.get('target_editorial_function') not in {'ACCOUNTABILITY','SERVICE'}:
                    continue
                strategies = _breadth_event_queries(job, need, month='2026-10', primary_language='ar', alternate_language='fr', route=None)
                for strategy in strategies:
                    if strategy.get('fallback_query'):
                        assert 'September 2026' not in strategy['fallback_query']
                        temporal_changes.append(strategy['fallback_query'])
                    if strategy.get('action_type') == 'FETCH_CONFIGURED_SOURCE':
                        assert strategy['target'] == strategy['source_route']['url']
                        route_checks.append({'target':strategy['target'], 'route_id':strategy['source_route'].get('route_id')})
        config = finality['inputs']['config']
        schedules = []
        for jobs in (state['jobs'], list(reversed(state['jobs']))):
            schedule = schedule_research_actions(deepcopy(jobs), config, mandatory_lanes=('ACCOUNTABILITY','SERVICE'),
                                                  acquisition_receipt={}, remaining_total_actions=16)
            assert len(schedule['actions']) <= 8
            assert schedule['budget_allocation']['budget_increased'] is False
            schedules.append([a['action_id'] for a in schedule['actions']])
        assert set(schedules[0]) == set(schedules[1])
        assert not denied
        result = {'mode':'OFFLINE_REMEDIATION_VERIFICATION_NOT_LIVE_ACCEPTANCE',
            'provider_calls':0, 'research_searches':0, 'network_calls':0, 'live_acceptances':0,
            'historical_run_id':run.name, 'recorded_counts':recorded, 'replayed_counts':after,
            'deterministic_qualification_replay':True,
            'page_differences':[{'action_id':o['provenance']['action_id'], 'old_page_type':o['page_type'],
                'new_page_type':n['page_type'], 'old_blocker':(o.get('post_fetch_qualification') or {}).get('first_blocking_reason'),
                'new_blocker':n['post_fetch_qualification']['first_blocking_reason'],
                'new_publication_date':n['publication_date'], 'new_role':n['source_role_resolution']['evidence_role']}
                for o,n in zip(pages,replayed)],
            'finality':{'before':{k:v['state'] for k,v in finality['lanes'].items()},
                'after':{k:v['state'] for k,v in rebuilt['lanes'].items()},
                'service_action_counts':service['action_counts'], 'service_lane_minimum':service['minimum_remaining_required_actions'],
                'shared_capacity_blocker':service['shared_capacity_blocker'], 'editorial_handoff_eligible':False},
            'new_code_replans_historical_requests':{k:{'state':v['state'], 'action_counts':v['action_counts'],
                'unexecuted_new_request_ids':v['missing_action_ids']} for k,v in replanned['lanes'].items()},
            'finality_accounting_counterfactual_uses_frozen_recorded_requests':True,
            'recorded_zero_capacity_fallback_replay':transition, 'tls_trigger':'UNRESOLVED',
            'alternative_qualification_order':alternatives, 'input_order_fairness_invariant':True,
            'new_initial_scheduled_action_ids':schedules[0], 'temporal_queries':temporal_changes,
            'route_target_checks':route_checks, 'historical_file_count':67,
            'historical_hashes_unchanged':hashes(run) == original_hashes}
    assert result['historical_hashes_unchanged']
    output.mkdir(parents=True, exist_ok=True)
    (output / 'offline-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({k:result[k] for k in ('recorded_counts','replayed_counts','finality','historical_hashes_unchanged')},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
