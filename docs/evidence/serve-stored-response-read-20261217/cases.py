"""Use two retained device traces as the source for single-GET cases."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-responses-creation-receipt-20261217'
TOOLS = HERE.parent/'serve-project-receipt-recovery-20261217'
INCLUDE = [
    'file_search_call.results', 'web_search_call.results', 'web_search_call.action.sources',
    'message.input_image.image_url', 'computer_call_output.output.image_url',
    'code_interpreter_call.outputs', 'reasoning.encrypted_content', 'message.output_text.logprobs',
]


def trace(directory):
    with gzip.open(directory/'observation.json.gz') as data:
        return json.load(data)['after']['business']


def cases():
    prior, current = trace(PRIOR), trace(TOOLS)
    create = {r['name']:json.loads(r['body']) for r in prior['requests']
              if r['name'] in ('background-0','sse-0')}
    rows = []
    for name, source, label, original in (
            ('queued',prior,'background-0',create['background-0']),
            ('processing',prior,'poll-0',create['background-0']),
            ('completed',prior,'poll-2',create['background-0']),
            ('foreground-sse',prior,'sse-detail',create['sse-0']),
            ('tool',current,'call-detail',current['applications']['begin']['request']['body']),
            ('answer',current,'answer-detail',current['applications']['dispatch']['request']['body'])):
        raw = source['wire'][label]
        obj = json.loads(raw)
        assert obj['background'] == original.get('background',False)
        rows.append(dict(name=name, source=label, body=original, id=obj['id'], raw=raw, status=200,
                         outcome=obj['status'], selector=False, include=[]))
    sources = {r['name']:r for r in rows}
    def add(name, source, change=None, **kw):
        row = dict(deepcopy(sources[source]),name=name,**kw)
        if change is not None:
            obj = json.loads(row['raw'])
            change(obj)
            row.update(raw=json.dumps(obj), outcome='invalid')
        rows.append(row)
    add('multi-agent','processing',selector=True)
    add('explicit-get','completed',include=['reasoning.encrypted_content','web_search_call.action.sources'])
    add('changed-id','queued',lambda o:o.update(id=sources['tool']['id']))
    add('changed-job','tool',lambda o:o.update(metadata={'job':'different','turn':'call'}))
    add('changed-owner-context','answer',lambda o:o.update(previous_response_id=sources['queued']['id']))
    add('changed-instructions','tool',lambda o:o.update(instructions='other'))
    add('changed-mode','processing',lambda o:o.update(background=False))
    add('changed-sampling','completed',lambda o:o.update(temperature=0.7))
    add('changed-tools','tool',lambda o:o['output'][0].update(name='read_another_record'))
    add('changed-schema','tool',lambda o:o['output'][0].update(arguments='{"path":"other"}'))
    add('changed-status','queued',lambda o:o.update(completed_at=o['created_at']))
    add('changed-store','answer',lambda o:o.update(store=False))
    add('other-tenant','answer',raw=current['wire']['foreign'],status=404,outcome=404)
    for status in (429,503):
        add('retryable-'+str(status),'tool',raw=json.dumps({'error':{'message':'fixture','code':'busy'}}),
            status=status,outcome=status)
    return rows
