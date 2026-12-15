"""Collect captured native SSEs and independent resource reads, where available."""
import gzip
import json
from pathlib import Path
import tarfile

EVIDENCE = Path(__file__).resolve().parents[1]
FILES = {
    'file-hidden': 'serve-file-search-business-20261112/hidden.wire',
    'moderation': 'serve-moderation-business-20261110/combined.wire',
    'summary': 'serve-responses-summary-business-20261109/business-02/tool.wire',
    'refusal': 'serve-refusal-business-20261112/response-refusal.wire',
    'compaction': 'serve-compaction-business-20261109/automatic.wire',
    'probability': 'serve-responses-business-20261109/business-01/probabilities-replay.wire',
    'probability-stored': 'serve-responses-business-20261109/business-01/probabilities-get.wire',
}
TARS = {
    'mcp': 'serve-mcp-business-20261116/business.tar.gz',
    'web': 'serve-web-search-business-20261117/records.tar.gz',
    'discovery': 'serve-tool-discovery-business-20261113/business.tar.gz',
}
BLOBS = {
    'python': 'serve-program-python-20261212/execution-wire.json.gz',
    'shell': 'serve-program-shell-runtime-20261212/initial-wire.json.gz',
    'audio': 'serve-responses-audio-20261212/wire.json.gz',
}


def raw():
    for name, path in FILES.items():
        yield name, (EVIDENCE / path).read_bytes().decode()
    for name, path in TARS.items():
        with tarfile.open(EVIDENCE / path) as archive:
            folder = 'business-03/' if name == 'web' else 'business-02/'
            for member in sorted(archive.getnames()):
                if member.endswith('.wire') and member.startswith(folder):
                    yield name + '-' + Path(member).stem, archive.extractfile(member).read().decode()
    for name, path in BLOBS.items():
        records = json.loads(gzip.decompress((EVIDENCE / path).read_bytes()))
        for label, text in records.items():
            if isinstance(text, str):
                yield name + '-' + label, text


def cases():
    stored = {}
    samples = []
    for name, wire in raw():
        if wire.startswith('{'):
            response = json.loads(wire)
            if response.get('object') == 'response':
                stored.setdefault(response['id'], []).append((name, response))
        if wire.startswith('event: response.created'):
            events = [json.loads(line[6:]) for line in wire.splitlines()
                      if line.startswith('data: {')]
            samples.append((name, events, wire))
    for name, events, wire in samples:
        candidates = stored.get(events[0]['response']['id'], [])
        last = events[-1].get('response')
        if last and last['status'] in ('completed', 'incomplete', 'failed'):
            source, body = next(((k, r) for k, r in candidates if r == last),
                                ('terminal', last))
        else:
            source, body = next((k, r) for k, r in candidates if r['status'] == 'cancelled')
        yield name, events, source, body, wire
