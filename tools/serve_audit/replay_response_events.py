"""Replay retained Thor SSE via stock SDKs on an ephemeral loopback HTTP listener."""
import argparse
import gzip
import json
import subprocess
import threading
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .response_event_matrix import DIRECTORY, load_corpus, render
from .sdk_error_evidence import digest
from .speech_pressure_matrix import require


@contextmanager
def replay_endpoint(cases, *, interruption=None):
    counts = Counter()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            name = data.get('input')
            if (name not in cases or self.path != '/v1/responses' or data.get('stream') is not True
                    or data.get('model') != 'thor-replay'):
                self.send_error(400)
                return
            body = cases[name][1]
            counts[name] += 1
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if interruption is not None and name == 'interrupted':
                # Deliberately close below the declared length, after complete SSE frames.
                self.wfile.write(interruption['prefix'])
                self.close_connection = True
            else:
                self.wfile.write(body)

        def do_GET(self):
            target = urlsplit(self.path)
            if (interruption is None or target.path != '/v1/responses/' + interruption['id']
                    or parse_qs(target.query) != {'stream': ['true'],
                                                  'starting_after': [str(interruption['after'])]}):
                self.send_error(400)
                return
            body = interruption['suffix']
            counts['retrieve'] += 1
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/v1', counts
        finally:
            server.shutdown()
            thread.join()


def replay(cases, versions, plan, *, compatible_cases=()):
    observations = {}
    directory = Path(__file__).resolve().parent
    require(set(versions) == set(plan['sdks']), 'SDK plan and pinned versions differ')
    with replay_endpoint(cases) as (base, counts):
        for version in versions:
            location = plan['sdks'][version]
            request = {'base': base, 'cases': list(cases), 'compatible_cases': list(compatible_cases)}
            if version.startswith('python-'):
                command = [location, '-m', 'tools.serve_audit.response_event_reader']
            else:
                command = [plan['node'], directory / 'response_event_reader.mjs']
                request['package'] = location
            previous = counts.copy()
            output = subprocess.run(command, text=True, input=json.dumps(request),
                                    stdout=subprocess.PIPE, cwd=directory.parents[1], timeout=120, check=True)
            observations[version] = json.loads(output.stdout)
            expected = Counter({case: 1 for case in cases})
            if version.startswith('python-'):
                if 'compaction' in cases:
                    expected['compaction'] += 1
                expected.update(compatible_cases)
            require(counts - previous == expected, f'{version} HTTP request count differs')
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path, required=True,
                        help='JSON with sdks (version to Python executable / Node package) and node')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    sources = args.root / 'docs/evidence' / DIRECTORY / 'sources.json'
    spec = json.loads(sources.read_bytes())
    tags, cases = load_corpus(args.root, spec)
    observations = replay(cases, spec['sdk_versions'], json.loads(args.sdk_plan.read_bytes()))
    table, summary = render(tags, cases, spec['sdk_versions'], observations)
    args.output.mkdir(parents=True, exist_ok=True)
    packed = gzip.compress(json.dumps(observations, ensure_ascii=False, separators=(',', ':'),
                                     sort_keys=True).encode(), compresslevel=9, mtime=0)
    readers = ('tools/serve_responses/compact_client.py', 'tools/serve_audit/response_event_reader.py',
               'tools/serve_audit/response_event_reader.mjs')
    receipt = {'readers_sha256': {path: digest((args.root / path).read_bytes()) for path in readers},
               'scope': 'loopback replay of retained Thor responses', 'model_starts': 0,
               'sources_sha256': digest(sources.read_bytes()), 'observations_sha256': digest(packed),
               'matrix_sha256': digest(table.encode()), 'summary': summary}
    (args.output / 'sdk-observations.json.gz').write_bytes(packed)
    (args.output / 'matrix.csv').write_text(table)
    (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
