"""Replay actual v29 lifecycle and execution permissions, including cleanup."""
from pathlib import Path

from tools.serve_ops import contracts
from tools.serve_soak import managed_plan as binding
from tools.serve_soak.native_contract import require, same_record
from tools.serve_soak.native_observations import records, timestamp

RECORDS = ('before.json', 'managed-init.json', 'managed-publish.json', 'owner.json',
           'admission.jsonl', 'executions.jsonl', 'generation-check-metrics.json',
           'managed-stop.json', 'managed-status.json', 'cleanup.json',
           'outer-recovery.json', 'client-usage.json', 'service.log')


def verify_executions(events, initial, lease_start):
    event = next(events, None)
    require(event and event['model'] is event['permitted'] is True and
            event['probe'] is event['worker'] is False and
            (event['pid'], event['ticks']) ==
            (initial['model_pid'], initial['model_start_ticks']) and
            (event['parent'], event['parent_ticks']) ==
            (initial['controller_pid'], initial['controller_start_ticks']) and
            timestamp(event) >= lease_start,
            'permitted execution does not match the ready process')
    last = timestamp(event)
    for row in events:
        require(row['model'] is row['probe'] is False and
                row['worker'] is row['permitted'] is True and
                (row['parent'], row['parent_ticks']) == (event['pid'], event['ticks'])
                and row['pid'] != event['pid'] and timestamp(row) >= last,
                'unexpected execution or replacement')
        last = timestamp(row)
    return event


def verify(execution, plan, initial, lease_start):
    def read(name):
        return binding.read(execution/(name+'.json'))
    owner = read('owner')
    service = plan['service_id']
    require(plan['managed']['format'] == binding.FORMAT and plan['version'] == 3
            and initial['service_id'] == owner['service_id'] == service
            and owner['pid'] == initial['outer_owner_pid'] == initial['outer_origin_pid']
            and owner['ticks'] == initial['outer_owner_start_ticks']
            == initial['outer_origin_start_ticks'] and initial['outer_supervised'] is True
            and initial['gateway_bound_model'] == 1 and initial['model_binary_sha256']
            == plan['managed']['publication']['engine'], 'private owner or engine differs')
    before = read('before')
    binding.stopped(before)
    published = read('managed-publish')
    require(before['charged_total'] == before['revision'] == 0 and
            published['manifest_sha256'] == plan['package']['manifest_sha256']
            and published['desired'] == 'STOPPED' and not published['model_actions']
            and published['durable'] and published['published'], 'unclean test publication')
    samples = list(records(execution/'admission.jsonl'))
    required = binding.read(Path(plan['package']['package']) /
                            'profile-primary.json')['startup_memory']['required_bytes']
    require(len(samples) >= 4 and all(s['available'] >= s['threshold'] == required+512*1024**2
            for s in samples[-4:]), 'missing regular capacity observations')
    events = records(execution/'executions.jsonl')
    event = verify_executions(events, initial, lease_start)
    ready = None
    for row in records(execution/'status.jsonl'):
        require(not row['cold_probe_used'] and row['probe_used_for_generation'] == 0
                and row['model_generation'] in (0, 1) and row['outer_owner_pid'] == owner['pid']
                and row['outer_owner_start_ticks'] == owner['ticks'] and
                not row['recovery_frozen'], 'unexpected recovery in soak observations')
        if row['business_ready'] and ready is None:
            ready = timestamp(row)
    # The native controller consumes its own response. Check the pinned
    # readiness signal and the real metrics wire before any workload request.
    check = read('generation-check-metrics')['observations'][-1]
    metrics, _ = contracts.parse_metrics(check['response']['body'], version=5)
    require(ready is not None and timestamp(event) <= ready <= timestamp(check)
            and check['response']['http_status'] == 200 and same_record(metrics, check['values'])
            and metrics['q4t_requests_success_total'] == metrics['q4t_requests_total'] == 1
            and metrics['q4t_seq_slots_free'] == metrics['q4t_seq_slots_total'] == 1
            and metrics['q4t_structured_workers_started_total'] ==
            metrics['q4t_structured_workers_reaped_total'], 'native generation check not drained')
    ledger = read('stopped-ledger')
    outer = read('outer-recovery')
    usage = read('client-usage')
    require(ledger['service_id'] == outer['service_id'] == service and
            ledger['desired'] == 'STOPPED' and not ledger['failures'] and
            ledger['quarantine'] is None and
            same_record(ledger['active'], dict(controller=None, gateway=None, model=None)) and
            same_record(ledger['generations'], dict(controller=1, gateway=1, model=1)) and
            outer['enabled'] is True and outer['total'] == 1 and
            outer['pending'] is None and outer['protected'] is False and
            usage['phase'] == 'sealed' and usage['generation'] == 1,
            'private state not stopped, sealed and single-generation')
    for row in (read('managed-stop'), read('managed-status')):
        binding.stopped(row)
        require(row['revision'] == ledger['revision'] and row['charged_total'] == 1
                and row['outer_revision'] == outer['revision'], 'stop revision differs')
    require(same_record(read('cleanup'), dict(service_id=service, ports_released=True,
            processes_gone=True, returncode=0, owner=owner['pid'])), 'missing owned cleanup')
