"""Replay signed ChatKit history reads and the device lease for both native programs."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def check(test, label):
    if not test:
        raise ValueError(label)


def packed(name, expected):
    raw = (HERE / name).read_bytes()
    check(hashlib.sha256(raw).hexdigest() == expected, name)
    return json.loads(gzip.decompress(raw))


def main():
    doc = json.loads((HERE / 'device.json').read_bytes())
    wire = packed('device.http.json.gz', doc['browser_capture_sha256'])
    monitoring = packed('device.lease.json.gz', doc['monitor_capture_sha256'])
    check(hashlib.sha256((HERE / 'receipt.json').read_bytes()).hexdigest() ==
          doc['storage_evidence_sha256'], 'host evidence')
    check(set(doc['programs']) == set(wire) == {'primary', 'fallback'}, 'program roles')
    expected = doc['stable_registered_predecessor']
    schemas = doc['published_declarations']
    # The source hash pins this particular reviewed declaration. Later schema
    # versions can retain the captured behavior while changing the bundle.
    check(len(schemas['candidate']['schema_sha256']) == 64 and schemas['candidate']['browser_101'] and
          not schemas['candidate']['internal_row'], 'reviewed public schema')
    check(all(v['project_100'] and not v['project_101'] and v['visible']
          for v in [schemas['candidate'], *schemas['parents'].values()]), 'management page limit')
    programs = set()
    pids = set()
    for role, record in doc['programs'].items():
        parent = schemas['parents'][role]
        check(parent['package'] == record['predecessor'] and not parent['browser_101'] and
              parent['internal_row'], role + ' original packaged declaration')
        programs.add((record['source'], record['binary'], record['protocol']))
        pids.add(record['model_pid'])
        calls = record['calls']
        check(len(calls) == len({row['trace'] for row in calls}) == 12, role + ' client requests')
        check([c['status'] for c in calls[-2:]] == [400, 404] and
              all(c['status'] in (200, 201) for c in calls[:-2]), role + ' project boundaries')
        bodies = {}
        for label, item in wire[role].items():
            raw = base64.b64decode(item['base64'], validate=True)
            check(hashlib.sha256(raw).hexdigest() == item['sha256'], role + ' ' + label)
            if label == 'created.wire':
                events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: ')]
                check(events and not any(e['type'] == 'error' for e in events), role + ' browser stream')
                thread = next(e['thread']['id'] for e in events if e['type'] == 'thread.created')
                messages = [e['item'] for e in events if e['type'] == 'thread.item.done']
            else:
                bodies[label] = json.loads(raw)
        check(record['thread'] == thread and [m['type'] for m in messages] ==
              ['user_message', 'assistant_message'], role + ' real turn')
        answer = json.loads(''.join(part['text'] for part in messages[1]['content']))
        check(answer == record['assistant_answer'] == {'revision': expected}, role + ' release lookup')
        ids = [m['id'] for m in messages]
        check(ids == record['ids'] and len(set(ids)) == 2, role + ' persistent IDs')
        complete = dict(data=messages, has_more=False)
        check(bodies['reopened.wire']['items'] == bodies['wide-items.wire'] ==
              bodies['max-items.wire'] == complete, role + ' positive page sizes')
        wide = bodies['wide-threads.wire']
        check([t['id'] for t in wide['data']] == [thread] and not wide['has_more'] and
              'after' not in wide, role + ' thread page')
        check(bodies['first.wire'] == dict(data=[messages[0]], has_more=True, after=ids[0])
              and bodies['continued.wire'] == dict(data=[messages[1]], has_more=False), role + ' continuation')
    check(len({source for source, _, _ in programs}) == len({binary for _, binary, _ in programs}) ==
          len({protocol for _, _, protocol in programs}) == len(pids) == 2, 'distinct native programs')
    samples = monitoring['samples']
    verify_lease_samples(monitoring['exit'], samples)
    check(monitoring['exit']['lease_inherited_by_child'] and not samples[-1]['pids'] and
          {pid for row in samples for pid in row['pids']} == pids and
          len(samples) == doc['strict_samples'], 'GPU ownership and cleanup')
    print('Verified two independent native business turns, persisted pages and strict GPU cleanup.')


if __name__ == '__main__':
    main()
