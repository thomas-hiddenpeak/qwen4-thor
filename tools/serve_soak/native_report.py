"""Read-only native soak verification from original wires and custody records."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tools/evalscope')]
from tools.examples import chat_client
from tools.serve_ops import contracts as ops_contracts
from tools.serve_soak import evidence
from tools.serve_soak import native_contract as contract
from tools.serve_soak import native_observations

# Only pinned historical supplemental audits use these older record layouts.
# Always parse original wires with the current reader.
PRE_ROTATION = '2d0fa3432c28453fa01ade38f933804f5994e7a45c52e373b9a41f76a7703cba'
PRE_METADATA = '1a1e7a35ca0c4d7db4132c79fd4ba2e18d6b3e975d6976a62c7f503f13c83710'
PRE_MODERATION = '210b2390f97cc40ba9fbbe46ffe064dadbf650b2b9bb6100489b695aee0aa5fc'


def read(path):
    return chat_client.load_json(Path(path).read_bytes())


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def seal(output):
    """Freeze completed evidence; it never certifies successful execution."""
    output = Path(output)
    files = [output/name for name in ('plan.json', 'run.json', 'lease/exit.json')]
    for directory in ('execution', 'capture'):
        files += [p for p in (output/directory).rglob('*') if p.is_file()]
    contract.require(len(files) < 100000 and all(not p.is_symlink() and
        p.resolve().is_relative_to(output.resolve()) for p in files),
        'evidence file count or ownership boundary differs')
    value = dict(version=1, files={str(p.relative_to(output)): sha(p)
                                  for p in sorted(files)})
    with (output/'seal.json').open('x') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
    return value


def verify_seal(output):
    output = Path(output)
    value = read(output/'seal.json')
    contract.require(value.get('version') == 1 and
        type(value.get('files')) is dict and 0 < len(value['files']) < 100000,
        'invalid evidence seal')
    for name, digest in value['files'].items():
        path = output/name
        contract.require(not Path(name).is_absolute() and '..' not in
            Path(name).parts and not path.is_symlink() and
            path.resolve().is_relative_to(output.resolve()) and sha(path) == digest,
            'sealed evidence changed: '+name)
    return value


def require_records(plan, sealed):
    required = {'plan.json', 'run.json', 'lease/exit.json',
        'capture/capture.json', 'capture/events.jsonl',
        'capture/nvml-queries.jsonl', 'execution/status.jsonl', 'execution/result.json',
        'execution/counts.json', 'execution/stopped-ledger.json',
        'execution/initial-ready.json', 'execution/soak.json', 'execution/progress.json'}
    if 'managed' in plan:
        from tools.serve_soak import managed_report
        required.update('execution/'+name for name in managed_report.RECORDS)
    else:
        required.update(('execution/launcher-result.json', 'execution/outer-stop.json',
                         'execution/self-check-1.json'))
    for number in range(1, plan['cycles']+1):
        prefix = 'execution/cycle-'+str(number).zfill(4)
        for label in contract.LABELS:
            required.update(prefix+'-'+label+suffix for suffix in (
                '-request.json', '-response.json', '-wire.bin'))
        if number in plan.get('audio_cycles', ()):
            from tools.serve_soak import native_audio
            audio_ref = native_audio.reference_for(plan, number)
            required.update(prefix+'-'+name for name in native_audio.labels(audio_ref))
        required.update((prefix+'-tool-executed.json', prefix+'-idle.json',
                         prefix+'-idle-metrics.json'))
    if plan['profile'] == 'day':
        required.add('execution/first-hour.json')
    contract.require(required <= sealed['files'].keys(),
                     'required native soak records missing from seal')


def verify_retention(lease, logs, *, historical=False):
    size = evidence.ROTATION_BYTES
    if historical:
        contract.require('retention' not in lease and
                         all(item['rotations'] == 0 for item in logs.values()),
                         'unexpected rotation in a pre-rotation archive')
    else:
        contract.require(lease.get('retention') == dict(bytes_per_file=size,
            generations=2, complete_history_retained=False),
            'guard did not enable the expected log rotation')
    contract.require(set(logs) == {'events.jsonl', 'nvml-queries.jsonl'},
                     'guard capture must contain both monitor logs')
    for name, item in logs.items():
        contract.require(item.get('complete_observed_chain') is True and
            type(item.get('bytes')) is int and item['bytes'] > 0 and
            type(item.get('rotations')) is int and
            item['rotations'] == (item['bytes']-1)//size,
            'guard capture has incomplete rotations: '+name)


def read_chat_wire(wire, request):
    """Apply the live client's request checks before accepting a saved answer."""
    # The fixed soak requests always require a usage receipt, including SSE.
    parse = chat_client.read_sse if request['stream'] else chat_client.read_json
    result = parse(wire)
    chat_client.validate_choice_count(request, result)
    contract.require(result.id == request['request_id'] and
                     result.model == request['model'], 'wire identity differs')
    chat_client.validate_output_receipts(request, result)
    chat_client.validate_tool_selection(request, result)
    return asdict(result)


