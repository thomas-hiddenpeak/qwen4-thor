"""Check RGB24 QuickTime transfer modes against independently decoded tracks.

Each probe takes INPUT.mp4 OUTPUT_DIR, samples up to eight frames, and writes
SOURCE_INDEX.png. Its first stdout line gives width, height and presentation
frame count. Later lines give the source index, timestamp and duration in ns.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from PIL import Image

from generate_layers import boxes, variants


def with_transfer(data, mode, color):
    raw = bytearray(data)
    movie, = [(a, b) for kind, a, b in boxes(raw, 0, len(raw)) if kind == b'moov']
    track = next((a, b) for kind, a, b in boxes(raw, *movie) if kind == b'trak')
    for name in (b'mdia', b'minf', b'vmhd'):
        track, = [(a, b) for kind, a, b in boxes(raw, *track) if kind == name]
    start, end = track
    assert end - start == 12
    struct.pack_into('>4H', raw, start + 4, mode, *color)
    return bytes(raw)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(probe, directory, data):
    directory.mkdir()
    path = directory / 'input.mp4'
    path.write_bytes(data)
    result = subprocess.run([probe, path, directory], capture_output=True, text=True,
                            timeout=25, check=True)
    header, *lines = result.stdout.splitlines()
    width, height, count = map(int, header.split())
    frames = {}
    for line in lines:
        index, timestamp, duration = map(int, line.split())
        assert timestamp not in frames
        with Image.open(directory / f'{index}.png') as image:
            assert image.size == (width, height)
            rgb = image.convert('RGB').tobytes()
        frames[timestamp] = (index, duration, rgb)
    return width, height, count, frames


def key_in_overlap(left, right):
    colors = Counter()
    for y in range(64):
        for x in range(32, 96):
            i = (y * 96 + x) * 3
            j = (y * 128 + x - 32) * 3
            if left[i:i + 3] != right[j:j + 3]:
                colors[tuple(left[i:i + 3])] += 1
    key, matches = colors.most_common(1)[0]
    assert matches >= 5
    return tuple(v * 257 for v in key)


def expected_rgb(foreground, background, width, mode, color):
    canvas = bytearray(width * 64 * 3)
    if background is not None:
        for y in range(64):
            start = (y * width + 32) * 3
            canvas[start:start + 128 * 3] = background[y * 128 * 3:(y + 1) * 128 * 3]
    for y in range(64):
        for x in range(96):
            i = (y * width + x) * 3
            j = (y * 96 + x) * 3
            src = foreground[j:j + 3]
            if mode == 36 and tuple(v * 257 for v in src) == color:
                continue
            if mode == 32:
                src = bytes((v*w + canvas[i+c]*(65535-w) + 32767) // 65535
                            for c, (w, v) in enumerate(zip(color, src)))
            canvas[i:i + 3] = src
    return canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', required=True, type=Path)
    parser.add_argument('--reference-probe', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    originals = dict(variants())
    left = decode(args.reference_probe, args.output / 'reference-left', originals['left-only'])
    right = decode(args.reference_probe, args.output / 'reference-right', originals['right-only'])
    assert left[:3] == (96, 64, 6) and right[:3] == (128, 64, 4)
    key = key_in_overlap(left[3][0][2], right[3][0][2])
    near_key = (key[0] + (1 if key[0] < 65535 else -1), *key[1:])
    zero = (0, 0, 0)
    half = (32768,) * 3
    cases = [('single-copy', 0, zero), ('single-dither', 64, zero),
             ('single-half', 32, half), ('multi-copy', 0, zero),
             ('multi-dither', 64, (123, 456, 789)), ('multi-composition', 259, zero),
             ('multi-half', 32, half), ('multi-channels', 32, (65535, 0, 32768)),
             ('multi-background', 32, zero), ('multi-key', 36, key),
             ('multi-near-key', 36, near_key)]
    receipt = {}
    for name, mode, color in cases:
        single = name.startswith('single')
        width = 96 if single else 160
        data = with_transfer(originals['left-only' if single else 'first-in-front'], mode, color)
        actual = decode(args.probe, args.output / name, data)
        assert actual[:3] == (width, 64, 6) and set(actual[3]) == set(left[3])
        rows = []
        for t, (index, duration, rgb) in actual[3].items():
            assert (index, duration) == left[3][t][:2]
            back = right[3][t][2] if not single and t in right[3] else None
            assert rgb == expected_rgb(left[3][t][2], back, width, mode, color), (name, t)
            rows.append(dict(time_ns=t, duration_ns=duration, rgb_sha256=digest(rgb)))
        receipt[name] = dict(source_sha256=digest(data), frames=rows)
    assert receipt['multi-key']['frames'] != receipt['multi-near-key']['frames']
    result = dict(probe_sha256=digest(args.probe.read_bytes()),
                  reference_probe_sha256=digest(args.reference_probe.read_bytes()),
                  key_rgb16=key, cases=receipt)
    (args.output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
