"""Replay complete tool follow-ups against independently checked project records."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-tool-key-inputs-20261222'
RECORDS = {k:v['record'] for k,v in json.loads((HERE/'records.json').read_bytes()).items()}


def cases():
    rows = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    trusted = RECORDS['current']['source']
    assert trusted['text'] == RECORDS['older']['source']['text']
    assert trusted['sha256'] != RECORDS['older']['source']['sha256']
    expected = dict(title=trusted['text'].splitlines()[0].removeprefix('1: # '),
                    citation=trusted['citation'])
    base = rows['allow/captured']
    call, msg = base['reply']['output']
    original = json.loads(json.loads(call['output'])['content'][0]['text'])
    assert original['ok'] is True and original['source'] == trusted
    assert json.loads(msg['content'][0]['text']) == expected
    refusal = dict(type='refusal',refusal='The source cannot be returned.')
    video = dict(rev=794,start='red',end='blue')
    assert rows['video/capture']['answer'] == video

    def add(label, source='allow/captured', *, outcome='answer', calls=None):
        assert label not in samples
        row = deepcopy(rows[source])
        row.update(expected=video if row['body'].get('stream') else expected,
                   outcome=outcome, calls=(1+len(row['pages']) if calls is None else calls))
        if 'review' in row['source'] and outcome != 'pending':
            record = RECORDS['current' if source=='allow/captured' else 'older']
            assert json.loads(row['reply']['output'][0]['output'])['structuredContent'] == record
            row['record'] = record
        samples[label] = row
        return row

    def document(label, outcome='rejected', calls=1):
        return add(label, outcome=outcome, calls=calls)['reply']['output']

    for key in ('allow/captured','allow/approval-only','allow/ref-implicit',
                'video/capture','video/program','split/sync/two-appends','split/mixed/async-first'):
        add(key,key)

    article = deepcopy(msg)
    article.update(id='msg_intro', phase='commentary')
    article['content'][0]['text'] = '{"title":"intermediate"}'
    for label in ('intro','intro-refused','child-refused'):
        output = document(label,'no-answer' if label=='intro-refused' else 'answer',None)
        output[-1]['phase'] = 'final_answer'
        update = deepcopy(article)
        if label!='intro':
            update['content'] = [refusal]
        if label=='child-refused':
            update['agent'] = dict(agent_name='assistant')
        output.insert(-1,update)
    document('refused','no-answer',None)[-1]['content'] = [refusal]
    document('mixed-refusal')[-1]['content'].append(refusal)
    document('late-intro').append(article)
    document('only-intro')[-1]['phase'] = 'commentary'
    document('duplicate').append(dict(msg,id='msg_duplicate'))
    for name, payload in (
        ('wrong-type',dict(expected,title=794)),('wrong-citation',dict(expected,citation='[docs/README.md:L1-L3]')),
        ('missing',dict(title=expected['title'])),('other-title',dict(expected,title='Another document')),
    ):
        output = document(name,'business-mismatch',None) if name=='other-title' else document(name)
        output[-1]['content'][0]['text'] = json.dumps(payload)
    for suffix, key, swapped in [('current','allow/captured','older'),('older','allow/approval-only','current')]:
        item = add('stale-'+suffix,key,outcome='business-mismatch')
        item['record'] = RECORDS[swapped]
    for field in ('plain','structured','link','duplicate-key','nearby','is-error'):
        call = document('source-'+field,'business-mismatch',None)[0]
        envelope = json.loads(call['output'])
        part = envelope['content'][0]
        if field == 'plain':
            part['text'] = json.dumps(RECORDS['older'])
        elif field == 'structured':
            envelope['structuredContent'] = RECORDS['older']
        elif field == 'link':
            envelope['content'][1]['uri'] = 'project://docs/STATUS.md'
        elif field == 'duplicate-key':
            part['text'] = '{"ok":false,' + part['text'][1:]
        elif field == 'nearby':
            part['text'] = part['text'].replace('318}', '318.0000000000000000001}')
            assert '318.' in part['text']
        else:
            envelope['isError'] = True
        call['output'] = json.dumps(envelope,ensure_ascii=False)

    document('approval-id')[0]['approval_request_id'] = 'mcpr_unrelated'
    document('missing-call').pop(0)
    document('mismatched-format')[-1]['phase'] = 'final_answer'
    samples['mismatched-format']['reply']['text']['format']['name'] = 'other'
    note = add('changed-result',outcome='rejected')
    note['pages'][-1]['data'][0]['output'] = '795'
    for name, source in [('doc','allow/captured'),('movie','video/capture')]:
        row = add(name+'-lost-page',source,outcome='disconnect')
        row['pages'][-1] = 'disconnect'
    add('lost-start','receipt/truncated',outcome='rejected',calls=1)
    add('pending','receipt/queued',outcome='pending',calls=1)
    # A plausible answer in a failed or incomplete response must not be published.
    for state in ('failed','incomplete'):
        final = add(state,outcome='rejected',calls=1)['reply']
        final.update(status=state,completed_at=None)
        if state=='failed':
            final['error'] = dict(code='server_error',message='reading failed')
        else:
            final['incomplete_details'] = dict(reason='max_output_tokens')
    add('disavowed',outcome='rejected',calls=0)['source']['review'][0]['approve'] = False

    result = {}
    for label, row in samples.items():
        if label!='lost-start':
            item = deepcopy(row)
            if isinstance(item['reply'],str):
                # GET returns the terminal object, even for a streaming creation.
                events = [json.loads(line[6:]) for line in item['reply'].splitlines()
                          if line.startswith('data: {')]
                assert events[-1]['type'] == 'response.completed'
                item['reply'] = events[-1]['response']
            result['get/'+label] = dict(item,lookup=False)
        result['key/'+label] = dict(row,lookup=True)
    return result