def chat_cycle(execution, plan, prefix, identifiers, tokens):
    """Bind the recorded requests to the plan, then parse the original wires."""
    digest = plan['sources'][contract.DOCUMENT]
    expected = plan['requests'].copy()
    results = {}
    for label in contract.LABELS:
        stem = prefix+'-'+label
        request = read(execution/(stem+'-request.json'))
        contract.validate_request(stem, request, expected[label], identifiers, tokens)
        with (execution/(stem+'-wire.bin')).open('rb') as wire:
            parsed = read_chat_wire(wire, request)
        contract.validate_completion(label, parsed, digest)
        results[label] = parsed
        if label == 'tool':
            expected['answer'], reply = contract.continuation(
                expected['tool'], parsed['message'], digest)
            receipt = read(execution/(stem+'-executed.json'))
            contract.require(contract.same_record(receipt, dict(executions=1,
                source=dict(path=contract.DOCUMENT, sha256=digest), reply=reply)),
                'actual tool execution differs')
    return results


def completed_run(output, plan_sha256):
    """Supplement a completed frozen run without replacing its original report."""
    output = Path(output).resolve(strict=True)
    sealed = verify_seal(output)
    contract.require(sealed['files'].get('plan.json') == plan_sha256,
                     'unexpected native soak plan digest')
    plan = read(output/'plan.json')
    config = contract.validate_plan(plan)
    contract.require(Path(plan['output']) == output, 'evidence plan path changed')
    require_records(plan, sealed)
    contract.require(not (output/'verified.json').is_symlink(), 'linked original report')
    original = read(output/'verified.json')
    contract.require(original['status'] == 'PASS_NATIVE_'+plan['profile'].upper()+'_SOAK'
                     and original['package'] == plan['package'] and
                     original['cycles'] == config['cycles'] and
                     original['business_requests'] ==
                     contract.business_count(config, config['cycles']),
                     'original native soak verification required')
    return output, plan, config, original


def audit_chat(output, plan_sha256):
    output, plan, config, _ = completed_run(output, plan_sha256)
    identifiers, tokens = set(), set()
    for number in range(1, config['cycles']+1):
        chat_cycle(output/'execution', plan, f'cycle-{number:04d}', identifiers, tokens)
    return dict(scope='recorded Chat requests, response wires and tool continuations',
                plan_sha256=plan_sha256, cycles=config['cycles'],
                chat_requests=len(identifiers), new_model_actions=0)


