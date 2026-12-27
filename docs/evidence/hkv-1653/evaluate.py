"""Rebuild all derived tables offline, without issuing any SSD probe."""
import csv
import json
import math
from collections import defaultdict
from statistics import mean, median

from history import history
from replay import ROOT, GIB, MIB, digest, plan, save_csv, schedules, extents


def pct(a, q):
    return sorted(a)[math.ceil(q*len(a)/100)-1]


def records(name):
    with (ROOT / name).open() as f:
        return list(csv.DictReader(f))


def storage(traces):
    raw = ROOT/'raw'
    dev = json.loads((raw/'device.json').read_text())
    assert dev['returned'] == 0
    requests = plan(traces)
    assert digest(requests.encode()) == dev['sha256']['requests.txt']
    cases = {}
    for line in requests.splitlines():
        key, n, *pairs = line.split()
        cases[key] = (int(n), sum(map(int, pairs[1::2])))
    buckets = defaultdict(list)
    times = []
    read = 0
    with (raw/'bursts.csv').open() as f:
        for key, *fields in csv.reader(f):
            rep, q, n, size, kv, start, end, *lat = map(int, fields)
            assert len(lat) == n and min(lat) > 0 and end-start >= max(lat)
            assert not times or start > times[-1][1]
            if key.startswith('random'):
                assert not kv and n == 512 and size == n*int(key.split('_')[1])
            elif key.startswith('proxy'):
                shape = int(key[-1])
                assert kv == cases['204841_1024_8_0'][1]
                assert size == kv + bool(shape&1)*65536 + bool(shape&2)*2768896
            else:
                assert q == 32 and cases[key] == (n, kv) and kv == size
            times.append((start, end))
            buckets[key, q].append((rep, end-start, size, kv, lat))
            read += size
    assert len(buckets) == 49 and len(times) == 283
    out = []
    for (key, q), values in sorted(buckets.items()):
        k = 1 if key.startswith('random') else 7
        assert sorted(r[0] for r in values) == list(range(k))
        dts = [v[1]/1e6 for v in values]
        lat = [x/1e3 for v in values for x in v[4]]
        size, kv = values[0][2:4]
        out.append(dict(case=key, qd=q, repeats=k, ops=len(lat)//k,
                        total_B_per_burst=size, kv_B_per_burst=kv,
                        burst_min_ms=min(dts), burst_median_ms=median(dts),
                        burst_max_ms=max(dts), mean_MB_s=size*k/sum(dts)/1000,
                        mean_IOPS=len(lat)*1000/sum(dts), io_p50_us=median(lat),
                        io_p95_us=pct(lat,95), io_p99_us=pct(lat,99)))
    save_csv('ssd.csv', out)
    vin = [(int(x['monotonic_ns']), int(x['VIN_uW'])/1e6)
           for x in records('raw/vin.csv')]
    idle = [p for _,p in vin[:50]]
    t0, t1 = times[0][0], times[-1][1]
    busy = [p for t,p in vin if t0 <= t <= t1]
    # Trapezoidal integral, with linear interpolation at the boundaries.
    energy = 0
    assert vin[0][0] < t0 < t1 and t1-vin[-1][0] < 20e6
    for (a,x),(b,y) in zip(vin, vin[1:]):
        lo, hi = max(a,t0), min(b,t1)
        if hi > lo:
            energy += (hi-lo)*(x+(y-x)*((hi+lo)/2-a)/(b-a))/1e9
    last = max(0,t1-vin[-1][0])
    energy += last*vin[-1][1]/1e9
    init = (raw/'init.txt').read_text().split()
    stats = dict(read_B=read, write_B=int(init[1]),
                 prepare_ms=(int(init[5])-int(init[3]))/1e6,
                 disk_read_B=(dev['end'][2]-dev['start'][2])*512,
                 disk_write_B=(dev['end'][6]-dev['start'][6])*512,
                 disk_read_requests=dev['end'][0]-dev['start'][0],
                 user_reads=sum(x['ops']*x['repeats'] for x in out),
                 idle_mean_W=mean(idle), idle_samples=len(idle),
                 read_s=(t1-t0)/1e9, read_window_mean_W=energy*1e9/(t1-t0),
                 read_window_J=energy, read_samples=len(busy),
                 last_hold_ms=last/1e6, max_gap_ms=max(b[0]-a[0]
                 for a,b in zip(vin,vin[1:]))/1e6)
    (ROOT/'power.json').write_text(json.dumps(stats,indent=2)+'\n')
    return {x['case']: x for x in out if x['qd']==32}


