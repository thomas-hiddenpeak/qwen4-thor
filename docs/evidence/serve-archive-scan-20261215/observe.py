"""Compare an isolated registry scan over four actual archived Thor registrations."""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def main(repo, work, source, label, history):
    sys.path.insert(0, str(repo))
    from tools.serve_recovery import (model_content, profile_bundle, profile_evidence,
                                      profile_live_reuse, version_registration)
    meta = read(work / 'source-data.json')
    assert sha(source) == meta[label] and sha(history) == meta['history']
    spec = importlib.util.spec_from_file_location('archive_' + label, source)
    archive = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(archive)
    registry = work / 'records'
    folder = registry / version_registration.DIRECTORY
    records = meta['records']
    material = {}
    for row in records:
        path = folder / (row['cycle'] + '.json')
        assert sha(path) == row['input']
        item = read(path)
        assert row['revision'] == item['candidate']['revision']
        assert row['role_manifests'] == {name: v['descriptor']['manifest_sha256']
                                        for name, v in item['registration']['payloads'].items()}
        material[row['cycle']] = item
    top = material[records[-1]['cycle']]
    binding, selected = top['binding'], top['candidate']
    assert all(v['binding'] == binding for v in material.values())
    proof = model_content.publication_proof(read(history))
    reader = model_content.HistoricalModelReader(proof['descriptor'], proof['acceptance'])
    counts = Counter()
    traversals = []
    def instrument(module, name, kind):
        actual = getattr(module, name)
        def observed(*args, **kwargs):
            counts[kind] += 1
            return actual(*args, **kwargs)
        return patch.object(module, name, observed)

    original = version_registration.intent
    def observe_entry(data, *args, **kwargs):
        before = counts.copy()
        start = time.monotonic()
        result = original(data, *args, **kwargs)
        number = data['candidate']['revision']
        traversals.append(dict(revision=number, counts=dict(counts-before),
                               seconds=round(time.monotonic()-start, 3)))
        print(label, traversals[-1], flush=True)
        return result

    chosen = archive.entries if label == 'before' else archive._archive_entries
    with ExitStack() as stack:
        for module, name, kind in (
                (profile_live_reuse, 'validate', 'history'),
                (profile_bundle, 'verify_record', 'capacity'),
                (profile_bundle, 'compatible', 'program_binding'),
                (reader, 'verify', 'package')):
            stack.enter_context(instrument(module, name, kind))
        stack.enter_context(patch.object(version_registration, 'intent', observe_entry))
        start = time.monotonic()
        result = chosen(registry, binding, selected, read_bundle=reader.verify)
        seconds = round(time.monotonic() - start, 3)
    assert {k: v for k, (_, v) in result.items()} == material
    assert all(sha(result[r['cycle']][0]) == r['input'] for r in records)
    assert profile_evidence._maintenance_live_records.get() is None
    assert profile_evidence._verified_live_records.get() is None
    assert not (work / (label + '.json')).exists()
    summary = dict(scan=label, source=sha(source), registers=sha(work/'source-data.json'),
                   seconds=seconds, counts=dict(counts), traversals=traversals,
                   results={k: sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
                            for k, (_, v) in result.items()},
                   returned_original_values=True, files_unchanged=True, scope_closed=True,
                   model_actions=0)
    with (work / (label + '.json')).open('x') as output:
        output.write(json.dumps(summary, indent=2) + '\n')
    print('Scan', label, seconds, dict(counts), flush=True)


if __name__ == '__main__':
    repo, work, source, label, history = sys.argv[1:]
    main(Path(repo).resolve(), Path(work).resolve(), Path(source).resolve(), label, Path(history))
