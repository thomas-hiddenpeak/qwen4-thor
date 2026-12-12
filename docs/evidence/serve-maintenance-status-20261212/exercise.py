"""Exercise registration scopes against two retained, independently sealed packages."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent / 'serve-registration-history-cpu-20261212'
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import profile_bundle, profile_evidence, profile_live_reuse
from tools.serve_service import package


def exercise(work):
    inputs = json.loads((PILOT / 'inputs.json').read_bytes())
    pilot = runpy.run_path(str(PILOT / 'measure.py'))
    entries = [pilot['load'](Path(inputs[role]['package']), inputs[role]['manifest_sha256'])
               for role in ('first', 'second')]
    other = package.sha(Path(inputs['other_program']['path']))
    assert other == inputs['other_program']['sha256']
    first, second = entries
    assert first[3] == second[3] and first[1] != second[1]
    counts = Counter()

    def check(path, entry):
        before = counts.copy()
        with profile_evidence.qualification_scope():
            profile_bundle.verify(path, entry[1], entry[2])
        return {name: counts[name] - before[name] for name in ('history', 'capacity', 'program_binding')}

    with tempfile.TemporaryDirectory(dir=work) as temporary, ExitStack() as checks:
        scratch = Path(temporary)
        for name in pilot['NAMES']:
            filename = f'profile-{name}.json'
            shutil.copyfile(second[0] / filename, scratch / filename)
        for module, method, key in ((profile_live_reuse, 'validate', 'history'),
                                    (profile_bundle, 'verify_record', 'capacity'),
                                    (profile_bundle, 'compatible', 'program_binding')):
            checks.enter_context(pilot['counter'](module, method, counts, key))
        with profile_evidence.maintenance_query_scope():
            initial = check(first[0], first)
            shared = check(scratch, second)
            with profile_evidence.qualification_scope():
                failures = pilot['controls'](scratch, second[1], second[2], other)
        with profile_evidence.maintenance_query_scope():
            independent = check(scratch, second)
        assert all(package.sha(scratch / f'profile-{key}.json') == value
                   for key, value in second[3].items())
    return dict(manifests=[inputs[k]['manifest_sha256'] for k in ('first', 'second')],
                evidence_sha256=first[3], other_program=other, first=initial,
                shared=shared, next_query=independent, rejected=failures,
                scratch_removed=not scratch.exists())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(exercise(args.work), indent=2) + '\n')
