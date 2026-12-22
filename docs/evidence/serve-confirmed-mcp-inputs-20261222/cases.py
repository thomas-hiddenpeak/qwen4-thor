"""Retain native project reads and derive ordered mutable conversation projections."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

SOURCE = Path(__file__).resolve().parent.parent / 'serve-mcp-mixed-resume-20261221'


def conversation(row, owner):
    """Switch only the parent selector. The hardware trace used previous_response_id."""
    parent, body = row['source'], row['body']
    assert body.pop('previous_response_id') == parent['resource']['id'] == row['reply']['previous_response_id']
    parent['request']['conversation'] = owner
    parent['resource']['conversation'] = dict(id=owner)
    parent['history'] = dict(inherited=dict(conversation=owner, items=[]))
    body['conversation'] = dict(id=owner)
    row['reply'].update(conversation=dict(id=owner), previous_response_id=None)


def captured(live, label):
    logs = {r['name']: r for r in live['requests']}
    parent, submit, get, inputs = [logs[label + '-' + k] for k in ('parent', 'submission', 'get', 'inputs')]
    assert all(r['status'] == 200 for r in (parent, submit, get, inputs))
    resource, reply = parent['response'], get['response']
    page = inputs['response']
    assert not page['has_more'] and page['data'][1:-2] == resource['output']
    assert inputs['path'] == '/v1/responses/' + reply['id'] + '/input_items?order=asc'
    assert page['data'][0]['content'] == [dict(type='input_text', text=parent['request']['input'])]
    _, call, _, proposal = resource['output']
    assert proposal['type'] == 'mcp_approval_request' and call['type'] == 'function_call'
    decision = dict(proposal=deepcopy(proposal), approve=label == 'allow')
    result = {call['call_id']: str(live['revision'])}
    src = dict(request=parent['request'], resource=resource, results=result, review=[decision])
    row = dict(source=src, body=submit['request'], rid=reply['id'], reply=reply)
    conversation(row, 'conv_' + label)
    return row, page['data']


def project(row):
    """CanonicalItem and the input-list view of an approval and optional tools."""
    parent = row['source']
    items = [dict(type='message', role='user', status='completed', id='question',
                  content=[dict(type='input_text', text=parent['request']['input'])])]
    items.extend(deepcopy(parent['resource']['output']))
    for index, submitted in enumerate(row['body']['input']):
        item = dict(submitted, id='result_' + str(index))
        if item['type'] == 'mcp_approval_response':
            item['request_id'] = item['approval_request_id']
        else:
            item['status'] = 'completed'
        items.append(item)
    return items


def cases():
    live = json.loads(gzip.decompress((SOURCE / 'thor.json.gz').read_bytes()))
    assert live['status'] == 'PASS' and live['revision'] == 794
    prior = runpy.run_path(str(SOURCE / 'cases.py'))['cases']()['rows']
    rows = {}
    for label, prefix in [('allow', 'approved'), ('deny', 'denied')]:
        recorded, history = captured(live, label)
        mixed = prior[prefix + '/conversation/key']
        only = deepcopy(prior[prefix + '/only/key'])
        conversation(only, 'conv_only')

        def add(name, base=mixed, outcome='answer', calls=2, limit=100):
            row = deepcopy(base)
            records = deepcopy(history) if base is recorded else project(row)
            src, body = row['source'], row['body']
            items = body['input']
            row['before'] = dict(conversation=src['request']['conversation'],
                                 items=deepcopy(records[:-len(items)]))
            row['proof'] = dict(call_ids=[i['call_id'] for i in items if 'call_id' in i])
            call, message = row['reply']['output']
            part = message['content'][0]
            assert call['status'] == ('completed' if label == 'allow' else 'failed')
            assert call['approval_request_id'] == src['review'][0]['proposal']['id']
            field = 'refusal' if part['type'] == 'refusal' else 'text'
            row['answer'] = [call['approval_request_id'], call['status'], part['type'], part[field]]
            pages = []
            for start in range(0, len(records), limit):
                chunk = records[start:start + limit]
                pages.append(dict(object='list', data=chunk, first_id=chunk[0]['id'], last_id=chunk[-1]['id'],
                                  has_more=start+limit < len(records)))
            row.update(pages=pages, limit=limit, budget=len(pages), calls=calls, outcome=outcome)
            rows[label + '/' + name] = row
            return row

        add('recorded', recorded, calls=5, limit=2)
        add('approval-only', only)
        add('mixed')
        add('snapshot', calls=4, limit=3)
        for name, value in [('null', None), ('empty', '')]:
            c = add(name)
            c['source']['review'][0]['reason'] = value
            c['body']['input'][1]['reason'] = value
            c['pages'][0]['data'][-2]['reason'] = value
        c = add('ref-implicit')
        first = c['pages'][0]['data'][-3]
        c['proof']['stored_items'] = [deepcopy(first)]
        c['body']['input'][0] = dict(id=first['id'])
        del c['body']['input'][2]['call_id']
        c = add('prewarm', only, outcome='rejected', calls=1)
        c['body']['prompt_cache_options'] = dict(prewarm=True)
        c['reply']['output'] = []
        usage = c['reply']['usage']
        usage.update(output_tokens=0, total_tokens=usage['input_tokens'])
        usage['output_tokens_details'] = dict(reasoning_tokens=0)
        c = add('null-id', only)
        c['body']['input'][0]['id'] = None
        # Changing just the request disagrees with the receipt. Changing
        # both still contradicts the originally reviewed parent.
        for name, requests in [('other-service', 1), ('both-changed', 2)]:
            c = add(name, outcome='rejected', calls=requests)
            c['body']['tools'][0]['server_url'] = 'https://other.invalid/mcp'
            if name == 'both-changed':
                c['reply']['tools'][0]['server_url'] = 'https://other.invalid/mcp'
        c = add('wrong-alias', outcome='rejected', calls=0)
        c['body']['input'][1]['request_id'] = 'mcpr_other'
        c = add('missing-receipt', outcome='rejected', calls=1)
        del c['reply']['output'][0]
        c = add('receipt-conflict', outcome='rejected', calls=1)
        c['source']['review'][0]['approve'] = c['body']['input'][1]['approve'] = label != 'allow'
        c['pages'][0]['data'][-2]['approve'] = label != 'allow'
        c = add('disconnect', outcome='disconnect', calls=4, limit=3)
        c['pages'][2] = 'disconnect'
        for name in ('unreviewed', 'other-review', 'edited-args', 'decision', 'reason', 'duplicate', 'target-list'):
            c = add(name, outcome='rejected', calls=0)
            reviewed, posted = c['source']['review'][0], c['body']['input'][1]
            if name == 'unreviewed':
                del c['source']['review']
            if name == 'other-review':
                reviewed['proposal']['id'] = 'mcpr_other'
            if name == 'edited-args':
                reviewed['proposal']['arguments'] += ' '
            if name == 'decision':
                posted['approve'] = not posted['approve']
            if name == 'reason':
                posted['reason'] = None
            if name == 'duplicate':
                c['body']['input'].append(deepcopy(posted))
            if name == 'target-list':
                c['proof']['call_ids'].insert(1, posted['approval_request_id'])
        for name in ('reason-added', 'alias', 'absent-alias', 'other-id', 'page-decision', 'swap', 'missing',
                     'wrong-result', 'wrong-receipt', 'wrong-args'):
            c = add(name, recorded if name == 'reason-added' else mixed, outcome='rejected',
                    calls=1 if name in ('wrong-receipt', 'wrong-args') else 2)
            page = c['pages'][0]
            approval, = [r for r in page['data'] if r['type'] == 'mcp_approval_response']
            if name == 'reason-added':
                approval['reason'] = None
            if name == 'alias':
                approval['request_id'] = 'other'
            if name == 'absent-alias':
                del approval['request_id']
            if name == 'other-id':
                approval['request_id'] = approval['approval_request_id'] = 'other'
            if name == 'page-decision':
                approval['approve'] = not approval['approve']
            if name == 'swap':
                page['data'][-3], page['data'][-2] = page['data'][-2], page['data'][-3]
            if name == 'missing':
                del page['data'][-2]
            if name == 'wrong-result':
                page['data'][-1]['output'] = '795'
            if name == 'wrong-receipt':
                c['reply']['output'][0]['approval_request_id'] = 'other'
            if name == 'wrong-args':
                c['reply']['output'][0]['arguments'] += ' '
    return rows
