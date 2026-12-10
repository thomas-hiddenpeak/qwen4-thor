"""Replay the project lookup through the two sealed service packages."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples


def require(value, label):
    if not value:
        raise ValueError(label)


def checked_capture(role, archive):
    result = {}
    for name, row in archive.items():
        data = base64.b64decode(row['base64'], validate=True)
        require(hashlib.sha256(data).hexdigest() == row['sha256'], role + ' ' + name)
        if name in ('browser-call', 'browser-stream'):
            result[name] = [json.loads(line[6:]) for line in data.splitlines()
                            if line.startswith(b'data: ')]
        else:
            result[name] = json.loads(data)
    return result


def main():
    record = json.loads((HERE / 'managed.json').read_bytes())
    blob = (HERE / 'managed.http.json.gz').read_bytes()
    require(hashlib.sha256(blob).hexdigest() == record['captured_sha256'], 'wire archive')
    pkgs = (HERE / 'packages.json').read_bytes()
    require(hashlib.sha256(pkgs).hexdigest() == record['packages_sha256'], 'package identities')
    sealed = json.loads(pkgs)['programs']
    captured = json.loads(gzip.decompress(blob))
    verify_lease_samples(captured['lease'], captured['samples'])
    require(len(captured['samples']) == record['strict_samples']
            and not captured['samples'][-1]['pids'], 'strict sampling and cleanup')
    require(set(record['cases']) == set(captured['roles']) == {'primary', 'fallback'} and
            [record[k] for k in ('model_starts', 'model_requests', 'http_requests')] == [2, 4, 14],
            'bounded packaged requests')
    revision = record['revision']
    pids = set()
    for role, row in record['cases'].items():
        require(row['package'] == sealed[role]['manifest'] and row['binary'] == sealed[role]['binary']
                and row['model_generation'] == 1 and row['reached_business_ready']
                and row['normal_stop'] and row['ports_free'] and row['owned_pids_gone'], role + ' service')
        pids.add(row['model_pid'])
        data = checked_capture(role, captured['roles'][role])
        require(row['http_statuses'] == [201, 200, 200, 200, 200, 200, 404] and
                data['foreign-history']['error']['code'] == 'object_not_found' and
                row['earned_release_sha256'] == record['registered_predecessor_sha256'], 'tool source and isolation')
        issued = data['agent']['text']['format']
        require(issued['type'] == 'json_schema' and issued['schema'] == row['schema'], 'signed schema')
        stored = data['stored-responses']
        first, = [r for r in stored if not r['previous_response_id']]
        final, = [r for r in stored if r['previous_response_id'] == first['id']]
        require(len(stored) == 2 and all(r['text']['format']['strict'] and
                r['text']['format']['schema'] == row['schema'] and r['status'] == 'completed'
                for r in stored), 'effective generation schemas')
        call_item, = [i for i in first['output'] if i['type'] == 'function_call']
        final_message, = [i for i in final['output'] if i['type'] == 'message']
        require(call_item['call_id'] == row['call'] and call_item['name'] == 'read_release' and
                final_message['id'] == row['assistant'] and
                final_message['content'][0]['type'] == 'output_text' and
                final_message['content'][0]['text'] == row['answer'], 'stored model outputs')
        source = data['browser-call']
        thread, = [e['thread'] for e in source if e['type'] == 'thread.created']
        call, = [e['item'] for e in source if e['type'] == 'thread.item.done'
                 and e['item']['type'] == 'client_tool_call']
        require(thread['id'] == row['thread'] and call['id'] == row['call_item'] and
                call['call_id'] == row['call'] and call['name'] == 'read_release' and
                call['status'] == 'pending' and call['arguments'] == {}, 'model tool request')
        events = data['browser-stream']
        filled, = [e['item'] for e in events if e['type'] == 'thread.item.replaced'
                   and e['item']['id'] == call['id']]
        message, = [e['item'] for e in events if e['type'] == 'thread.item.done'
                    and e['item']['type'] == 'assistant_message']
        part, = message['content']
        require(filled['call_id'] == row['call'] and filled['output'] == {'revision': revision}
                and row['tool_runs'] == 1, 'tool result with its original ID')
        require(part['type'] == 'output_text' and message['id'] == row['assistant']
                and part['text'] == row['answer'] and
                json.loads(part['text'], object_pairs_hook=lambda pairs: pairs) == [('revision', revision)],
                'strict structured answer')
        browser, project = data['browser-history'], data['sdk-history']
        require(not browser['has_more'] and len(browser['data']) == 3 and browser['data'][-1] == message and
                [v['id'] for v in browser['data']] == [v['id'] for v in project['data']] and
                project['data'][-1]['content'] == [part], 'persisted tool history')
    require(pids == {p for s in captured['samples'] for p in s['pids']}, 'GPU process ownership')
    print('Replayed two sealed services, two real tool callbacks, strict schema answers and peer isolation.')


if __name__ == '__main__':
    main()
