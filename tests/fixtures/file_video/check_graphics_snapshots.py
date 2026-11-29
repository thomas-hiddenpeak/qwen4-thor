"""Check the two video snapshots retained by the native TLS graphics fixture."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import struct


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unpack(objects, owner, data):
    chunks = []
    for spec in data['blob']['chunks']:
        path = objects / (owner + '.tool_run.' + spec['id'] + '.json')
        chunk = json.loads(path.read_bytes())['record']
        assert chunk['owner'] == owner and chunk['id'] == spec['id']
        raw = base64.b64decode(chunk['data']['base64'], validate=True)
        assert len(raw) == spec['bytes'] and digest(raw) == spec['sha256'] == chunk['data']['sha256']
        chunks.append(raw)
    blob = b''.join(chunks)
    assert len(blob) == data['blob']['bytes']
    parts = []
    at = 0
    for segment in data['segments']:
        raw = blob[at:at + segment['bytes']]
        assert len(raw) == segment['bytes'] and digest(raw) == segment['sha256']
        parts.append(raw)
        at += len(raw)
    assert at == len(blob)
    return json.loads(parts[0]), parts[1:]


def verify(objects, controls):
    owner = digest(b'client:alpha')
    by_source = {v['source']: label for label, v in controls.items()}
    assert set(by_source.values()) == {'uploaded', 'inline'}
    videos = {}
    strings = 0
    for path in sorted(objects.glob(owner + '.input_snapshot.*.json')):
        record = json.loads(path.read_bytes())['record']
        assert record['owner'] == owner and record['kind'] == 'input_snapshot'
        meta, parts = unpack(objects, owner, record['data'])
        if meta['format'] == 'q4t.application_string.v1':
            assert len(parts) == 1 and meta['bytes'] == len(parts[0]) and meta['sha256'] == digest(parts[0])
            strings += 1
            continue
        assert meta['format'] == 'q4t.file_input_snapshot.v3' and len(meta['videos']) == 1
        label = by_source[digest(parts[0])]
        assert label not in videos
        source = controls[label]
        video = meta['videos'][0]
        conv = video['conversion']
        assert conv['source_sha256'] == meta['source_sha256'] == source['source']
        assert conv['format'] == 'q4t.cpu_video_png.v10' and (conv['width'], conv['height']) == (128, 64)
        geometry = conv['display_geometry']
        assert geometry['decoded_frames'] == 16
        assert [(x['source']['track_id'], x['source']['graphics_mode']) for x in geometry['layers']] == [(2, 0), (1, 256)]
        frames = []
        for ref, frame, want in zip(video['frames'], conv['frames'], source['frames'], strict=True):
            png = parts[ref['part']]
            assert png[:8] == bytes.fromhex('89504e470d0a1a0a') and struct.unpack_from('>II', png, 16) == (128, 64)
            assert digest(png) == frame['sha256'] == want['png']
            assert all(ref[k] == frame[k] for k in ('timestamp_ns', 'duration_ns', 'source_index'))
            assert (frame['source_index'], frame['timestamp_ns'], frame['duration_ns']) == (want['index'], want['time'], want['duration'])
            frames.append(frame)
        assert len(frames) == 4
        videos[label] = {'source_sha256': source['source'], 'format': conv['format'], 'frames': frames}
    assert set(videos) == set(controls)
    return {'videos': videos, 'verified_application_strings': strings}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('objects', type=Path)
    parser.add_argument('controls', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.objects, json.loads(args.controls.read_bytes())), indent=2))
