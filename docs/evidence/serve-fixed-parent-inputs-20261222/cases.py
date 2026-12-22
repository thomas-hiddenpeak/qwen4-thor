"""Recover fixed-parent submissions with the captured selector and canonical input lists."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
MCP = HERE.parent / 'serve-confirmed-mcp-inputs-20261222'
VIDEO = HERE.parent / 'serve-confirmed-tool-inputs-20261222'
NATIVE = HERE.parent / 'serve-mcp-mixed-resume-20261221'


def fixed(row):
    row = deepcopy(row)
    source, body, reply = row['source'], row['body'], row['reply']
    source['history'] = None
    for field in ('request', 'resource'):
        del source[field]['conversation']
    del body['conversation'], reply['conversation']
    parent_id = source['resource']['id']
    row['before'] = dict(previous_response_id=parent_id, items=row['before']['items'])
    body['previous_response_id'] = reply['previous_response_id'] = parent_id
    return row


def cases():
    wire = json.loads(gzip.decompress((NATIVE / 'thor.json.gz').read_bytes()))
    native = {item['name']: item for item in wire['requests']}
    mixed = runpy.run_path(str(MCP / 'cases.py'))['cases']()
    video = runpy.run_path(str(VIDEO / 'cases.py'))['cases']()
    decisions, results = {}, {}
    for label in ('allow', 'deny'):
        get = fixed(mixed[label + '/recorded'])
        parent = native[label + '-parent']
        submitted = native[label + '-submission']
        response = native[label + '-get']
        page = native[label + '-inputs']['response']
        assert get['source']['request'] == parent['request'] and get['source']['resource'] == parent['response']
        assert get['body'] == submitted['request'] and get['reply'] == response['response']
        assert [row for p in get['pages'] for row in p['data']] == page['data']
        assert get['before']['items'][1:] == parent['response']['output']
        assert get['body']['previous_response_id'] == get['before']['previous_response_id'] == parent['response']['id']
        assert not page['has_more'] and get['rid'] == get['reply']['id']
        decisions[label + '/captured'] = get
        full = deepcopy(get)
        full.update(pages=[page], limit=20, budget=1, calls=2)
        decisions[label + '/single'] = full
        for name in ('approval-only', 'mixed', 'ref-implicit', 'disconnect', 'prewarm', 'wrong-args', 'wrong-result'):
            decisions[label + '/' + name] = fixed(mixed[label + '/' + name])

        for fault, calls in [('no-parent', 0), ('foreign-snapshot', 0), ('both', 0), ('sibling', 1),
                             ('unrelated', 1), ('other-branch', 5), ('wrong-page', 3), ('lost-parent', 0),
                             ('missing-result', 0), ('cycle', 0), ('not-stored', 0)]:
            case = deepcopy(get)
            case.update(calls=calls, outcome='rejected')
            if fault == 'no-parent':
                del case['body']['previous_response_id']
            if fault == 'foreign-snapshot':
                case['before']['previous_response_id'] = 'resp_other'
            if fault == 'both':
                case['body']['conversation'] = 'conv_other'
            if fault == 'sibling':
                case['reply']['id'] = 'resp_sibling'
            if fault == 'unrelated':
                case['reply']['previous_response_id'] = 'resp_other'
            if fault == 'other-branch':
                row, = [r for part in case['pages'] for r in part['data'] if r['type'] == 'function_call_output']
                row['output'] = '795'
            if fault == 'wrong-page':
                case['pages'][1] = case['pages'][0]
            if fault == 'lost-parent':
                case['source']['request']['previous_response_id'] = 'resp_older'
                case['source']['resource']['previous_response_id'] = 'resp_older'
            if fault == 'missing-result':
                case['body']['input'] = [r for r in case['body']['input'] if r['type'] == 'mcp_approval_response']
                case['proof']['call_ids'] = []
                case['source']['results'] = {}
            if fault == 'cycle':
                case['source']['request']['previous_response_id'] = case['rid']
                case['source']['resource']['previous_response_id'] = case['rid']
                case['source']['history'] = dict(inherited=dict(previous_response_id=case['rid'], items=[]))
            if fault == 'not-stored':
                case['source']['request']['store'] = case['source']['resource']['store'] = False
            decisions[label + '/' + fault] = case

    for name in ('capture', 'mixed-id', 'omitted', 'references', 'program', 'custom-reference',
                 'bad-cursor', 'foreign-owner', 'foreign-response', 'disconnect', 'early-end', 'extra'):
        results[name] = fixed(video[name])
        if name == 'foreign-owner':
            results[name]['reply']['conversation'] = dict(id='conv_other')
    for kind in ('previous_response_id', 'conversation'):
        case = fixed(video['capture'])
        src = case['source']
        anchor = 'resp_older' if kind == 'previous_response_id' else 'conv_older'
        src['request'][kind] = anchor
        src['resource'][kind] = anchor if kind == 'previous_response_id' else dict(id=anchor)
        # Only the parent's original request can inherit this directory.
        catalog = src['request']['input'].pop(0)
        src['history'] = dict(inherited={kind: anchor, 'items': [catalog]})
        results[kind] = case
        changed = deepcopy(case)
        changed['source']['history']['inherited'][kind] = 'other'
        changed.update(outcome='rejected', calls=0)
        results[kind + '-rebound'] = changed
    return dict(project=decisions, media=results)