def nondominated(rows, fields):
    for x in rows:
        x['pareto'] = int(not any(
            all(y[f] <= x[f] for f in fields) and
            any(y[f] < x[f] for f in fields) for y in rows))


def frontier(traces, bursts, http):
    # Comparable rows within one source snapshot only. No forecast of hit
    # frequency, cross-layer correlation, MTP acceptance or production tails.
    points = []
    by_tier = {(x['run'],x['tier']):x for x in http}
    for r, runs in schedules(traces):
        key = '_'.join(str(r[k]) for k in ['pos','window_MiB','unit_KiB','bridge_KiB'])
        if key not in bursts:
            continue
        s = bursts[key]
        pos = r['pos']
        base = by_tier['oct_plain',204800 if pos==204841 else 45056]
        ram = r['hot_paged_B'] + 64*MIB + 32*12*math.ceil((pos+1)/4)
        io = s['burst_median_ms']
        t0 = base['tpot_ms']
        add = io*12
        points.append(dict(pos=pos, case=key, window_MiB=r['window_MiB'],
            ram_model_B=ram, burst_median_ms=io, burst_max_ms=s['burst_max_ms'],
            read_B=r['transfer_B'], if_12_equal_ms=add,
            serial_tpot_ms=t0+add, serial_tps=1000/(t0+add),
            serial_retention=t0/(t0+add),
            constant_shift_itl_p95_ms=base['itl_p95_ms']+add,
            constant_shift_itl_p99_ms=base['itl_p99_ms']+add,
            min_overlap_for_90=max(0,1-t0/9/add)))
    for pos in (45050,204841):
        base = by_tier['oct_plain',204800 if pos==204841 else 45056]
        t0 = base['tpot_ms']
        points.append(dict(pos=pos, case=f'{pos}_resident', window_MiB='resident',
            ram_model_B=math.ceil((pos+1)/16)*16*24576, burst_median_ms=0,
            burst_max_ms=0, read_B=0, if_12_equal_ms=0,
            serial_tpot_ms=t0, serial_tps=1000/t0, serial_retention=1,
            constant_shift_itl_p95_ms=base['itl_p95_ms'],
            constant_shift_itl_p99_ms=base['itl_p99_ms'], min_overlap_for_90=0))
        nondominated([r for r in points if r['pos']==pos],
                     ['ram_model_B','burst_median_ms','read_B'])
    save_csv('frontier.csv',points)
    v = []
    for w in (1024,2048):
        cost = bursts[f'204841_{w}_8_0']['burst_median_ms'] * 12
        size = bursts[f'204841_{w}_8_0']['kv_B_per_burst'] * 12
        for mode in ('oct_plain', 'oct_k3'):
            src = by_tier[mode,204800]
            t = src['tpot_ms']
            steps = 1
            if mode == 'oct_k3':
                hist = list(map(int, src['mtp_accept_0_1_2_3'].split(',')))
                steps = sum((i+1)*n for i,n in enumerate(hist))/sum(hist)
            for union in ([1,2,4] if mode=='oct_k3' else [1]):
                for freq in (0,.25,.5,.75):
                    for cover,precision in [(0,1),(.5,.75),(.75,.9),(.9,.75)]:
                        # Extra hot hits are NET of recently evicted window
                        # hits. Cover counts only in-time correct predictions.
                        residual = (1-freq)*(1-cover)*union/steps
                        sent = (1-freq)*(1-cover+cover/precision)*union/steps
                        v.append(dict(mode=mode,window_MiB=w,union_multiplier=union,
                            per_step_commit=steps,net_freq_gain=freq,timely_cover=cover,
                            precision=precision,read_MiB_per_commit=sent*size/MIB,
                            actual_required_GB_s_at_90pct=sent*size*.9/t/1e6,
                            exposed_ms_per_commit=residual*cost,
                            conditional_tps=1000/(t+residual*cost),
                            retention=t/(t+residual*cost)))
    save_csv('sensitivity.csv',v)


