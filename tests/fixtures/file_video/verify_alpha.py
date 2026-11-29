"""Generate lossless QuickTime ARGB tracks and check complete composited frames."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from generate_layers import boxes
from verify_graphics import decode


EDGE = 32
FRAMES = 4


def foreground(x, y, t):
    return ((x * 7 + t * 3) % 256, (y * 5 + t * 11) % 256,
            (x + y + t * 13) % 256, (0, 43, 128, 211, 255)[(x // 4 + y // 4 + t) % 5])


def background(x, y, t):
    return ((173 + t * 3) % 256, (x + 149) % 256, (y + 61) % 256)


def stored(x, y, t, mode):
    r, g, b, a = foreground(x, y, t)
    if mode in (257, 258):
        matte = 255 if mode == 257 else 0
        return tuple((c * a + matte * (255 - a) + 127) // 255 for c in (r, g, b)) + (a,)
    return r, g, b, a


def argb_track(mode, back=False):
    data = bytearray()
    for t in range(FRAMES):
        for y in range(EDGE):
            for x in range(EDGE):
                r, g, b, a = (*background(x, y, t), 255) if back else stored(x, y, t, mode)
                data.extend((a, r, g, b))
    return bytes(data)


def make_movie(path, mode, colors, layers, scaled):
    path.mkdir()
    source = path / 'source.mov'
    args = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error']
    for index in range(layers):
        data = argb_track(mode, back=index == 1)
        raw = path / f'track-{index}.argb'
        raw.write_bytes(data)
        args += ['-f', 'rawvideo', '-pix_fmt', 'argb', '-video_size', f'{EDGE}x{EDGE}',
                 '-framerate', '2', '-i', str(raw)]
    for index in range(layers):
        args += ['-map', f'{index}:v:0']
    subprocess.run(args + ['-c:v', 'rawvideo', '-pix_fmt', 'argb', '-threads', '1', source],
                   check=True, timeout=20)
    raw = bytearray(source.read_bytes())

    def children(parent, kind):
        return [(a, b) for k, a, b in boxes(raw, *parent) if k == kind]

    movie, = children((0, len(raw)), b'moov')
    tracks = children(movie, b'trak')
    assert len(tracks) == layers
    for n, track in enumerate(tracks):
        (header, end), = children(track, b'tkhd')
        assert raw[header] == 0 and end - header == 84
        raw[header + 3] |= 1
        struct.pack_into('>hH', raw, header + 32, n, 0)
        if not n and scaled:
            struct.pack_into('>I', raw, header + 76, 2 * EDGE << 16)
        media, = children(track, b'mdia')
        info, = children(media, b'minf')
        (start, end), = children(info, b'vmhd')
        assert end - start == 12
        struct.pack_into('>4H', raw, start + 4, *((0, 0, 0, 0) if n else (mode, *colors)))
    return bytes(raw)


def pixel_numerator(src, dest, c, mode, colors):
    a = src[3]
    if mode in (257, 258):
        matte = 255 if mode == 257 else 0
        return max(0, min(255 * 255, src[c] * 255 + (dest - matte) * (255 - a))) * 65535
    weight = a * (colors[c] if mode == 260 else 65535)
    return src[c] * weight + dest * (255 * 65535 - weight)


def expected(mode, colors, layers, scaled, t):
    rgb = bytearray()
    width = EDGE * (2 if scaled else 1)
    for y in range(EDGE):
        for x in range(width):
            dst = background(x, y, t) if layers == 2 and x < EDGE else (0, 0, 0)
            # Four quarter-pixel units (magnified pixels are 1/4 or 3/4).
            position = 2 * x - 1 if scaled else 4 * x
            left, q = divmod(position, 4)
            a = stored(max(0, min(EDGE-1, left)), y, t, mode)
            b = stored(max(0, min(EDGE-1, left+1)), y, t, mode)
            denominator = 4 * 255 * 65535
            for c in range(3):
                p = (4-q)*pixel_numerator(a, dst[c], c, mode, colors)
                p += q*pixel_numerator(b, dst[c], c, mode, colors)
                rgb.append((p + denominator//2)//denominator)
    return bytes(rgb)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    rows = {}
    for mode in (256, 257, 258, 260):
        for layers, scaled in ((1, False), (2, False), (2, True)):
            colors = (16777, 65535, 0)
            label = f'mode-{mode}-layers-{layers}-scale-{int(scaled)}'
            data = make_movie(args.output / (label+'-source'), mode, colors, layers, scaled)
            w, h, n, frames = decode(args.probe, args.output / label, data)
            assert (w, h, n) == (EDGE * (2 if scaled else 1), EDGE, FRAMES)
            assert len(frames) == FRAMES
            hashes = []
            for t in range(FRAMES):
                i, dt, rgb = frames[t * 500_000_000]
                assert (i, dt) == (t, 500_000_000)
                want = expected(mode, colors, layers, scaled, t)
                assert rgb == want, (label, t, sum(a != b for a,b in zip(rgb,want)))
                hashes.append(hashlib.sha256(rgb).hexdigest())
            rows[label] = {'source_sha256': hashlib.sha256(data).hexdigest(), 'frame_sha256': hashes}
    counts = Counter(argb_track(256)[::4])
    result = {'frames': sum(len(r['frame_sha256']) for r in rows.values()), 'cases': rows,
              'source_alpha_counts': dict(counts), 'probe_sha256': hashlib.sha256(args.probe.read_bytes()).hexdigest()}
    (args.output / 'result.json').write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
