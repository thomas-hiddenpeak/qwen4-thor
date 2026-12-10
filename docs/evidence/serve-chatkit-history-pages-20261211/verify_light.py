"""Replay the light-capacity business results and the original failed turn."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples


def check(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bodies(row):
    raw = {}
    for name, item in row['wires'].items():
        data = base64.b64decode(item['base64'], validate=True)
        check(digest(data) == item['sha256'], name)
        if data.startswith(b'event:') or data.startswith(b'data:'):
            frames = [json.loads(line[6:]) for line in data.splitlines()
                      if line.startswith(b'data: ')]
            check(frames and all(f['type'] != 'error' for f in frames), name)
            raw[name] = frames
        else:
            raw[name] = json.loads(data)
    return raw


def lease(stage, failed=False):
    entry, samples = stage['lease'], stage['samples']
    if failed:
        monitor = entry['nvml_session']
        check(entry['status'] == 'COMMAND_FAILED' and entry['child_returncode'] == 1
              and entry['compute_backend'] == 'nvml' and monitor['worker_reaped']
              and monitor['completed_queries'] == len(samples)
              and monitor['shutdown']['status'] == 'OK'
              and all(s['status'] == 'OK' for s in samples), 'original failed command')
    else:
        verify_lease_samples(entry, samples)
    processes = {row['execution']['pid'] for row in stage['roles'].values()}
    check(processes == {pid for sample in samples for pid in sample['pids']}
          and not samples[-1]['pids'] and entry['lease_inherited_by_child'],
          'GPU process ownership')
    for row in stage['roles'].values():
        end = row['execution']
        check(end['model_exit'] == 0 and end['ports_free'] and
              end['registered_unchanged'], 'cleanup')


def answer(stored):
    response = stored['response']
    part, = [p for item in response['output'] if item['type'] == 'message'
             for p in item['content']]
    kind = part['type']
    event = 'response.' + ('refusal' if kind == 'refusal' else 'output_text') + '.done'
    check(response['status'] == 'completed' and stored['event_types'][-1] ==
          'response.completed' and event in stored['event_types'], event)
    return {'type': kind, 'text': part['refusal' if kind == 'refusal' else 'text']}


def completed(events):
    return [e['item'] for e in events if e['type'] == 'thread.item.done']


def main():
    report = json.loads((HERE / 'light.json').read_bytes())
    full = (HERE / 'light.http.json.gz').read_bytes()
    check(digest(full) == report['captured_http_and_monitor_sha256'] and
          digest((HERE / 'device.json').read_bytes()) == report['default_evidence_sha256'],
          'retained captures')
    capture = json.loads(gzip.decompress(full))
    revision = report['registered_predecessor']
    first = capture['initial']
    lease(first, failed=True)
    original = first['roles']['primary']
    baseline, = original['objects']
    early = answer(baseline)
    check(early == report['first_light_attempt']['managed'] and early['type'] == 'refusal' and
          completed(bodies(original)['created.wire'])[-1]['content'][0]['text'] == early['text'],
          'first refusal persisted with its original type')
    check(len(first['samples']) == report['first_light_attempt']['strict_samples'], 'first samples')

    history = capture['history']
    lease(history)
    check(len(history['samples']) == report['history_lease_samples'], 'history samples')
    for role, source in history['roles'].items():
        managed, = [o for o in source['objects'] if o['thread']]
        direct, = [o for o in source['objects'] if not o['thread']]
        check(managed['request'] == baseline['request'] and managed['response']['temperature'] == 1,
              role + ' same signed request')
        check(direct['request'] == dict(baseline['request'], temperature=0, seed=17, background=False),
              role + ' direct diagnostic settings')
        measured = report['light_history'][role]
        actual = answer(managed)
        check(actual == measured['managed'] and answer(direct) == measured['direct']
              and measured['direct']['type'] == 'output_text' and
              json.loads(measured['direct']['text']) == {'revision': revision}, 'recorded answers')
        check((actual['type'] == 'output_text') == measured['managed_correct'] == (role == 'primary'),
              role + ' managed result')
        if measured['managed_correct']:
            check(json.loads(actual['text']) == {'revision': revision}, 'managed answer')
        packets = bodies(source)
        messages = completed(packets['created.wire'])
        check(len(messages) == 2 and messages[-1]['content'][0]['text'] == actual['text'], 'browser answer')
        check(packets['reopened.wire']['items'] == packets['wide-items.wire'] ==
              packets['max-items.wire'] == {'data': messages, 'has_more': False}, 'wide and saved items')
        check(packets['first.wire'] == {'data': messages[:1], 'has_more': True, 'after': messages[0]['id']}
              and packets['continued.wire'] == {'data': messages[1:], 'has_more': False}, 'cursor')
        calls = source['client']['calls']
        check(len(calls) == len({c['trace'] for c in calls}) == 13 and
              [c['status'] for c in calls[-3:]] == [400, 404, 200], 'project limits and isolation')

    study = capture['clock']
    lease(study)
    row = study['roles']['fallback']
    wire = bodies(row)
    pairs = []
    for case in capture['cases']['cases']:
        original, scoped = [case['variants'][k]['request'] for k in ('original', 'scoped')]
        changed = json.loads(json.dumps(original))
        message = changed['messages'][0]
        check(message['content'].count(capture['cases']['old']) == 1, 'unique clock context')
        message['content'] = message['content'].replace(capture['cases']['old'], capture['cases']['proposed'])
        check(changed == scoped and scoped['temperature'] == 1, 'wording is the only request change')
        for seed in case['seeds']:
            pair = {'case': case['case'], 'seed': seed}
            for variant in ('original', 'scoped'):
                selected, = [r for r in row['client']['rows'] if r['case'] == case['case']
                             and r['seed'] == seed and r['variant'] == variant]
                packet = wire[selected['file']]
                choice, = packet['choices']
                message = choice['message']
                correct = (not message.get('refusal') and choice['finish_reason'] == 'stop' and
                           json.loads(message['content']) == case['expected'])
                check(correct == selected['correct'], 'observed fixed-seed answer')
                if case['case'] == 'release' and variant == 'original':
                    check(packet['usage']['prompt_tokens'] == baseline['response']['usage']['input_tokens'],
                          'original managed token count')
                pair[variant] = correct
            pairs.append(pair)
    check(pairs == report['clock_wording']['pairs'] and len(pairs) == 5 and
          all(p['original'] and p['scoped'] for p in pairs) and
          not report['clock_wording']['different_wording_satisfied_controls'], 'no paired improvement')

    tool = capture['tool']
    lease(tool)
    task = tool['roles']['fallback']
    first, = [r for r in task['objects'] if not r['response']['previous_response_id']]
    final, = [r for r in task['objects'] if r['response']['previous_response_id'] == first['response']['id']]
    call, = [i for i in first['response']['output'] if i['type'] == 'function_call']
    fill, = [i for i in final['own_input'] if i['type'] == 'function_call_output']
    result = report['real_project_tool']
    check(call['name'] == 'read_release' and json.loads(call['arguments']) == {} and
          call['call_id'] == fill['call_id'] == result['call_id'] and
          json.loads(fill['output']) == {'revision': revision} and
          answer(final) == {'type': 'output_text', 'text': str(revision)}, 'actual project release tool')
    packets = bodies(task)
    page = packets['browser-history.wire']
    check(page == packets['max-items.wire'] and len(page['data']) == 3 and
          packets['continued.wire'] == {'data': page['data'][1:], 'has_more': False} and
          packets['first.wire'] == {'data': page['data'][:1], 'has_more': True, 'after': page['data'][0]['id']},
          'history after tool result')
    check([i['id'] for i in page['data']] == [i['id'] for i in packets['sdk-history.wire']['data']]
          and result['actual_executions'] == task['client']['tool_executions'] == 1
          and task['client']['exchanges'][-1]['status'] == 404, 'same IDs and peer rejection')
    print('Verified original refusals, light-capacity history, five matched seeds and the real release tool.')


if __name__ == '__main__':
    main()
