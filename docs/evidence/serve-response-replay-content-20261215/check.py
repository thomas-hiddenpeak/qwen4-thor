"""Exercise only the persisted read path. No tools or network are invoked."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import corpus


def digest(text):
    return sha256(text.encode()).hexdigest()


def records():
    originals = {}
    for name, events, source, body, wire in corpus.cases():
        if name.endswith('-cancel-prefix'):
            # These are partial live captures, not the saved cancellation journal.
            continue
        assert body and [e['sequence_number'] for e in events] == list(range(len(events)))
        originals[name] = dict(events=events, response=body, request={'stream': True}, history=[])
        yield name, originals[name], dict(original=digest(wire), resource=source)

    mutations = [
        ('text-delta', 'probability', 'output_text.delta', None, 'delta', '7'),
        ('summary-delta', 'summary', 'reasoning_summary_text.delta', None, 'delta', 'other'),
        ('refusal-done', 'refusal', 'refusal.done', None, 'refusal', 'other'),
        ('web-source', 'web-offline', 'output_text.annotation.added', None, 'annotation', {'type': 'url_citation', 'url': 'https://example.org/'}),
        ('audio-transcript', 'audio-replay', 'audio.transcript.delta', None, 'delta', 'other'),
        ('item-role', 'probability', 'output_item.added', 'message', 'role', 'user'),
        ('part-content', 'probability', 'content_part.added', None, 'part', {'type':'output_text','text':'uncommitted','logprobs':[],'annotations':[]}),
        ('part-missing', 'probability', 'content_part.added', None, None, None),
        ('part-index', 'probability', 'output_text.delta', None, 'content_index', 1),
        ('part-other', 'probability', 'output_text.delta', None, 'item_id', 'msg_other'),
        ('part-finished', 'probability', 'content_part.done', None, 'part', {'type':'output_text','text':'42','logprobs':[],'annotations':[]}),
        ('part-not-closed', 'probability', 'content_part.done', None, None, None),
        ('missing-token', 'probability', 'output_text.delta', None, 'logprobs', []),
        ('unreported-token', 'probability', 'output_text.done', None, 'logprobs', []),
        ('text-loss', 'probability', 'output_text.delta', None, None, None),
        ('text-done', 'probability', 'output_text.done', None, 'text', '72'),
        ('text-absent', 'probability', 'output_text.done', None, None, None),
        ('file-index', 'file-hidden', 'output_text.annotation.added', None, 'annotation_index', 1),
        ('file-missing', 'file-hidden', 'output_text.annotation.added', None, None, None),
        ('reasoning-delta', 'summary', 'reasoning_text.delta', None, 'delta', 'other'),
        ('reasoning-end', 'summary', 'reasoning_text.done', None, 'text', 'other'),
        ('summary-hidden', 'summary', 'reasoning_summary_part.added', None, 'summary_index', 1),
        ('summary-end', 'summary', 'reasoning_summary_text.done', None, 'text', 'other'),
        ('summary-lost', 'summary', 'reasoning_summary_part.done', None, None, None),
        ('refusal-type', 'refusal', 'refusal.delta', None, 'type', 'response.output_text.delta'),
        ('refusal-delta', 'refusal', 'refusal.delta', None, 'delta', 'other'),
        ('compaction-start', 'compaction', 'output_item.added', 'compaction', 'encrypted_content', 'other'),
        ('compaction-cross', 'compaction', 'compaction.compacting', None, 'item_id', 'cmp_other'),
        ('compaction-lost', 'compaction', 'compaction.compacting', None, None, None),
        ('pcm-delta', 'audio-replay', 'audio.delta', None, 'delta', 'AAAA'),
        ('pcm-missing', 'audio-replay', 'audio.delta', None, None, None),
        ('pcm-done', 'audio-replay', 'audio.done', None, None, None),
        ('transcript-lost', 'audio-replay', 'audio.transcript.done', None, None, None),
        ('cancel-invalid', 'audio-cancel-replay', 'audio.delta', None, 'delta', 'AB=='),
        ('audio-out-of-order', 'audio-cancel-replay', 'audio.delta', None, 'type', 'response.audio.transcript.delta'),
        ('audio-type', 'audio-replay', 'audio.delta', None, 'type', 'response.audio.extra'),
        ('mislabelled-delta', 'refusal', 'refusal.delta', None, 'type', 'response.unknown.delta'),
    ]
    for name, source, event, item, field, value in mutations:
        record = copy.deepcopy(originals[source])
        events = record['events']
        target = next(e for e in events if e['type'] == 'response.' + event
                      and (not item or e['item']['type'] == item))
        index = target['sequence_number']
        if field:
            part = target['item'] if item else target
            assert part.get(field) != value, name
            part[field] = value
        else:
            del events[index]
            for i, e in enumerate(events):
                e['sequence_number'] = i
        yield name, record, dict(source=source, changed=index)


    # Keep both terminal copies identical. A terminal equality check alone
    # cannot catch a changed receipt, echoed transcript or stale audio digest.
    for kind in ('sha256', 'data', 'transcript', 'sample_rate_hz', 'channels', 'missing'):
        source = 'audio-replay'
        record = copy.deepcopy(originals[source])
        result = record['response']
        events = record['events']
        receipt = result['q4t_audio']
        if kind == 'data':
            event = next(e for e in events if e['type'] == 'response.audio.delta')
            first = 'B' if event['delta'][0] == 'A' else 'A'
            event['delta'] = first + event['delta'][1:]
            receipt['data'] = first + receipt['data'][1:]
        elif kind == 'transcript':
            event = next(e for e in events if e['type'] == 'response.audio.transcript.delta')
            receipt['transcript'] = event['delta'] = 'unrelated text'
        elif kind == 'missing':
            del result['q4t_audio']
        else:
            receipt[kind] = {'sha256': '0' * 64, 'sample_rate_hz': 16000, 'channels': 2}[kind]
        events[-1]['response'] = copy.deepcopy(result)
        assert result != originals[source]['response']
        yield 'receipt-'+kind, record, dict(source=source, changed=kind)


def inspect(record, views):
    last = len(record['events']) - 1
    snapshot = record['response']
    result = {}
    assert list(views) == ['get', 'full', 'include', 'last', 'empty', 'foreign']
    for mode, view in views.items():
        status = view['http']
        result[mode] = status
        if mode == 'foreign':
            assert status == 404 and not view['wire'] and not view['terminal']
        elif mode == 'get':
            assert status == 200 and not view['wire']
            assert view['value']['id'] == snapshot['id'] and view['value']['status'] == snapshot['status']
        elif status == 503:
            assert view['code'] == 'response_state_invalid'
            assert view['cursor'] == {'last': last-1, 'empty': last}.get(mode, -1)
            assert not view['wire'] and not view['terminal']
        else:
            assert status == 200 and view['terminal'] and view['cursor'] == last
            if mode != 'include':
                assert view['value'] == views['get']['value']
            wire = view['wire']
            if mode == 'last':
                assert views['full']['wire'].endswith(wire) and wire
            if mode == 'empty':
                assert not wire
            rows = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
            start = {'last': last, 'empty': last+1}.get(mode, 0)
            assert [row['sequence_number'] for row in rows] == list(range(start, last + 1))
            assert [row['type'] for row in rows] == [e['type'] for e in record['events'][start:]]
            if rows and snapshot['status'] == 'completed':
                assert rows[-1]['response'] == view['value']
            if mode in ('full', 'include'):
                result[mode + '_wire'] = digest(wire)
                assert not any('obfuscation' in row for row in rows)
                for e in rows:
                    if e['type'] == 'response.output_item.done':
                        assert e['item'] == view['value']['output'][e['output_index']]
    return result


def run(program, previous=None, source=records):
    results = previous.copy() if previous else {}
    items = [row for row in source() if row[0] not in results]
    data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for _, r, _ in items)
    with tempfile.TemporaryDirectory(dir=program.parent) as tmp:
        output = subprocess.check_output([program, Path(tmp)/'objects'], input=data.encode(), timeout=60)
    it = iter(output.decode().split('\n')[:-1])
    for name, record, origin in items:
        batch = [json.loads(next(it)) for _ in range(6)]
        try:
            got = inspect(record, {row['view']: row for row in batch})
        except Exception:
            print(name, [(x['http'], x['code']) for x in batch])
            raise
        results[name] = dict(**origin, count=len(record['events']), **got)
    assert next(it, None) is None
    return results


if __name__ == '__main__':
    binary = Path(sys.argv[1]).resolve()
    results = run(binary, json.loads(Path(sys.argv[2]).read_bytes()) if len(sys.argv) == 3 else None)
    expected = lambda r: 200 if 'original' in r else 503
    misses = [n for n, r in results.items() if any(r[k] != expected(r) for k in ['full','include','last','empty'])]
    print(len(results), 'records;', len(misses), 'mismatches', misses)
    binary.with_suffix('.json').write_text(json.dumps(results, indent=2) + '\n')
    sys.exit(bool(misses))
