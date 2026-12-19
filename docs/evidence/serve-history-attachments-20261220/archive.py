"""Select raw test bodies and lifecycle records. Never collect credentials."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    (HERE / path).write_bytes(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))


def capture(stage, build, work):
    first = stage == 'verified'
    inputs = work / 'initial' if first else work
    outputs = inputs if first else build
    device = work / stage
    http = device / 'after/http'
    source = inputs / 'sources.json' if first else build / 'identity/generated/q4t/server/chat_protocol_sources.json'
    (HERE / (stage + '-lease.json')).write_bytes((device / 'lease/exit.json').read_bytes())
    results = read(http / 'result.json')
    assert results['business'] == read(http / 'business.json')
    # Include only the per-request text payloads, never the headers or client policy.
    messages = {}
    for row in results['business']['requests']:
        name = row['name']
        request = (http / (name + '.request')).read_text() if row['method'] == 'POST' else ''
        messages[name] = [request, (http / (name + '.wire')).read_text()]
    log = (http / 'model.log').read_text()
    keep = ('event=end ', 'shutdown complete', '[moe-release]', '"event":"server_destroyed"')
    return dict(native=read(outputs / 'native.json'), sources=source.read_text(),
                probe=read(outputs / 'after-link.json'), units=read(outputs / 'units-link.json'),
                tests=(outputs / 'units.log').read_text(), limits=read(inputs / 'limits.json'),
                result=results, messages=messages,
                queries=[json.loads(x) for x in (device / 'lease/nvml-queries.jsonl').read_text().splitlines()],
                model=[x for x in log.splitlines() if any(key in x for key in keep)])


if __name__ == '__main__':
    b, w = map(Path, sys.argv[1:])
    write('device.json.gz', dict(ingress=read(b / 'ingress.json'),
                                 **{k: capture(k, b, w) for k in ['verified', 'indexes']}))
    write('host.json.gz', dict(history=read(w / 'history.json'), schemas=read(w / 'declarations.json'),
                               audit=read(b / 'final-audit.log'),
                               sdk={file.stem: read(file) for mode in ['masked', 'visible']
                                    for file in sorted(w.glob('*-' + mode + '.json'))}))
