"""Offline audit of two Q4T rows. Never loads weights, prompts or CUDA."""
import argparse
import csv
import hashlib
import json
import math
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MIB = 1 << 20
GIB = 1024 * MIB
DUMPS = {
    'topk_dump.bin': '827610b4fb485a881b40e84bb60cf6992af3367604ad98e5d4c07ed7e6b7b90a',
    'topk_dump_200k.bin': '8d649e3c68d1dc2b465c273d10c1d0e595bedb2dc65a3b5611d63ef8325cd15b',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_csv(name, rows):
    with (ROOT / name).open('w', newline='') as f:
        out = csv.DictWriter(f, fieldnames=rows[0], lineterminator='\n')
        out.writeheader()
        out.writerows(rows)


def decode(path):
    b = path.read_bytes()
    assert digest(b) == DUMPS[path.name]
    n, m, count, pos = struct.unpack_from('<4i', b)
    assert len(b) == (n + m + 4) * 4 and n == (pos + 1) // 4
    scores = struct.unpack_from(f'<{n}f', b, 16)
    assert all(map(math.isfinite, scores))
    sel = struct.unpack_from(f'<{m}i', b, 16 + n * 4)[:count]
    chosen = [i // 4 for i in sel[:2048:4]]
    order = sorted(range(n), key=scores.__getitem__, reverse=True)
    gap = scores[order[511]] - scores[order[512]]
    assert gap > 0 and set(chosen) == set(order[:512])
    return dict(file=path.name, sha256=digest(b), header=[n, m, count, pos],
                selection_sha256=digest(struct.pack(f'<{count}i', *sel)),
                cutoff_gap=gap, ordered_group_ids=chosen)


def positions(row):
    n, m, count, pos = row['header']
    groups = row['ordered_group_ids']
    assert row['sha256'] == DUMPS[row['file']] and row['cutoff_gap'] > 0
    assert len(set(groups)) == len(groups) == 512 and min(groups) >= 0
    assert max(groups) < n == (pos + 1) // 4 and m >= count
    sel = [4 * g + j for g in groups for j in range(4)]
    sel.extend(range(4 * n, pos + 1))
    assert len(sel) == count
    assert digest(struct.pack(f'<{count}i', *sel)) == row['selection_sha256']
    return sel


def extents(groups, block, gap):
    # Sort only the transfer plan. Never mutate the attention input.
    out = []
    for i in sorted({g * 8192 // block for g in groups}):
        start = i * block
        end = start + block
        if out and start - out[-1][1] <= gap and end - out[-1][0] <= 131072:
            out[-1][1] = end
        else:
            out.append([start, end])
    return [(a, b - a) for a, b in out]


def schedules(rows):
    for row in rows:
        sel = positions(row)
        length = row['header'][3] + 1
        # W excludes the in-progress last 16-token page, pinned separately.
        base = length // 16 * 16
        for window in (0, 128, 256, 384, 512, 768, 1024, 1536, 2048,
                       2560, 3072, 3584, 4096, 4608, 5120, 6144):
            cold = max(0, base - window * MIB // (12 * 32768) * 16)
            gs = [i // 4 for i in sel if i % 4 == 0 and i < cold]
            for unit, gap in [(8, 0), (8, 8), (32, 0)]:
                runs = extents(gs, unit * 1024, gap * 1024)
                # Inverse gather by absolute token, including forced tail.
                by_pos = {t: t for start, size in runs
                          for t in range(start // 2048, (start + size) // 2048)}
                assert [by_pos[x] if x < cold else x for x in sel] == sel
                nbytes = sum(b for _, b in runs)
                result = dict(pos=length-1, window_MiB=window, unit_KiB=unit,
                              bridge_KiB=gap, cold_tokens=cold,
                              hot_paged_B=((length+15)//16*16-cold)*24576,
                              full_groups_hit=512-len(gs), missing_groups=len(gs),
                              units=len({g//(unit//8) for g in gs}),
                              merged_ops=len(runs), useful_B=len(gs)*8192,
                              transfer_B=nbytes,
                              amplification=nbytes/(len(gs)*8192) if gs else '')
                yield result, runs
            if not cold:
                break


def plan(rows):
    # Each line is one burst. Sizes are bytes. Two independent row samples
    # can use the same scratch file since payload is position-tagged.
    lines = []
    for r, runs in schedules(rows):
        if not runs:
            continue
        pos, w = r['pos'], r['window_MiB']
        if pos == 45050 and w not in (0, 384, 768, 1024):
            continue
        if pos != 45050 and w not in (0, 384, 1024, 1536, 2048, 3072, 4096, 4608):
            continue
        key = f"{pos}_{w}_{r['unit_KiB']}_{r['bridge_KiB']}"
        values = [key, len(runs), *(v for pair in runs for v in pair)]
        lines.append(' '.join(map(str, values)))
    return '\n'.join(lines)+'\n'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--verify-dumps', type=Path)
    p.add_argument('--plan', type=Path)
    args = p.parse_args()
    file = ROOT / 'rows.json'
    if args.verify_dumps:
        old = args.verify_dumps
        records = [decode(old / x) for x in DUMPS]
        for r in records:
            positions(r)
        if file.exists():
            assert records == json.loads(file.read_text())
        else:
            file.write_text(json.dumps(records, indent=2) + '\n')
    rows = json.loads(file.read_text())
    assert [r['file'] for r in rows] == list(DUMPS)
    save_csv('locality.csv', [r for r, _ in schedules(rows)])
    if args.plan:
        args.plan.write_text(plan(rows))


if __name__ == '__main__':
    main()
