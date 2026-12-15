"""Only read tracked, sanitized Chat and project-task responses."""
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-soak-workload-20261215'
REPLAYS = HERE.parent / 'serve-runtime-task-continuity-20261215'
sys.path.insert(0, str(ROOT))
from tools.serve_soak import native_contract as contract, native_report as report
from tools.examples import chat_client


def read(name):
    name = Path(name)
    path = HERE / name
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if name.suffix == '.gz' else raw)


def change(raw, kind):
    def edit(d):
        use = d.get('usage')
        if use:
            details = use.setdefault('completion_tokens_details', {})
            if kind == 'budget':
                use['q4t_thinking_budget'] = dict(limit=12, consumed=0, forced_closure_tokens=0)
                details.update(reasoning_tokens=0)
            else:
                details.update(accepted_prediction_tokens=1, rejected_prediction_tokens=0)
        return json.dumps(d, separators=(',', ':')).encode()

    if raw.lstrip().startswith(b'{'):
        return edit(json.loads(raw))
    return b''.join((b'data: ' + edit(json.loads(x[6:])) + b'\n') if x.startswith(b'data: {') else x
                    for x in raw.splitlines(keepends=True))


def verify_cycles():
    old = read('before.json')
    new = read('after.json')
    runs = read('soak.json')
    assert runs == read('new-soak.json') and runs['model_starts'] == runs['day_hours'] == 0
    assert runs['chat'] == report.sha(ROOT / 'tools/examples/chat_client.py')
    summary = read('../serve-soak-business-audit-20261215/audit.json')['original']
    assert runs['reports'] == summary
    records = read(PRIOR / 'records.json.gz')
    assert len(old) == len(new) == len(summary) == 5 and len(records) == 15
    assert sum(r['business_requests'] for r in summary) == 87
    assert sum(r['tool_executions'] for r in summary) == 15
    assert sum(r['audio_pairs'] for r in summary) == 6
    plan = dict(requests=contract.requests('qwen3.8-flash-next'),
                sources={contract.DOCUMENT: report.sha(ROOT / contract.DOCUMENT)})
    seen, tokens = set(), set()
    root = ROOT / 'build'
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp)
        for index, cycle in enumerate(records):
            prefix = f'cycle-{index+1:04d}'
            paths = {}
            for i, label in enumerate(contract.LABELS):
                item = cycle[label]
                data = item['wire'].encode()
                assert sha256(data).hexdigest() == item['sha256']
                assert 'cancel_token' not in item['request']
                body = dict(item['request'], cancel_token=f'{index*5+i+1:064x}')
                (out / f'{prefix}-{label}-request.json').write_text(json.dumps(body))
                paths[label] = out / f'{prefix}-{label}-wire.bin'
                paths[label].write_bytes(data)
            (out / f'{prefix}-tool-executed.json').write_text(json.dumps(cycle['execution']))
            assert tuple(report.chat_cycle(out, plan, prefix, seen, tokens)) == contract.LABELS
            if index % 3:
                continue
            n = index // 3
            assert new[n]['control'] and old[n]['control']
            assert old[n]['plan'] == new[n]['plan'] == summary[n]['plan_sha256']
            observed = {}
            for label, path in paths.items():
                raw = path.read_bytes()
                try:
                    for kind, error in [('prediction', 'Chat prediction usage differs from request'),
                                        ('budget', 'Chat thinking budget differs from request')]:
                        path.write_bytes(change(raw, kind))
                        try:
                            report.chat_cycle(out, plan, prefix, set(), set())
                        except chat_client.ProtocolError as exc:
                            assert str(exc) == error
                            observed[label+'/'+kind] = str(exc)
                        else:
                            raise AssertionError('accepted an unrequested generation receipt')
                finally:
                    path.write_bytes(raw)
            assert len(observed) == 10 and observed == new[n]['results']
            assert old[n]['results'] == dict.fromkeys(observed, 'accepted')
    assert len(seen) == len(tokens) == 75


def verify_transcripts():
    rows = read(REPLAYS / 'wire.json.gz')
    assert len(rows) == 6
    for task in rows.values():
        first, second = task['exchanges']
        call, answer = [report.read_chat_wire(io.BytesIO(row['stream'].encode()), row['request'])
                        for row in (first, second)]
        assert call['finish_reason'] == 'tool_calls' and answer['finish_reason'] == 'stop'
        tool, = call['message']['tool_calls']
        assert tool['function']['name'] == 'read_project_record'
        assert tool['id'] == second['request']['messages'][-1]['tool_call_id']


if __name__ == '__main__':
    initial = gzip.decompress((HERE / 'units.log.gz').read_bytes()).decode()
    corrected = (HERE / 'fixed.log').read_text()
    case = 'test_request_controls_match_usage_even_when_totals_balance'
    assert 'Ran 30 tests' in initial and 'FAILED (errors=1)' in initial
    assert 'ERROR: ' + case in initial and 'missing finish_reason outside audio expiry' in initial
    assert case in corrected and 'Ran 1 test' in corrected and corrected.endswith('OK\n')
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors'] and inventory['mutation_checks'] == 41
    verify_cycles()
    verify_transcripts()
    print('75 recorded Chat requests, 50 negative copies, 6 tool handoffs, no model starts')