def split_window(traces):
    rows = []
    for tr in traces:
        pos = tr['header'][3]
        end = (pos+1)//16*16
        for w in (128,384,768,1024,1536,2048,3072,4096):
            pages = w*MIB//(12*32768)
            if pages*16 >= end:
                continue
            for head in (0,64,pages//8,pages//4,pages//2,pages):
                missing = [g for g in tr['ordered_group_ids']
                           if 16*head <= g*4 < end-(pages-head)*16]
                rows.append(dict(pos=pos,window_MiB=w,first_tokens=head*16,
                    recent_tokens=(pages-head)*16,hit=512-len(missing),
                    miss=len(missing),one_layer_B=len(missing)*8192,
                    merged_ops=len(extents(missing,8192,0))))
    save_csv('split.csv',rows)


def capacity():
    b = records('budget.csv')
    refs = {2048:'serve-adaptive-profile-qualification-20261111/primary-model.log',
            4096:'main-reaudit-fixes-20261031/measurement/http/candidate-full/server.log',
            8192:'b1a-ab60-20261018/A-on/server.log'}
    for p,log in refs.items():
        r = next(x for x in b if x['mode']=='k3' and int(x['chunk'])==p)
        assert ('main_workspace='+r['main_ws_B']+' mtp_workspace='+r['draft_ws_B']
                +' forward_buffers='+r['forward_B']+' ple_working='+r['PLE_B']
                in (ROOT.parent/log).read_text())
    caps = []
    for mode in ['plain','k3','explicit']:
        for n in (32768,131072,262144):
            rows = [x for x in b if x['mode']==mode and int(x['capacity'])==n
                    and x['chunk']=='2048']
            for w in [0,1024,2048,3072,4096]:
                if w*MIB >= n*24576:
                    continue
                # w=0 means current resident, no D3. Otherwise reserve one
                # additional 16-token page per layer even at aligned ends.
                extra = int(mode=='plain')*32*MIB
                saved = n*24576 - w*MIB - 16*24576 - n*96 if w else 0
                totals = [int(x['estimate_B'])+extra-saved*int(x['slots'])+
                          (64*MIB if w else 0) for x in rows]
                lim = int(rows[0]['budget_B'])
                caps.append(dict(mode=mode,capacity=n,hot_MiB_or_resident=w or 'resident',
                    current_calculator_slots=sum(int(x['admitted']) for x in rows),
                    one_slot_estimate_B=totals[0], saved_one_B=saved-(64*MIB if w else 0),
                    theoretical_slots=sum(x<=lim for x in totals),
                    three_slot_estimate_B=totals[2],four_slot_estimate_B=totals[3]))
    save_csv('capacity.csv', caps)
    out = []
    for n in (32768,131072,262144):
        for p in refs:
            for hot in [1024,2048]:
                # Whole pages, pin latest page. One full scan per chunk is a
                # scenario with perfect within-chunk reuse, not an I/O bound.
                w = hot*MIB//(16*24576)*16
                scans = sum(max(0,i-w)*24576 for i in range(0,n,p))
                cold = max(0,n-w)*24576
                out.append(dict(tokens=n,chunk=p,window_MiB=hot,
                    cold_write_B=cold,scan_once_per_chunk_B=scans,
                    scan_s_at_1_GB_s=scans/1e9,write_s_at_139_MB_s=cold/139e6,
                    write_s_at_312_MB_s=cold/312e6,
                    single_full_layer_B=n*2048,layer_trunk_B=n*20480,
                    offchip_47_boundaries_B=n*20480*47*2,
                    temp_GDN_B=p*65728,chunk_logits_B=p*496640))
    save_csv('prefill.csv',out)


if __name__ == '__main__':
    traces = json.loads((ROOT/'rows.json').read_text())
    save_csv('locality.csv', [r for r, _ in schedules(traces)])
    frontier(traces, storage(traces), history())
    split_window(traces)
    capacity()
