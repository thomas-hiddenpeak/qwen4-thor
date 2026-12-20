"""Replay stored Thor search receipts through the standalone clients offline."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-deferred-mcp-20261220'
FILES = HERE.parent / 'serve-file-search-receipts-20261216'
WEB = HERE.parent / 'serve-hosted-output-readers-20261216'
RECOVERY = HERE.parent / 'serve-shell-receipt-ownership-20261220'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def fixtures():
    files, web = (runpy.run_path(str(path / 'cases.py'))['cases']() for path in (FILES, WEB))
    direct = {}
    for family, group in [('file', files), ('web', web)]:
        for name, case in group.items():
            case['request']['stream'] = case['events'] is not None
            direct[family + '/' + name] = case

    def change(case, key, patch):
        candidate = deepcopy(case)
        candidate['valid'] = False
        response = candidate['response']
        if patch is None:
            del response['tools']
        elif isinstance(patch, list):
            response['tools'] = patch
        else:
            response['tools'][0].update(patch)
        if candidate['events'] and not candidate['fallback']:
            candidate['events'][-1]['response'] = deepcopy(response)
        direct['echo/' + key] = candidate

    for name in ('thor-json', 'thor-stream', 'thor-get', 'included-sse', 'get-suffix', 'lost-terminal'):
        change(files[name], name + '/store', dict(vector_store_ids=['vs_other']))
        change(files[name], name + '/filter', dict(filters=dict(type='eq', key='version', value=3)))
        change(files[name], name + '/rank', dict(ranking_options=dict(ranker='auto', score_threshold=0)))
        change(files[name], name + '/missing', None)
    for name in ('cite', 'cite-stream', 'primary-images', 'primary-hidden', 'fallback-suffix', 'primary-lookup'):
        change(web[name], name + '/domain', dict(filters=dict(blocked_domains=['example.org'])))
        change(web[name], name + '/location', dict(user_location=dict(type='approximate', country='CN')))
        change(web[name], name + '/alias', dict(type='web_search_2025_08_26'))
        change(web[name], name + '/access', dict(external_web_access=name == 'cite-stream'))
        change(web[name], name + '/image', dict(image_settings=dict(max_results=2, caption=False)))
        change(web[name], name + '/empty', [])

    for name, rows in [
        ('two-stores', [dict(type='file_search', vector_store_ids=['vs_a', 'vs_b'])]),
        ('two-searches', [dict(type='file_search', vector_store_ids=[v]) for v in ('vs_a', 'vs_b')]),
        ('typed-filter', [dict(type='file_search', vector_store_ids=['vs_a'], max_num_results=2,
                               filters=dict(type='eq', key='rank', value=3),
                               ranking_options=dict(ranker='auto', score_threshold=0))]),
    ]:
        case = deepcopy(files['thor-get'])
        case['request']['tools'] = rows
        case['response']['tools'] = [dict(reversed(list(row.items()))) for row in rows]
        direct['paired/' + name] = case
        altered = deepcopy(rows)
        if name == 'two-searches':
            altered.reverse()
        elif name == 'two-stores':
            altered[0]['vector_store_ids'].reverse()
        else:
            altered[0]['filters']['value'] = False
        change(case, name, altered)

    for alias in ('web_search_preview', 'web_search_preview_2025_03_11'):
        case = deepcopy(web['cite-hidden'])
        case['request']['tools'] = [dict(type=alias, search_context_size='low')]
        case['response']['tools'] = deepcopy(case['request']['tools'])
        for where in ('request', 'response'):
            case[where]['tool_choice'] = dict(type=alias)
        direct['paired/' + alias] = case
        change(case, alias, dict(type='web_search'))

    # The header still echoes the initial declarations. The effective
    # catalog after history, however, governs the retrieved results.
    def additional(*tools):
        return dict(type='additional_tools', role='developer', tools=list(tools))

    for name, base, patch in [
        ('store', files['thor-get'], dict(max_num_results=1)),
        ('images', web['primary-images'], dict(image_settings=dict(max_results=1, caption=False))),
        ('sources', web['cite'], dict(filters=dict(allowed_domains=['example.invalid']))),
    ]:
        original = base['request']['tools'][0]
        narrowed = dict(original, **patch)
        for order, tools, valid in [('narrow', [original, narrowed], False),
                                    ('widen', [narrowed, original], True),
                                    ('sibling', [narrowed], True)]:
            case = deepcopy(base)
            if case['get'] is None:
                case['get'] = case['request']['include']
            case['request']['input'] = [additional(t) for t in tools] + [dict(role='user', content='query')]
            if order == 'sibling':
                sibling = (dict(original, vector_store_ids=['vs_other']) if name == 'store'
                           else dict(original, type='web_search_2025_08_26'))
                for k in ('request', 'response'):
                    case[k]['tools'] = [original, sibling]
            case['valid'] = valid
            direct[f'history/{name}/{order}'] = case

    # Review found that both hits in the earlier "typed-filter" positive
    # were missing rank. Preserve the exact case and correct the verdict.
    missing = direct['paired/typed-filter']
    assert all(hit['attributes'] == {} for hit in missing['response']['output'][0]['results'])
    missing['valid'] = False
    matched = deepcopy(missing)
    for hit in matched['response']['output'][0]['results']:
        hit['attributes']['rank'] = 3
    matched['valid'] = True
    direct['filter/matched'] = matched
    for op, operand, valid in [('eq', 3, True), ('ne', 3, False), ('gte', 4, False),
                               ('lt', 4, True), ('lte', 3, True), ('gt', 3, False),
                               ('in', ['3', 4], False), ('nin', ['3', 4], True)]:
        case = deepcopy(matched)
        predicate = dict(type=op, key='rank', value=operand)
        for where in ('request', 'response'):
            case[where]['tools'][0]['filters'] = predicate
        case['valid'] = valid
        direct['filter/' + op] = case
    for name in ('missing-ne', 'missing-nin', 'empty-store', 'history', 'two-filters', 'nested', 'partial'):
        case = deepcopy(matched)
        tool = case['request']['tools'][0]
        hits = case['response']['output'][0]['results']
        if name.startswith('missing-'):
            hits[1]['attributes'] = None
            op = name[8:]
            tool['filters'] = dict(type=op, key='rank', value=4 if op == 'ne' else [4])
        elif name == 'empty-store':
            tool['vector_store_ids'] = []
        elif name == 'history':
            replacement = dict(tool, filters=dict(key='rank', value=4))
            case['request']['input'] = [additional(replacement), dict(role='user', content='query')]
        elif name == 'two-filters':
            hits[1]['attributes']['rank'] = 4
            case['request']['tools'].append(dict(tool, filters=dict(type='eq', key='rank', value=4)))
        else:
            tool['filters'] = dict(type='and', filters=[dict(key='rank', value=3),
                dict(type='or', filters=[dict(type='in', key='rank', value=[3, 4])])])
            if name == 'partial':
                hits[1]['attributes']['rank'] = 4
        case['response']['tools'] = deepcopy(case['request']['tools'])
        case['valid'] = name == 'nested'
        direct['filter/' + name] = case

    recovery = {}
    for name, source in [('file', files['hidden-sse']), ('web', web['primary-default-stream'])]:
        variants = ['valid', 'options', 'numeric', 'wrong-type', 'opening']
        if name == 'file':
            variants.extend(['large', 'rounded'])
        for variant in variants:
            for mode in ('get', 'stream', 'resume'):
                if variant == 'opening' and mode != 'stream':
                    continue
                case = deepcopy(source)
                body, result, events = case['request'], case['response'], case['events']
                body['stream'] = True
                if name == 'file':
                    def put(tool, number):
                        tool['max_num_results'] = number
                else:
                    def put(tool, number):
                        tool['image_settings']['max_results'] = number
                if variant in ('numeric', 'wrong-type'):
                    for target in [body, result] + [e['response'] for e in events if 'response' in e]:
                        put(target['tools'][0], 2)
                    put(result['tools'][0], 2.0 if variant == 'numeric' else '2')
                if variant in ('large', 'rounded'):
                    value = 1e23 if variant == 'large' else 9007199254740992
                    for target in [body, result] + [e['response'] for e in events if 'response' in e]:
                        target['tools'][0]['filters'] = dict(type='eq', key='rank', value=value)
                    if variant == 'rounded':
                        result['tools'][0]['filters']['value'] += 1
                if variant in ('options', 'opening'):
                    changed = events[0]['response'] if variant == 'opening' else result
                    changed['tools'][0].update(dict(vector_store_ids=['vs_wrong']) if name == 'file'
                                               else dict(external_web_access=False))
                events[-1]['response'] = result
                after = 1 if mode == 'resume' else None
                wire = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n'
                               for e in events[2 if mode == 'resume' else 0:])
                for beta in (False, True):
                    key = f'{name}/{variant}/{mode}/{beta}'
                    recovery[key] = dict(body=body, mode=mode, rid=result['id'], saved=json.dumps(result),
                                         wire=wire, after=after, beta=beta, last=events[-1]['sequence_number'],
                                         valid=variant in ('valid', 'numeric', 'large'))
    return direct, recovery


def collect(work, sdk, groups, pins):
    for side, receipt in pins.items():
        assert sha256((work / (side + '.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work / side / path).read_bytes()).hexdigest() == digest

    def run(args):
        side, tag, index = args
        root = work / side
        driver = (RECOVERY / 'read') if index else (FILES / 'worker')
        if not index:
            root = root / 'tools/serve_responses'
        if tag.startswith('python-'):
            cmd = [sdk[tag], '-IBWignore', driver.with_suffix('.py'), root]
        else:
            cmd = ['node', driver.with_suffix('.mjs'), root, sdk[tag], tag[5:]]
        payload = json.dumps(groups[index]).encode()
        result = json.loads(subprocess.run(cmd, input=payload, stdout=subprocess.PIPE,
                                           check=True, timeout=90).stdout)
        assert result.pop('tag' if index else 'sdk') == tag
        return side, tag, result

    records = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, tag, output in pool.map(run, [(s, t, i) for s in pins for t in TAGS for i in range(2)]):
            records[side].setdefault(tag, {}).update(output)
    path = work / 'observations.json.gz'
    path.write_bytes(gzip.compress(json.dumps(records, separators=(',', ':')).encode(), mtime=0))
    return path


def check(records, groups):
    assert set(records) == {'old', 'new'}
    counts = dict(positive=0, stopped=0, preserved=0)
    for side, versions in records.items():
        assert set(versions) == set(TAGS)
        for tag, clients in versions.items():
            assert set(clients) == ({'results', 'node'} if tag.startswith('node-')
                                    else {'results', 'sync', 'asynchronous'})
            for client, observations in clients.items():
                direct = client == 'results'
                rows = groups[0 if direct else 1]
                assert observations.keys() == rows.keys()
                for key, current in observations.items():
                    row = rows[key]
                    valid = row['valid']
                    accepted = current[0] == 'accepted' if direct else current[1] == 'completed'
                    old = (key.startswith(('echo/', 'filter/')) or key == 'paired/typed-filter'
                           or key.endswith('/narrow')) if direct else not valid
                    assert accepted == (valid or (side == 'old' and old)), (side, tag, client, key, current)
                    if direct:
                        assert current[3] == (['POST'] if row['get'] is None else
                                              ['GET', 'GET'] if row['fallback'] else ['GET'])
                        if not accepted:
                            assert not current[2]
                            if key.startswith('echo/'):
                                assert current[1] == (1 if row['events'] else None)
                                expected = ('Invalid discovery tool list' if key.endswith('/missing')
                                            else 'Response search declaration differs from request')
                                assert current[0] == expected
                            if key.startswith('filter/') or key == 'paired/typed-filter':
                                assert current[0] == 'Invalid file search receipt'
                            if key.endswith('/narrow'):
                                kind = 'file' if key == 'history/store/narrow' else 'web'
                                assert current[:3] == [f'Invalid {kind} search receipt', None, False]
                        elif row['fallback']:
                            assert current[1:3] == [1, False]
                        if accepted and row['events'] and not row['fallback']:
                            assert current[1:3] == [row['events'][-1]['sequence_number'], True]
                    else:
                        stream = row['mode'] != 'get'
                        position = None if not stream or '/opening/' in key else 1
                        if stream and accepted:
                            position = row['last']
                        assert current == [[stream], 'completed' if accepted else 'rejected',
                                           stream and accepted, position], (side, tag, client, key, current)
                    if side == 'new':
                        counts['positive' if valid else 'stopped' if old else 'preserved'] += 1
    return counts


def review_controls(groups):
    # These observations reproduce the review findings on the rejected
    # candidate. They overlap the final pairs and do not increase totals.
    data = json.loads(gzip.decompress((HERE / 'review.json.gz').read_bytes()))
    assert data['archive'] == 'f2ce9166eab698d871f28f5221b23010c05367e72f7954885925303574b0091d'
    assert set(data['precision']) == set(data['original']) == set(TAGS)
    keys = {name for name in groups[1] if '/large/' in name or '/rounded/' in name}
    assert len(keys) == 12 and not groups[0]['paired/typed-filter']['valid']
    for tag, clients in data['precision'].items():
        assert data['original'][tag] == ['accepted', None, False, ['GET']]
        node = tag.startswith('node-')
        assert set(clients) == ({'node'} if node else {'sync', 'asynchronous'})
        for rows in clients.values():
            assert rows.keys() == keys
            for name, observation in rows.items():
                assert observation[1] == ('completed' if node else 'rejected'), (tag, name, observation)


def main():
    def load(path):
        return json.loads(path.read_bytes())

    pins = dict(old=load(PREVIOUS / 'readback.json'), new=load(HERE / 'readback.json'))
    assert pins['new']['previous_archive_sha256'] == pins['old']['final_archive_sha256']
    old, new = (p['files'] for p in pins.values())
    assert len(old) == 8 and old.keys() == new.keys()
    assert sorted(k for k in old if old[k] != new[k]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    for path, digest in new.items():
        assert sha256((HERE.parents[2] / path).read_bytes()).hexdigest() == digest
    groups = fixtures()
    review_controls(groups)
    path = HERE / 'observations.json.gz'
    if len(sys.argv) == 3:
        work, sdk = map(Path, sys.argv[1:])
        path = collect(work, load(sdk), groups, pins)
    print([len(g) for g in groups], check(json.loads(gzip.decompress(path.read_bytes())), groups))


if __name__ == '__main__':
    main()
