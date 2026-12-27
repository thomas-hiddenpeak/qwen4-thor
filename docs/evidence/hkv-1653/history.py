"""Extract bounded numeric data, without storing any prompts or responses."""
import argparse
import json
from statistics import mean

from pathlib import Path

from replay import ROOT, digest, save_csv

OLD = 'moe-residency-20260930/e2e-baseline-s0-1806-build'
PREFIX = 'prefix-seed-20261028'
LOG = ROOT / 'raw/http.json'


def extract(work):
    hashes = {}

    def read(path):
        data = path.read_bytes()
        hashes[str(path.relative_to(work))] = digest(data)
        return json.loads(data)

    old = work / OLD
    assert '--no-mtp' in read(old / 'server-command.json')['argv']
    data = dict(sources=hashes, legacy=[], mixed=[])
    for name in ('commit.txt', 'binary.sha256'):
        data[name] = (old/name).read_text().strip()
    data['old_memory'] = read(old / 'memory/memory-peak.json')['service_total_physical_peak_bytes']
    tiers = {}
    for case in read(old/'results.json'):
        data['legacy'].append([case['length'], case['metrics']])
        tiers['sep_plain', case['length']] = old
    for mode, folder in [('oct_plain', '05-plain-on'), ('oct_k3', '01-full-on')]:
        for n in (1024, 4096, 8192, 45056, 204800):
            tiers[mode, n] = work / PREFIX / 'phase-d/run' / folder
    data['http'] = []
    for (name, n), root in tiers.items():
        file, = (root/f'context-{n}').glob('*/*/*/benchmark_summary.json')
        r = read(file)
        pct = read(file.with_name('benchmark_percentile.json'))
        assert r['Success Requests'] == r['Total Requests'] == 3
        entry = dict(run=name, tier=n, n=3, input=int(r['Avg Input Tokens']),
                     output=int(r['Avg Output Tokens']), ttft_s=r['Avg TTFT (ms)']/1000,
                     tpot_ms=r['Avg TPOT (ms)'])
        for p in pct:
            if p['Percentiles'] in ('95%', '99%'):
                for key in ['ITL', 'TPOT']:
                    entry[key.lower()+'_p'+p['Percentiles'][:-1]+'_ms'] = p[key+' (ms)']
        data['http'].append(entry)
    for group in ('01-full-on', '04-full-on'):
        for case in read(work/PREFIX/'phase-c/run'/group/'results.json'):
            rows = case['rows']
            assert len(rows) == 4 and all(x['success'] for x in rows)
            assert rows[0]['end'] < min(x['start'] for x in rows[1:])
            assert max(x['start'] for x in rows[1:]) < min(x['end'] for x in rows[1:])
            data['mixed'].append(dict(group=group, scenario=case['id'],
                inputs=[x['input_tokens'] for x in rows],
                outputs=[x['output_tokens'] for x in rows],
                cached=[x['cached_tokens'] for x in rows],
                ttft=[x['ttft'] for x in rows]))
    if LOG.exists():
        assert data == json.loads(LOG.read_text())
    else:
        LOG.write_text(json.dumps(data, indent=2)+'\n')


def history():
    h = json.loads(LOG.read_text())
    oct_data = json.loads((ROOT.parent/PREFIX/'protection-review.json').read_text())
    for r in h['http']:
        n = r['tier']
        if r['run'] == 'sep_plain':
            data = dict(h['legacy'])[n]
            times = [x['ttft'] for x in data]
            rates = [x['decode_tps'] for x in data]
            hist = None
        else:
            head = 'full' if r['run'] == 'oct_k3' else 'plain'
            data = [x for x in oct_data['pairs'] if x['head'] == head
                    and x['tier'] == f'context-{n}']
            times = [x['ttft_on'] for x in data]
            rates = [(x['output_tokens']-1)/(x['latency_on']-x['ttft_on'])
                     for x in data]
            hist = data[0]['mtp_acceptance_on'] if head == 'full' else None
            if hist:
                assert all(x['mtp_acceptance_on'] == hist for x in data)
        assert len(rates) == 3 and abs(mean(times)-r['ttft_s']) < .00001
        assert abs(mean(1000/t for t in rates)-r['tpot_ms']) <= .006
        r.update(mean_req_tps=mean(rates), effective_prompt_tps=r['input']/r['ttft_s'],
                 mtp_accept_0_1_2_3=hist)
    save_csv('http.csv', h['http'])
    d2 = []
    for x in h['mixed']:
        # Conservative envelopes for overlapping requests. No assumption that
        # all prompts/generations have already reached their last token.
        p = int(x['scenario'].split('-')[-1])
        assert x['cached'][1:] == [p]*3
        live = [((i+o+15)//16)*16 for i,o in zip(x['inputs'], x['outputs'])]
        cap = 208896+3*65536
        assert live[0] <= 208896 and max(live[1:]) <= 65536
        for phase, used, shared in [('parent', live[0], 0),
                                    ('children', sum(live[1:]), 2*p)]:
            d2.append(dict(group=x['group'], case=x['scenario'], phase=phase,
                packed_capacity=cap, active_padded=used, duplicate_tokens=shared,
                current_target_KV_B=cap*24576, idle_target_B=(cap-used)*24576,
                shareable_target_B=shared*24576,
                after_D2_target_B=(used-shared)*24576))
    save_csv('d2.csv', d2)
    return h['http']


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify-archive', type=Path)
    args = parser.parse_args()
    if args.verify_archive:
        extract(args.verify_archive)
    history()