def audit_business(output, plan_sha256):
    """Recompute business and time evidence without running the frozen code."""
    output, plan, config, original = completed_run(output, plan_sha256)
    replayed = replay(output, plan, config, supplemental=True)
    if 'tools/serve_soak/native_observations.py' not in plan['sources']:
        # Older reports did not publish these counts. Still verify all polls.
        replayed['guard'].pop('nvml')
    contract.require(contract.same_record(replayed, original),
                     'recomputed results differ from the original report')
    return dict(scope='recorded native business and checkpoint timeline',
                plan_sha256=plan_sha256, cycles=config['cycles'],
                business_requests=replayed['business_requests'],
                chat_requests=config['cycles'] * len(contract.LABELS),
                tool_executions=replayed['tool_executions'],
                audio_pairs=len(config.get('audio_cycles', ())),
                first_hour_checked=config['profile'] == 'day', new_model_actions=0)


def check(output):
    output = Path(output).resolve(strict=True)
    sealed = verify_seal(output)
    plan = read(output/'plan.json')
    config = contract.validate_plan(plan)
    require_records(plan, sealed)
    if 'audio_roundtrip' in plan:
        from tools.serve_soak import native_audio
        module = 'tools/serve_soak/native_audio.py'
        contract.require(sha(ROOT/module) == plan['sources'][module], 'audio verifier source differs')
        if plan['version'] == 3:
            for name in (native_audio.SPEECH_RECEIPT, native_audio.SPEECH_PROMPTS):
                contract.require(sha(ROOT/name) == plan['sources'][name], 'sampled speech evidence changed')
        package = Path(plan['package']['package'])
        manifest = package/'manifest.json'
        if 'managed' in plan:
            from tools.serve_soak import managed_plan
            managed_plan.check(output/'plan.json', sealed['files']['plan.json'])
            reference = managed_plan.audio_binding(package, read(manifest))
        else:
            reference = native_audio.binding(package, read(manifest), version=plan['version'])
        contract.require(sha(manifest) == plan['package']['manifest_sha256'] and
                         reference == plan['audio_roundtrip'],
                         'audio reference differs from the issued package')

    contract.require(Path(plan['output']) == output, 'evidence plan path changed')
    for name in ('tools/serve_soak/native_contract.py',
                 'tools/serve_soak/native_report.py', 'tools/serve_soak/native_observations.py',
                 'tools/serve_soak/evidence.py', 'tools/examples/chat_client.py',
                 'tools/serve_ops/contracts.py'):
        contract.require(sha(ROOT/name) == plan['sources'][name],
                         'verification implementation differs from frozen plan')
    return replay(output, plan, config)


def verify_shutdown(plan, initial, stop, launcher, ledger):
    """Bind the stop request and final cleanup to the same supervised run."""
    service = plan.get('service_id')
    contract.require(isinstance(service, str) and service.strip() and
                     all(isinstance(row, dict) and row.get('service_id') == service
                         for row in (initial, stop, launcher, ledger)),
                     'shutdown service identity differs')
    owner = initial.get('outer_owner_pid')
    contract.require(initial.get('outer_supervised') is True and
                     type(owner) is int and owner > 0 and
                     type(stop.get('outer_pid')) is int and stop['outer_pid'] == owner,
                     'stop addressed another supervisor')
    # The control reply can precede persistence and tree cleanup.
    contract.require(all(row.get('outer_supervised') is True and
                         row.get('stop_requested') is True and
                         row.get('business_ready') is False for row in (stop, launcher)),
                     'supervised stop was not requested')
    contract.require(launcher.get('state') == 'STOPPED' and
                     launcher.get('stop_durable') is True and
                     launcher.get('tree_cleanup_verified') is True and
                     launcher.get('cleanup_confirmed') is True,
                     'durable supervisor cleanup missing')
    generations = ledger.get('generations')
    generation = initial.get('model_generation')
    contract.require(type(generation) is int and generation == 1 and
                     isinstance(generations, dict) and
                     type(generations.get('model')) is int and
                     generations['model'] == generation and
                     ledger.get('desired') == 'STOPPED' and
                     ledger.get('active') == dict(model=None, controller=None, gateway=None),
                     'stopped ledger differs from the ready generation')


