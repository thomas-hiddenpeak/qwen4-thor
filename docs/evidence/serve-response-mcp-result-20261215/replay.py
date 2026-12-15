"""Exercise MCP receipt snapshots with real project responses and controlled variants."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-response-mcp-directory-20261215'
BASE = runpy.run_path(str(PREVIOUS / 'replay.py'))


def cases():
    originals = BASE['cases']()
    rows = {k: originals[k] for k in ('approved', 'denied', 'lost-tool-receipt', 'direct', 'complete')}
    original = rows['direct']
    events = [json.loads(s[6:]) for s in rows['complete']['stream'].splitlines() if s.startswith('data: {')]
    done = events[29]['item']
    assert events[28]['type'] == 'response.mcp_call.completed' and events[29]['type'] == 'response.output_item.done'
    assert done == json.loads(original['raw'])['output'][1] and done['status'] == 'completed'
    assert len(done['output'].encode()) > 800 and json.loads(done['output'])['isError'] is False

    def stream(name, frames, *, valid=False, lookup=False, start=None, source=original):
        raw = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in frames)
        rows[name] = dict(source, mode='lookup' if lookup else 'stream', valid=valid, stream=raw, start=start)

    def stored(name, *, valid=False, source=original, **updates):
        resource = json.loads(source['raw'])
        call, = (i for i in resource['output'] if i['type'] == 'mcp_call')
        call.update(updates)
        rows[name] = dict(source, valid=valid, raw=json.dumps(resource))
        return rows[name]

    stream('resume', events[29:], start=28, valid=True)
    stream('lookup', events[:30], lookup=True, valid=True)
    stream('pending', events[:28], lookup=True, valid=True)
    # The public success type also permits plain string output.
    stored('plain', valid=True, output='Project documentation fixture')
    legacy = json.loads(rows['denied']['raw'])['output'][0]['error']
    stored('legacy', source=rows['denied'], valid=True, error=json.dumps(legacy))
    for tag, code in [('mcp_protocol_error', -32602), ('http_error', 503)]:
        stored(tag, valid=True, status='failed', output=None, error=dict(type=tag, code=code, message='offline'))

    # Only a native tool-reported failure may include its complete result.
    report = dict(content=[dict(type='text', text='record unavailable')], isError=True,
                  structuredContent={'count': 0})
    error = dict(type='mcp_tool_execution_error', content=report['content'])
    failed = stored('reported', valid=True, status='failed', error=error, output=json.dumps(report))
    stored('reported_legacy', valid=True, source=failed, error=json.dumps(error))
    other = json.loads(done['output'])
    other['structuredContent'] = dict(revision=0)
    altered = json.dumps(other)
    for name, value in [('wrong_output', altered), ('missing_output', None)]:
        broken = deepcopy(events)
        broken[29]['item']['output'] = value
        stream('sse/' + name, broken)
        stream('resume/' + name, broken[29:], start=28)
    broken = deepcopy(events)
    broken[6]['item']['output'] = done['output']
    stream('sse/early_output', broken)
    broken = deepcopy(events)
    broken[6]['item']['error'] = legacy
    stream('sse/early_error', broken)
    broken = deepcopy(events)
    broken[-1]['response']['output'][1]['output'] = altered
    stream('sse/terminal_change', broken)
    stream('lookup/terminal_change', events[:30], lookup=True,
           source=dict(original, raw=json.dumps(broken[-1]['response'])))
    # Construct a coherent failed stream from the captured success before
    # changing just the diagnostic, keeping status and identity unchanged.
    failed_frames = deepcopy(events)
    failed_frames[28]['type'] = 'response.mcp_call.failed'
    failed_frames[-1]['response'] = json.loads(failed['raw'])
    failed_frames[29]['item'] = deepcopy(failed_frames[-1]['response']['output'][1])
    stream('reported_stream', failed_frames, valid=True, source=failed)
    changed = dict(report, structuredContent={'count': 1})
    failed_frames[29]['item']['output'] = json.dumps(changed)
    stream('sse/changed_failure_result', failed_frames, source=failed)
    stream('lookup/changed_failure_result', failed_frames[:30], source=failed, lookup=True)
    failed_frames[29]['item'].update(error=legacy, output=None)
    stream('sse/changed_error', failed_frames, source=failed)
    stream('lookup/changed_error', failed_frames[:30], source=failed, lookup=True)

    stored('stored/missing', output=None)
    stored('stored/non_string', output={'content': []})
    stored('stored/success_error', error=legacy)
    stored('stored/failed_no_error', source=rows['denied'], error=None)
    stored('stored/unknown_kind', source=rows['denied'], error=dict(legacy, type='unknown'))
    stored('stored/duplicate_field', source=rows['denied'], error='{"type":"bad",' + json.dumps(legacy)[1:])
    stored('stored/bad_status', source=rows['denied'], error=dict(type='http_error', code=True, message='x'))
    stored('stored/denied_output', source=rows['denied'], output=done['output'])
    stored('stored/inconsistent_content', source=failed, error=dict(error, content=[]))
    stored('stored/invalid_flag', source=failed, output=json.dumps(dict(report, isError=1)))
    stored('stored/not_error', source=failed, output=json.dumps(dict(report, isError=False)))
    stored('stored/wrong_structured', source=failed, output=json.dumps(dict(report, structuredContent=[])))
    stored('stored/wrong_type', source=failed, error=dict(type='http_error', code=502, message='offline'))
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    data = runpy.run_path(str(BASE['DRIVER']))['capture'](json.loads(plan.read_bytes()), source, cases())
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, report in data['results'].items():
        print(sdk, sum(v[0] for v in report.values()), 'of', len(report))
