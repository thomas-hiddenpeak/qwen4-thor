"""Check pending and complete receipts against the two historical writers."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedChat, lookup


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def chat(writer, reader, done, structured):
    api = RecordedChat()
    if structured:
        api.structured()
    if not done:
        api.interrupt = 'answer-first'
    with TemporaryDirectory(dir=ROOT / '.q4t-work') as tmp:
        root = Path(tmp) / 'operation'

        def client(version):
            return version.ChatReleaseLookup(root, api.api, **api.options, structured=structured)

        try:
            proof = client(writer).start(capabilities=api.caps)
            assert done and proof['publication_revision'] == 792
        except ConnectionResetError:
            assert not done
        assert [k for k, _ in api.calls] == ['tool-first', 'answer-first']
        saved = {p.name: p.read_bytes() for p in root.iterdir()}
        assert ('final' in saved) == done
        try:
            proof = client(reader).resume(capabilities=None if done else api.caps)
            assert proof['publication_revision'] == 792
            assert proof == client(reader).resume(capabilities=None)
            assert proof == client(writer).resume(capabilities=None)
            result = 'ok'
        except reader.UnresolvedRead as exc:
            result = str(exc)
        sends = [k for k, _ in api.calls[2:]]
        assert sends == ([] if done or result != 'ok' else ['answer-lookup'])
        current = {p.name: p.read_bytes() for p in root.iterdir()}
        if done or result != 'ok':
            assert saved == current
        else:
            assert set(current) == set(saved) | {'answer-tip', 'final'}
            assert current['answer-history'].startswith(saved.pop('answer-history'))
            assert all(current[k] == v for k, v in saved.items())
        return dict(done=done, structured=structured, sends=sends, result=result)


def verify(old, previous):
    v4 = load('older_lookup', old)
    v5 = load('previous_lookup', previous)
    versions = load('versions', ROOT / 'docs/evidence/serve-project-restore-ledger-20261222/compat.py')
    assert (v4._RESPONSES_FORMAT, v5._RESPONSES_FORMAT, lookup._RESPONSES_FORMAT) == tuple(
        f'responses-release-v{i}' for i in (4, 5, 6))
    return dict(writers=[sha256(p.read_bytes()).hexdigest() for p in (old, previous)],
                responses=[versions.exercise(v, reverse, done)
                           for v in (v4, v5) for reverse in (False, True) for done in (False, True)],
                chat={label: [chat(writer, reader, done, structured)
                              for done in (False, True) for structured in (False, True)]
                      for label, writer, reader in [('old-baseline', v4, v5), ('old-new', v4, lookup),
                                                    ('baseline-new', v5, lookup), ('new-baseline', lookup, v5)]})


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    print(json.dumps(verify(*map(Path, sys.argv[1:])), indent=2))
