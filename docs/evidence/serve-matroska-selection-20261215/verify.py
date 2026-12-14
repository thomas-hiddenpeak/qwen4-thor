"""Verify multitrack video identity, pixels, TLS answers and cleanup offline."""
from base64 import b64decode
import tarfile
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-response-job-memory-20261215'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


old, new = read(parent / 'native.json'), read('native.json')
required = check(old, new, read(parent / 'intermediates.json'))
assert required == []
reuse = read('direct-plan.json')['reuse_direct']
assert set(reuse) == {'CMakeFiles/q4t.dir/src/main.cpp.o'}
assert all(new['retained'][k] == read(parent / 'intermediates.json')[k] == v for k,v in reuse.items())
assert "AssertionError: set()" in (d / 'direct-mismatch.log').read_text()
assert new['gateway_source'] == hashlib.sha256((root / 'src/service/ingress_main.cpp').read_bytes()).hexdigest()
assert new['previous_archive'] == old['lib'] and new['prior'] == old['candidate_engine']
assert read('verified.json') == dict(rebuild_direct=required, reuse_direct=reuse, files_verified=True)
assert new['prior'] == old['candidate_engine'] == read(parent / 'native.json')['candidate_engine']
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert set(delta) == {
    'src/server/file_video.cpp', 'src/server/file_video_worker.cpp',
    'src/server/file_video_container.h', 'src/server/media_codec_runtime.h'}
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert len(updated) == 0 and updated == {k:v for k,v in delta.items() if k in semantics}
for k,v in updated.items():
    assert semantics[k] == v[1] == hashlib.sha256((root / k).read_bytes()).hexdigest()
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
def compiled_in(filename):
    log = (d / filename).read_text()
    assert 'warning:' not in log and 'error:' not in log
    return sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))


compiled = compiled_in('build.log')
graph = read('graph.json')
assert not graph['missing'] and not graph['additional'] and graph['checked'] == 652
assert len(compiled) == 12 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 106 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6

assert 'DisplayGeometry' in (d / 'build-first.log').read_text()
assert not compiled_in('unit-build.log')
names = (d / 'selected.txt').read_text().splitlines()
assert len(set(names)) == len(names) == 24
assert {'file_video_matroska_binds_default_video_before_both_timing_passes',
        'file_video_matroska_selection_excludes_disabled_and_ambiguous_ids',
        'file_snapshot_matroska_replays_default_track_after_source_removal'} <= set(names)
assert (d / 'unit.log').read_text().splitlines() == [
    *['[PASS] ' + n for n in names], '24 tests, 24 passed, 0 failed, 0 skipped']
for label, link in [('before', old), ('after', new)]:
    assert (d / f'probe-{label}.log').read_text().splitlines()[-1].split()[:2] == [label, link['lib']]


def digest(data):
    return hashlib.sha256(data).hexdigest()


with tarfile.open(d / 'fixtures.tar.gz') as tar:
    blobs = {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}
assert len(blobs) == 22
fixtures = root / 'tests/fixtures/file_video'
for name, key in [('default-second.mkv', 'inputs/second.mkv'),
                  ('default-second.webm', 'inputs/live.webm'),
                  ('default-short.mkv', 'variants/short.mkv'),
                  ('blue-red.webm', 'inputs/blue.webm')]:
    assert (fixtures / name).read_bytes() == blobs[key]


def rows(name, size):
    mapping = {}
    for line in (d / (name + '.jsonl')).read_text().splitlines():
        row = json.loads(line)
        path = Path(row['path'])
        if path.parent == Path('tests/fixtures/file_video'):
            data = (fixtures / path.name).read_bytes()
        else:
            assert path.parent.parent == Path('build') / d.name
            data = blobs[str(Path(path.parent.name) / path.name)]
        assert digest(data) == row['sha256'] and path.name not in mapping
        mapping[path.name] = row
    assert len(mapping) == size
    return mapping


def reject(row, workers):
    assert row['http'] == 400 and row['code'] == 'invalid_file_video'
    assert not row['valid'] and not row['frames'] and row['workers'] == workers


