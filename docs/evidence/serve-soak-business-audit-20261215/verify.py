"""Replay public ASR responses and timing projections from five sealed runs."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-soak-workload-20261215'
sys.path.insert(0, str(ROOT))
from tools.serve_soak import native_audio, native_contract, native_report


def rejected(call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError('invalid evidence accepted')


def verify():
    read = native_report.read
    host = read(HERE / 'thor.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    old = read(PRIOR / 'preflight-clean.json')
    check = read(HERE / 'preflight.json')
    assert check['mode'] == 'check' and check['exit_code'] == 0
    assert check['result'] == old['result'] and check['result']['model_actions'] == 0
    assert check['original_unchanged'] and check['revision'] == 784
    assert check['checked_sources'] == 769 and check['protected'] == 4
    assert check['original_operator'] == old['original_operator']
    assert len(check['changed_sources']) == 14
    for name, digest in check['changed_sources'].items():
        assert native_report.sha(ROOT / name) == digest

    audit = read(HERE / 'audit.json')
    assert audit['model_starts'] == audit['day_hours'] == 0 and audit['copy_control']
    assert audit['day_plan_sha256'] == check['original_plan'] == old['original_plan']
    prior = read(PRIOR / 'audit.json')['short']
    times = json.loads(gzip.decompress((HERE / 'timeline.json.gz').read_bytes()))
    assert len(times) == len(audit['original']) == len(prior) == 5
    speech = audit['short_speech']
    clips = []
    for run, earlier, clock in zip(audit['original'], prior, times, strict=True):
        assert run['plan_sha256'] == earlier['plan_sha256']
        assert run['chat_requests'] == earlier['chat_requests'] == 15
        assert run['tool_executions'] == run['cycles'] == 3
        assert not run['first_hour_checked'] and run['new_model_actions'] == 0
        assert run['audio_pairs'] in (0, 2)
        config = native_contract.configuration('short', audio=bool(run['audio_pairs']))
        assert run['business_requests'] == native_contract.business_count(config, 3)
        native_contract.verify_timeline(config, **clock)
        for change in (dict(soak=900), dict(progress=59),
                       dict(ready=clock['ready'][:2]), dict(idle=clock['idle'][::-1])):
            rejected(native_contract.verify_timeline, config, **(clock | change))
        clips += [(run['plan_sha256'], cycle) for cycle in config.get('audio_cycles', ())]
    assert sum(r['business_requests'] for r in audit['original']) == 87
    assert len(clips) == 6 and clips == [(x['plan_sha256'], x['cycle']) for x in speech]
    styles = audit['style_samples']
    rows = read(ROOT / native_audio.SPEECH_RECEIPT)['results']['primary']['requests']
    expected = {r['label']: r['wire_sha256'] for r in rows if r['ok'] and r['status'] == 200}
    assert [(x['style'], x['cycle']) for x in styles] == [('fast', 1), ('slow', 60)]
    for item in styles:
        label = 'ryan-' + item['style']
        assert item['speech_sha256'] == expected[label + '-speech']
        assert item['transcript_sha256'] == expected[label + '-asr']
    for item in speech + styles:
        ref = dict(speech=dict(input=item['text']))
        wire = item['wire'].encode()
        assert native_audio.digest(wire) == item['transcript_sha256']
        native_audio.verify_transcription(ref, wire)
        for extra in (br'"\u0074ext":"wrong",', b'"extra":NaN,', b'"error":{},'):
            rejected(native_audio.verify_transcription, ref, b'{' + extra + wire[1:])
        value = json.loads(wire)
        value['usage']['total_tokens'] += 1
        rejected(native_audio.verify_transcription, ref, json.dumps(value).encode())
    assert set(audit['negative_copies']) == {
        'duplicate_text', 'nonfinite', 'usage', 'wrong_text', 'duplicate_http', 'upload',
        'elapsed', 'progress', 'false_ready', 'tail', 'idle_time', 'false_report'}
    assert all('Error:' in e or 'EvidenceAbort:' in e for e in audit['negative_copies'].values())
    original = (HERE / 'original.log').read_text()
    assert original.count(' ACCEPT\n') == 4 and original.count('old_check_time_only True') == 3
    logs = (HERE / 'targeted.log').read_text()
    assert logs.count(' ... ok\n') == 46 and logs.count('\nOK\n') == 3
    inventory = read(HERE / 'inventory.json')
    assert inventory['inventory_current'] and inventory['mutation_checks'] == 41
    print('Verified 5 short timelines, 8 ASR wires, 52 replay negatives and Thor receipts.')


if __name__ == '__main__':
    verify()
