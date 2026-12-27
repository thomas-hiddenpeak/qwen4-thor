"""Check public projections only. Full wire replay requires the private Thor."""
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_soak import managed_plan as m, native_contract as c
from tools.serve_soak.evidence import DISK_RESERVE_BYTES

if not __debug__:
    raise RuntimeError('Require an unoptimized interpreter')
folder = Path(__file__).resolve().parent
day = m.read(folder/'day.json')
host = m.read(folder/'host.json')
short = m.read(folder/'short.json')
initial = m.read(folder/'initial.json')
issued = m.read(ROOT/m.ISSUED)
binding = m.read(ROOT/m.BINDING)
assert day['registration'] == m.ISSUED.removeprefix('docs/')
assert day['publication'] == issued['publication']
assert day['approval'] == issued['approval_sha256'] == host['approval']
assert day['qualification'] == binding['directions']['forward']
assert host['manifest'] == day['package']['manifest_sha256'] == issued['publication']['primary']
assert host['engine'] == issued['publication']['engine']
assert host['source'] == short['source'] == day['source']
assert day['short_plan_sha256'] == host['original']['plan.json'] != day['plan_sha256']
assert day['format'] == m.FORMAT and day['day_owned_by'] == 'user'
assert day['model_starts'] == day['hours_executed'] == 0 and day['checked'] is True
assert day['sources_verified'] > 0 and day['styles'] == ['fast', 'slow']
assert day['plan'].startswith('.q4t-work/') and '..' not in Path(day['plan']).parts
cfg = c.configuration('day', audio=True)
for key in ('cycles', 'interval', 'limits', 'warmup', 'growth'):
    assert c.same_record(day[key], cfg[key])
assert day['audio_pairs'] == len(cfg['audio_cycles']) == 25
assert day['business_requests'] == c.business_count(cfg, 1440) == 7250
assert day['first_hour_business'] == c.business_count(cfg, 60) == 304
space = day['disk_preflight']
assert space['ready'] is True and space['observed_free_bytes'] >= space['required_free_bytes']
assert space['required_free_bytes'] == day['minimum_evidence_free_bytes'] == DISK_RESERVE_BYTES
assert initial['denied_namespace_read']['model_starts'] == 0
assert initial['admission_log_error']['model_starts'] == 0
assert initial['execution_limit']['status'] == 'ENV_ABORT'
assert initial['execution_limit']['model_starts'] == 1 and not initial['execution_limit']['ready']
assert initial['execution_limit']['business_requests'] == 0
assert not initial['per_query_trial']['completed_l2']
assert initial['per_query_trial']['status'] == 'PASS_NATIVE_SHORT_SOAK'
assert initial['per_query_trial']['source'] != day['source']
lease = m.read(folder/'lease.json')
assert lease['nvml_worker_lifetime'] == 'lease'
session = lease['nvml_session']
assert session['worker_reaped'] and session['worker_returncode'] == 0
assert session['status'] == session['shutdown']['status'] == 'OK'
assert session['shutdown']['api_calls'] == ['shutdown']
assert session['shutdown']['worker_pid'] == session['worker_pid']
assert session['queries'] == session['completed_queries'] == short['verification']['guard']['nvml']['nvml_queries']
assert all(lease[k] == v for k, v in host['lease'].items())
assert host['lease'] == dict(compute_backend='nvml', status='COMPLETED', child_returncode=0,
                             lease_inherited_by_child=True, performance_acceptance=False)
assert host['production_desired'] == 'STOPPED' and host['isolated_fixture_only']
assert host['checked_after_stop'] and host['protected'] == 14
assert host['isolated_status'] == dict(state='READY', owner='outer', live_control=True,
                                      business_ready=True)
m.stopped(host['stopped'])
assert len(host['admission']) >= 4 and all(
    row['available'] >= row['threshold'] == 120783008684+512*1024**2
    for row in host['admission'][-4:])
assert host['model_exec'] == 1 and host['probe_exec'] == 0 and host['engine_children'] > 0
assert host['private_sealed_files'] >= 90
assert all(v['verified'] == v['restored'] and v['protected'] == 22 for v in host['volumes'])
assert sum(v['verified'] for v in host['volumes']) == 240
assert short['cleanup'] == dict(ports_released=True, processes_gone=True, returncode=0)
assert short['usage'] == 'sealed' and short['run']['status'] == 'PASS'
assert short['run']['default_changed'] is False
report = short['verification']
assert report['status'] == 'PASS_NATIVE_SHORT_SOAK' and report['native_cleanup_confirmed']
assert report['cycles'] == report['tool_executions'] == 3 and report['business_requests'] == 19
assert not report['day_scale_stability_proved'] and not report['performance_acceptance']
guard = report['guard']
assert guard['passed'] and guard['observations'] == guard['nvml']['guard_scans']
assert guard['nvml']['nvml_queries'] >= guard['nvml']['guard_scans']
assert guard['nvml']['model_context_queries_during_ready'] > 0
assert 60 <= short['soak']['seconds'] <= guard['seconds'] <= short['run']['seconds'] <= 600
assert short['counts']['starts'] == 1 and short['counts']['probes'] == 0
assert short['counts']['chats'] == report['business_requests']+1
for row, count in zip(short['metrics'], [8, 13, 20], strict=True):
    assert row['q4t_requests_total'] == row['q4t_requests_success_total'] == count
    assert row['q4t_seq_slots_total'] == row['q4t_seq_slots_free'] == 1
    assert row['q4t_structured_workers_started_total'] == row['q4t_structured_workers_reaped_total']
ref = m.read(ROOT/m.native_audio.SPEECH_RECEIPT)['results']['primary']['audio']
for row, sample, cycle in zip(short['audio'], ref, [1, 3], strict=True):
    assert row['cycle'] == cycle and row['asr_status'] == 200
    assert row['wav_sha256'] == sample['wave_sha256']
    assert row['wav_bytes'] == 44+int(sample['duration_ms']*24)*2
ledger = m.read(ROOT/'docs/serve-master-goals-v2.json')
operator = ledger['execution_queue']['current_soak_operator']
if operator['publication_revision'] == issued['publication']['publication_revision']:
    assert operator['supplement'] == str((folder/'day.json').relative_to(ROOT/'docs'))
    assert operator['supplement_sha256'] == hashlib.sha256((folder/'day.json').read_bytes()).hexdigest()
    assert operator['plan_sha256'] == day['plan_sha256']
print('PASS rev798 short projection, inherited audio samples and unexecuted operator plan')