def match(row, ref, track=None):
    assert row['http'] == 200 and row['valid'] == 1 and row['workers'] == 1
    assert row['count'] == ref['count'] and row['duration'] == ref['duration']
    assert row['frames'] == ref['frames'] and len(row['frames']) == 4
    assert row['conversion'].get('matroska_video') == track
    if track:
        assert row['conversion']['duration_source'] == 'video_packet_end'


before, after, variants = rows('before', 10), rows('after', 10), rows('variants', 14)
assert before.keys() == after.keys()
red, blue = after['red.mkv'], after['blue.webm']
assert red['frames'] != blue['frames'] and red['duration'] == blue['duration'] == 6000000000
for name, row in before.items():
    assert row['sha256'] == after[name]['sha256']
    if name in ('blue.webm', 'red.mkv', 'one.mkv'):
        match(row, after[name])
        match(after[name], red if name == 'red.mkv' else blue)
    else:
        reject(row, 1)
for name in ('first.mkv', 'both.mkv', 'neither.mkv'):
    match(after[name], red, '1:1')
match(after['blue-first.mkv'], red, '2:2')
for name in ('second.mkv', 'live.webm'):
    match(after[name], blue, '2:2')
match(after['audio-first.mkv'], blue, '3:3')
for key in ('bad-flag', 'disabled-all', 'duplicate-flag', 'duplicate-number', 'duplicate-uid', 'zero-uid'):
    reject(variants[key + '.mkv'], 0)
reject(variants['unknown-codec.mkv'], 1)
match(variants['transition.mkv'], red)
for key in ('unknown-secondary.mkv', 'disabled-second.mkv'):
    match(variants[key], red, '1:1')
match(variants['disabled-first.mkv'], blue, '2:2')
match(variants['large-uid.mkv'], blue, '2:9223372036854775837')
match(variants['short.mkv'], variants['h264.mkv'], '1:1')
assert variants['short.mkv']['duration'] == 3000000000

previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
samples = [json.loads(line) for line in decompress('nvml.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 49
from tools.evalscope.nvml_process_query import verify_lease_samples
verify_lease_samples(lease, samples)
assert all(r['status'] == 'OK' for r in samples)
result = read('result.json')
assert {p for r in samples for p in r['pids']} == {result['pid']}
domain = read('domain.json')
assert read('cleanup.json') == dict(domain=domain['domain_id'], removed=True, child=0)
assert not domain['policy']['physical_ram_limit']
assert domain['policy']['service']['memory_high_bytes'] == 20 << 30
assert domain['policy']['service']['memory_max_bytes'] == 24 << 30
assert result['model_exit'] == 0 and result['starts'] == 1
assert result['protected_unchanged'] and len(result['protected']) == 13
assert result['ports_free'] and result['protected'] == read(previous_run / 'result.json')['protected']
assert result['registered_revision'] == 782 and result['registered_engine'] == new['registered_782']
assert result['engine'] == new['candidate_engine'] and result['protocol'] == new['candidate_protocol']
assert result['ingress'] == new['ingress']
assert result['worker_sha256'] == read('../serve-live-worker-memory-20261214/workers.json')['binaries']

HERE = d
RELEASE = d.parent / "serve-inference-contract-release-20261214"


def load(name):
    path = HERE / name
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def answer(response):
    assert response["status"] == "completed"
    text, = [p["text"] for i in response["output"] if i["type"] == "message"
             for p in i["content"] if p["type"] == "output_text"]
    return json.loads(text)


def http(native):
    result, lease = load("result.json"), load("lease.json")
    published = json.loads((RELEASE / "issued.json").read_bytes())["publication"]
    assert published["publication_revision"] == result["registered_revision"] == 782
    assert published["desired"] == "STOPPED" and result["manifest"] == published["primary"]
    assert result["status"] == "PASS" and result["protocol"] == native["candidate_protocol"]
    assert result["engine"] == native["candidate_engine"] != published["engine"]
    assert result["starts"] == 1 and result["model_exit"] == 0 and result["ports_free"]
    assert result["protected_unchanged"] and len(result["protected"]) == published["protected_files"] == 13
    samples = [json.loads(line) for line in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {pid for row in samples for pid in row["pids"]} == {result["pid"]} and not samples[-1]["pids"]
    raw, business, bodies = load("http.json.gz"), result["business"], load("requests.json.gz")
    requests = business["requests"]
    assert set(requests) == set(raw) == set(bodies) | {"upload"}
    assert business["public_requests"] == len(raw) == 12 and business["generations"] == 2
    assert set(raw) == {"capabilities", "upload", "disabled_all", "duplicate_number", "h264_tokens", "vp9_tokens",
                        "h264_response", "vp9_stream", "delete", "deleted_file", "foreign", "stored"}
    for key, wire in raw.items():
        assert requests[key]["wire_sha256"] == digest(wire.encode())
        assert requests[key]["status"] == {"duplicate_number": 400, "disabled_all": 400, "deleted_file": 404, "foreign": 404}.get(key, 200)
        assert requests[key]["tenant"] == ("beta" if key == "foreign" else "alpha")
    clips = {"h264": blobs["inputs/first.mkv"], "vp9": blobs["inputs/second.mkv"]}
    assert all(digest(data) == business[c + "_sha256"] for c, data in clips.items())
    upload, deleted = json.loads(raw["upload"]), json.loads(raw["delete"])
    assert upload["filename"] == "clip.mkv" and upload["bytes"] == len(clips["vp9"])
    assert upload["id"] == business["file_id"] == deleted["id"] and deleted["deleted"]
    for key in ("delete", "deleted_file"):
        assert requests[key]["path"] == "/files/" + upload["id"]
    assert requests["delete"]["method"] == "DELETE" and requests["deleted_file"]["method"] == "GET"
    assert raw["deleted_file"] == raw["foreign"] and json.loads(raw["foreign"])["error"]["code"] == "object_not_found"
    for key in ("duplicate_number", "disabled_all"):
        assert json.loads(raw[key])["error"]["code"] == "invalid_file_video"
    assert clips["h264"] != clips["vp9"] and business["model_pid"] == result["pid"]
    assert business["status"] == "PASS"
    for key, expected in (("duplicate_number", blobs["variants/duplicate-number.mkv"]),
                          ("disabled_all", blobs["variants/disabled-all.mkv"]),
                          ("h264_response", clips["h264"])):
        content = bodies[key]["input"][0]["content"][0]
        prefix, data = content["file_data"].split(",", 1)
        assert prefix == "data:video/x-matroska;base64" and b64decode(data, validate=True) == expected
    assert bodies["vp9_stream"]["input"][0]["content"][0]["file_id"] == upload["id"]
    assert bodies["vp9_stream"]["stream"] is True
    events = [json.loads(line[6:]) for line in raw["vp9_stream"].splitlines() if line.startswith("data: {")]
    assert [e["sequence_number"] for e in events] == list(range(business["events"]))
    assert events[0]["type"] == "response.created" and events[-1]["type"] == "response.completed"
    direct, live, saved = json.loads(raw["h264_response"]), events[-1]["response"], json.loads(raw["stored"])
    assert saved["id"] == live["id"] == business["stored_id"] and direct["id"] != live["id"]
    for key in ("stored", "foreign"):
        assert requests[key]["path"] == "/responses/" + live["id"] and requests[key]["method"] == "GET"
    assert answer(live) == answer(saved) == business["reverse_answer"] == {"start": "blue", "end": "red"}
    assert answer(direct) == business["answer"] == {"start": "red", "end": "blue"}
    assert json.loads("".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")) == answer(saved)
    assert saved["usage"] == live["usage"]
    for codec, label, response in (("h264", "h264_response", direct), ("vp9", "vp9_stream", live)):
        count = codec + "_tokens"
        assert all(bodies[label][k] == v for k, v in bodies[count].items())
        assert json.loads(raw[count])["input_tokens"] == response["usage"]["input_tokens"] == business["counts"][codec] > 0
    clients = load("sdks.json")
    assert {r["sdk"] for r in clients} == {"python-2.8.1", "python-2.33.0", "python-3.42.1",
                                         "python-3.55.1", "node-6.34.0", "node-7.47.0"}
    for r in clients:
        assert r["seen"] == ["upload", "duplicate_number", "disabled_all", "h264_response", "vp9_stream", "foreign", "stored"]
        assert r["direct"] == answer(direct)
        assert r["stored"] == saved["id"] and r["answer"] == answer(saved) and r["events"] == len(events)


http(new)
print('24 native cases, 7 prior failures, 12 variants, 12 TLS requests, both answers, 6 SDKs and cleanup OK')
