"""Exercise the release checker using copies of the rev786 qualification records."""
import copy
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.ci import release_conditions as audit

SOURCE = ROOT / 'docs/evidence/serve-reader-provider-release-20261215'
OLD = SOURCE.parent / 'serve-runtime-safety-release-20261215'
REG = SOURCE / 'registration'


def read(path):
    return json.loads(path.read_bytes())


def replay():
    previous = read(OLD / 'issued.json')
    queue = read(REG / 'queue-before.json')
    original = read(REG / 'condition-match.json')
    issued = read(SOURCE / 'issued.json')
    assert audit.match(queue, previous, REG) == original
    assert audit.match(queue, previous, REG, issued=issued) == dict(original, issued_revision=786)
    base = {k: read(REG / (k + '.json')) for k in
            ('packages', 'source-reuse', 'conditions', 'distribution-plan')}
    old = read(OLD / 'registration/distribution-plan.json')['roles']
    (ROOT / 'build').mkdir(exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as directory:
        candidate = Path(directory)

        def observe(name, records):
            for k, value in records.items():
                (candidate / (k + '.json')).write_text(json.dumps(value))
            try:
                assert audit.match(queue, previous, candidate) == original
            except ValueError as exc:
                results[name] = str(exc)
            else:
                results[name] = 'accepted'

        observe('control', base)
        for role in ('primary', 'fallback'):
            for key, field, source, prefix in (
                    ('clients', 'client_files', 'client_sources', 'engine/clients/'),
                    ('service', 'service_sources', 'service_sources', 'source/')):
                for path, value in base['source-reuse'][source].items():
                    member = prefix + path
                    dist = base['distribution-plan']['roles'][role]
                    stale = dist['changes'][member]
                    assert stale != value == dist['files'][member]
                    assert stale == old[role]['files'][member]
                    case = role + '/' + member
                    records = copy.deepcopy(base)
                    records['packages'][role][field][path] = stale
                    observe('stale/' + case, records)
                    del records['packages'][role][field][path]
                    observe('missing/' + case, records)
                    records = copy.deepcopy(base)
                    records['distribution-plan']['roles'][role]['files'][member] = stale
                    observe('plan/' + case, records)
                    if role == 'primary':
                        records = copy.deepcopy(base)
                        for proof in records['conditions']:
                            if path in proof[key]:
                                proof[key].remove(path)
                        observe('unclaimed/' + member, records)
                        del records['source-reuse'][source][path]
                        observe('omitted/' + member, records)
    return results


if __name__ == '__main__':
    print(json.dumps(replay(), indent=2, sort_keys=True))