def replay(output, plan, config, *, supplemental=False):
    historical = plan['sources'] if supplemental else {}
    reader = historical.get('tools/examples/chat_client.py')
    run = read(output/'run.json')
    result = read(output/'execution/result.json')
    contract.require(run['status'] == 'PASS' and type(run['exit_code']) is int and
        run['exit_code'] == 0 and run['profile'] == config['profile'] and
        run['failure'] is run['capture_error'] is None and run['default_changed'] is False and
        run['seconds'] <= config['wall_seconds'] and
        result['status'] == 'PASS_BOUNDED_RECOVERY_BUSINESS' and
        result['failure'] is None and result['cleanup_failure'] is None and
        result['source_commit'] == plan['source_commit'] and
        contract.same_record(result['package'], plan['package']), 'native lifecycle did not pass')
    counts = result['budget']['counts']
    contract.require(all(type(counts[k]) is int and counts[k] >= 0
        for k in ('starts', 'probes', 'chats', 'controls')) and
        counts['starts'] == 1 and counts['probes'] == 0 and
        counts['chats'] == contract.business_count(config, config['cycles'])+1 and
        counts['controls'] <= config['limits']['controls'], 'actual count differs')
    contract.require(contract.same_record(read(output/'execution/counts.json'), result['budget']),
                     'final bounded counters differ from lifecycle receipt')
    capture = read(output/'capture/capture.json')
    contract.require(capture['passed'] is True and capture['errors'] == [],
                     'continuous guard capture incomplete')
    lease = read(output/'lease/exit.json')
    verify_retention(lease, capture['logs'], historical=(
        historical.get('tools/serve_soak/evidence.py') == PRE_ROTATION))
    for name, item in capture['logs'].items():
        path = output/'capture'/name
        contract.require(path.stat().st_size == item['bytes'] and
                         sha(path) == item['sha256'], 'guard stream changed')
    events = output/'capture/events.jsonl'
    guard = evidence.guard_archive(events, lease)
    lease_start = native_observations.timestamp(next(native_observations.records(events)))
    initial = read(output/'execution/initial-ready.json')
    if 'managed' in plan:
        from tools.serve_soak import managed_report
        contract.require(lease.get('nvml_worker_lifetime') == 'lease' ==
                         plan['managed']['nvml_worker_lifetime'], 'managed NVML lifetime differs')
        managed_report.verify(output/'execution', plan, initial, lease_start)
    else:
        verify_shutdown(plan, initial, read(output/'execution/outer-stop.json'),
                        read(output/'execution/launcher-result.json'),
                        read(output/'execution/stopped-ledger.json'))
    contract.require(contract.same_record(result['models'], {'1': dict(
        pid=initial['model_pid'], start_ticks=initial['model_start_ticks'])}),
        'lifecycle model identity differs')
    ready_times, idle_times = [], []
    guard['nvml'] = native_observations.verify(output, lease, initial, ready_times=ready_times)
    identifiers, tokens, rows = set(), set(), []
    for number in range(1, config['cycles']+1):
        prefix = 'cycle-'+str(number).zfill(4)
        completions = chat_cycle(output/'execution', plan, prefix, identifiers, tokens)
        for label, parsed in completions.items():
            stem = prefix+'-'+label
            response = read(output/'execution'/(stem+'-response.json'))
            saved = parsed.copy()
            if reader in (PRE_METADATA, PRE_MODERATION):
                for key in ('metadata', 'service_tier', 'created'):
                    saved.pop(key)
            if reader == PRE_MODERATION:
                for key in ('moderation', 'q4t_moderation_usage'):
                    saved.pop(key)
            contract.require(type(response['status']) is int and response['status'] == 200 and
                             contract.same_record(saved, response['value']),
                             'request failed or saved response differs from wire')
        if number in plan.get('audio_cycles', ()):
            from tools.serve_soak import native_audio
            native_audio.verify(native_audio.reference_for(plan, number), output/'execution'/prefix)
        idle = read(output/'execution'/(prefix+'-idle.json'))
        contract.require(idle['model_pid'] == initial['model_pid'] and
            idle['model_start_ticks'] == initial['model_start_ticks'],
            'quiescent sample belongs to another model')
        metrics = idle['metrics']
        observations = read(output/'execution'/(prefix+'-idle-metrics.json'))[
            'observations']
        contract.require(bool(observations), 'missing operations metric response')
        idle_times.append(native_observations.timestamp(observations[-1]))
        response = observations[-1]['response']
        parsed_metrics, _ = ops_contracts.parse_metrics(response['body'], version=5)
        contract.require(response['http_status'] == 200 and
            contract.same_record(parsed_metrics, observations[-1]['values']) and
            contract.same_record(parsed_metrics, metrics),
            'operations wire differs from idle snapshot')
        contract.require(metrics['q4t_requests_total'] ==
            metrics['q4t_requests_success_total'] == contract.business_count(config, number)+1 and
            metrics['q4t_seq_slots_free'] == metrics['q4t_seq_slots_total'] == 1 and
            metrics['q4t_structured_workers_started_total'] ==
            metrics['q4t_structured_workers_reaped_total'], 'request owners not drained')
        rows.append(idle['resource'])
    soak = read(output/'execution/soak.json')
    expected = contract.checkpoint(plan['profile'], config['cycles'],
                                    soak['seconds'], final=True, audio='audio_cycles' in plan)
    expected['envelope'] = (contract.resource_envelope(rows)
                             if plan['profile'] == 'day' else None)
    contract.require(contract.same_record(soak, expected), 'final soak result differs')
    progress = read(output/'execution/progress.json')
    contract.require(contract.same_record(progress, dict(cycles=config['cycles'],
        seconds=progress['seconds'], live_status_required=True, model_pid=initial['model_pid'],
        business_requests=expected['business_requests'])), 'final progress differs')
    hour = None
    hour_path = output/'execution/first-hour.json'
    if plan['profile'] == 'day':
        hour = read(hour_path)
        n = 3600//config['interval']
        expected_hour = contract.checkpoint('day', n, hour['seconds'], audio='audio_cycles' in plan)
        expected_hour['envelope'] = contract.resource_envelope(rows[:n])
        contract.require(contract.same_record(hour, expected_hour), 'first hour incomplete')
    else:
        contract.require(not hour_path.exists(), 'short run claimed first hour')
    contract.verify_timeline(config, lease_start=lease_start, guard_seconds=guard['seconds'],
        run_seconds=run['seconds'], result=result, ready=ready_times, idle=idle_times,
        progress=progress['seconds'], soak=soak['seconds'], hour=hour and hour['seconds'])
    return dict(status='PASS_NATIVE_'+plan['profile'].upper()+'_SOAK',
        package=plan['package'], profile=plan['profile'], cycles=config['cycles'],
        business_requests=len(identifiers)+2*len(plan.get('audio_cycles', ())), tool_executions=config['cycles'],
        starts=1, guard=guard, native_cleanup_confirmed=True,
        day_scale_stability_proved=plan['profile'] == 'day', new_model_actions=0,
        performance_acceptance=False, physical_ram_hard_boundary_proved=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    audit = parser.add_mutually_exclusive_group()
    audit.add_argument('--audit-chat-plan-sha256', metavar='SHA256',
                        help='supplemental Chat audit of an already verified run')
    audit.add_argument('--audit-business-plan-sha256', metavar='SHA256',
                       help='replay business responses and check the recorded timeline')
    args = parser.parse_args()
    if args.audit_business_plan_sha256 is not None:
        result = audit_business(args.output, args.audit_business_plan_sha256)
    elif args.audit_chat_plan_sha256 is not None:
        result = audit_chat(args.output, args.audit_chat_plan_sha256)
    else:
        result = check(args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
