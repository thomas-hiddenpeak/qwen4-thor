"""Regression cases from independent review. Only use disposable test state."""
import json
from pathlib import Path
import os
import shutil
import sys
import tempfile

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publication_contract import Fixture, ROOT, read, sha, uid
from tools.serve_recovery import access_store, profile_store, profile_policy, store


def run(exe, work, packages, old):
    def initial(label):
        f = Fixture(exe, work/label, packages)
        f.call(f.args(0))
        f.call(f.args(0, 0))
        return f

    def observe(f):
        files = [f.state/'service.json']
        files.extend(sorted(f.state.glob('*/policy.json')))
        return [sha(p) for p in files], os.readlink(f.default/'.q4t-publication/current')

    report = dict(original=old, model_starts=0)
    stale = initial('stale')
    private = stale.default/'.q4t-publication'
    foreign = private/'current.new'
    foreign.symlink_to('unrelated')
    before = observe(stale)
    staged = set((private/'generations').iterdir())
    stale.call(stale.args(1, 0, 2), 1)
    assert foreign.readlink().name == 'unrelated'
    report['no_partial_switch'] = before == observe(stale) and staged == set(
        (private/'generations').iterdir())
    assert report['no_partial_switch'] != old

    missing = initial('missing')
    for name in ('service-publication', 'service-publication.json', 'service-publication-intents'):
        (missing.state/name).rename(missing.work/name)
    missing.default = missing.work/'another-default'
    missing.default.mkdir()
    before = sha(missing.state/'service-deployment/policy.json')
    missing.call(missing.args(0, 0), 0 if old else 1)
    report['no_reseed'] = (not list(missing.default.iterdir()) and
                           before == sha(missing.state/'service-deployment/policy.json') and
                           not list(missing.state.glob('service-publication*')))
    assert report['no_reseed'] != old

    isolated = Fixture(exe, work/'legacy', packages)
    copy = isolated.work/'bundle'
    shutil.copytree(packages[0][0], copy, symlinks=True)
    legacy = copy/'bin/q4t'
    assert legacy.is_file() and not legacy.is_symlink()
    legacy.chmod(0o700)
    original = legacy.read_bytes()
    legacy.write_bytes(original.replace(b'import os', b'import os ', 1))
    assert original != legacy.read_bytes()
    args = isolated.args(0)
    args[args.index('--package')+1] = copy
    isolated.call(args, 0 if old else 1)
    report['launcher_required'] = not list(isolated.state.iterdir())
    assert report['launcher_required'] != old
    if not old:
        legacy.write_bytes(original)
        legacy.chmod(0o500)
        assert isolated.call(args)['initialized']

    replay = initial('replay')
    upgrade = replay.args(1, 0, 2)
    assert replay.call(upgrade)['revision'] == 4
    with access_store.open_bound(replay.binding, profile_store.Store) as journal:
        current = journal.head['state']['policy']
        journal.transact(uid(), current['revision'], profile_policy.resume(current, store.stamp()))
    before = observe(replay)
    answer = replay.call(upgrade, 1 if old else 0)
    assert observe(replay) == before
    report['replay_after_progress'] = bool(answer and answer['replayed'] and answer['revision'] == 4)
    assert report['replay_after_progress'] != old
    return report


if __name__ == '__main__':
    exe, path, primary, approved, fallback, second, mode = sys.argv[1:]
    parent = Path(path).resolve()
    assert os.geteuid() != 0 and parent.is_relative_to(ROOT/'.q4t-work')
    assert mode in ('before', 'review')
    os.umask(0o077)
    parent.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=parent) as private:
        result = run(Path(exe).resolve(), Path(private), [(Path(primary), approved),
                     (Path(fallback), second)], mode == 'before')
    print('PASS', mode, result)
    (parent/'result.json').write_text(json.dumps(result, indent=2)+'\n')
