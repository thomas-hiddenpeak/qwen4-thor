"""Targeted offline invariants and counterexamples for the research tables."""
import csv
import json
import random
import re
import sys
import unittest
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import nondominated, records
from replay import ROOT, GIB, digest, plan, positions, extents, schedules


class Audit(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads((ROOT / 'rows.json').read_text())

    def test_order_and_tail(self):
        for tr, n, pages in zip(self.rows, (2051, 2050), (350, 427)):
            sel = positions(tr)
            self.assertEqual(len(sel), n)
            self.assertEqual(len({i//16 for i in sel[:2048]}), pages)
            pinned = tr["header"][3] // 16
            cold = [i for i in sel[:2048] if i // 16 != pinned]
            self.assertEqual(len(cold), 510 * 4)
            self.assertEqual(len({i//16 for i in cold}), pages-1)
            self.assertNotEqual(sel, sorted(sel))
            self.assertEqual(sel[-1], tr['header'][3])
            ids = tr['ordered_group_ids']
            ids[0], ids[1] = ids[1], ids[0]
            with self.assertRaises(AssertionError):
                positions(tr)

    def test_invalid_selections(self):
        for bad in (-1, self.rows[0]['header'][0], self.rows[0]['ordered_group_ids'][1]):
            tr = json.loads((ROOT/'rows.json').read_text())[0]
            tr['ordered_group_ids'][0] = bad
            with self.assertRaises(AssertionError):
                positions(tr)

    def test_actual_extent_coverage(self):
        for r, runs in schedules(self.rows):
            prev = 0
            for start, size in runs:
                self.assertGreaterEqual(start, prev)
                self.assertLessEqual(size, 128*1024)
                self.assertEqual((start | size) % (r['unit_KiB']*1024), 0)
                prev = start + size
            self.assertLessEqual(prev, r['cold_tokens']*2048)
            self.assertGreaterEqual(r['transfer_B'], r['useful_B'])
            self.assertLessEqual(r['transfer_B'], 4*r['useful_B'])

    def test_synthetic_payload_only(self):
        # Exact reconstruction of position-specific surrogate bytes after
        # out-of-order completion. No claim of model numerical equivalence.
        rng = random.Random(1653)
        payload = {i: rng.randbytes(2048) for i in range(128)}
        sel = [84,85,86,87, 4,5,6,7, 116,117,118,119, 124,125]
        groups = [x//4 for x in sel if x<112]
        for unit in (8192,32768):
            runs = extents(groups, unit, 0)
            hot = {i: payload[i] for i in range(112,128)}
            for start, size in reversed(runs):
                hot.update({i:payload[i] for i in range(start//2048,(start+size)//2048)})
            expected = b''.join(payload[i] for i in sel)
            self.assertEqual(b''.join(hot[i] for i in sel), expected)
            self.assertNotEqual(b''.join(hot[i] for i in sorted(sel)), expected)
            del hot[4]
            with self.assertRaises(KeyError):
                b''.join(hot[i] for i in sel)

    def test_bridge_and_cap(self):
        self.assertEqual(extents([2,0,0],8192,8192),[(0,24576)])
        self.assertEqual(extents([2,0,0],8192,0),[(0,8192),(16384,8192)])
        self.assertEqual(extents(range(17),8192,0),[(0,131072),(131072,8192)])

    def test_d2_peak(self):
        p,c = records('d2.csv')[4:6]
        self.assertEqual(p['case'],'repeat-code-32768')
        self.assertEqual(int(c['shareable_target_B']),3*GIB//2)
        old = int(c['current_target_KV_B'])-int(c['idle_target_B'])
        peak = max(int(x['after_D2_target_B']) for x in (p,c))
        self.assertEqual(old-peak,12176*24576)
        self.assertEqual(peak,131328*24576)

    def test_calculator(self):
        for r in records('budget.csv'):
            self.assertEqual(int(r['admitted']),int(r['estimate_B'])<=int(r['budget_B']))
            self.assertEqual(int(r['estimate_B']),
                             max(int(r['startup_B']),int(r['runtime_B'])))
        all_slots = [int(x['theoretical_slots']) for x in records('capacity.csv')
                     if x['capacity']=='262144' and x['hot_MiB_or_resident']=='resident']
        self.assertEqual(all_slots,[3,1,2])

    def test_frontier(self):
        a=[dict(cost=i,time=j) for i,j in [(1,2),(1,3),(2,1),(2,1),(3,3)]]
        nondominated(a,['cost','time'])
        self.assertEqual([p['pareto'] for p in a],[1,0,1,1,0])
        f = records('frontier.csv')
        self.assertEqual(len(f),38)
        self.assertEqual(sum(int(x['pareto']) for x in f),23)
        self.assertFalse(any(x['pareto']=='1' and '_32_0' in x['case'] for x in f))

    def test_probe_receipt(self):
        device = json.loads((ROOT / 'raw/device.json').read_text())
        self.assertEqual(device['returned'], 0)
        self.assertEqual(digest(plan(self.rows).encode()),
                         device['sha256']['requests.txt'])
        with (ROOT / 'raw/bursts.csv').open() as f:
            bursts = list(csv.reader(f))
        self.assertEqual(len(bursts), 283)
        power = json.loads((ROOT / 'power.json').read_text())
        self.assertEqual(sum(int(x[4]) for x in bursts), power['read_B'])
        self.assertEqual(sum(len(x)-8 for x in bursts), power['user_reads'])
        for row in records('ssd.csv'):
            batches = [x for x in bursts if x[0] == row['case']
                       and x[2] == row['qd']]
            self.assertEqual(len(batches), int(row['repeats']))
            ns = [int(x[7])-int(x[6]) for x in batches]
            self.assertAlmostEqual(median(ns)/1e6, float(row['burst_median_ms']))

    def test_links(self):
        for name in ('README.md', 'REPRODUCE.md'):
            for href in re.findall(r'\]\(([^)]+)\)',(ROOT/name).read_text()):
                if not href.startswith('https://'):
                    self.assertTrue((ROOT/href.split('#')[0]).exists(),href)


if __name__ == '__main__':
    unittest.main()
