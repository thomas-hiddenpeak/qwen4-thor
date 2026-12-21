"""Cross-check in-flight and completed v4 records against the v5 reader."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


def older(path):
    spec = importlib.util.spec_from_file_location('previous_lookup', path)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    assert previous._RESPONSES_FORMAT == 'responses-release-v4'
    return previous


def exercise(previous, reverse, completed):
    writer, reader = (lookup, previous) if reverse else (previous, lookup)
    api = RecordedResponses()
    if not completed:
        api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
    with TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp:
        op = Path(tmp)/'operation'
        original = writer.ResponsesReleaseLookup(op, api, **api.options)
        revised = reader.ResponsesReleaseLookup(op, api, **api.options)
        try:
            proof = original.start(capabilities=api.caps)
            assert completed and proof['publication_revision'] == 792
        except lookup.responses.ResponseStreamError:
            assert not completed
        intent = lookup._load(op/'intent')
        assert intent['version'] == writer._RESPONSES_FORMAT
        saved = {p.name: p.read_bytes() for p in op.iterdir()}
        assert ('final' in saved) == completed and 'answer-tip' in saved
        assert [r[0] for r in api.requests] == ['call-create', 'answer-create']
        try:
            proof = revised.resume(capabilities=api.caps)
            assert not reverse and proof['publication_revision'] == 792
            assert revised.resume(capabilities=None) == proof
        except ValueError as exc:
            assert reverse and 'unexpected Responses operation' in str(exc)
        names = {p.name for p in op.iterdir()}
        assert names == (set(saved) if reverse else set(saved) | {'final'})
        assert all((op/name).read_bytes() == data for name, data in saved.items())
        sends = [r[0] for r in api.requests[2:]]
        assert sends == ([] if reverse or completed else ['answer-get'])
        if reverse and not completed:
            assert original.resume(capabilities=api.caps)['publication_revision'] == 792
        return dict(writer=intent['version'], completed=completed, accepted=not reverse,
                    original_records_unchanged=True, sends=sends)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    path = Path(sys.argv[1])
    previous = older(path)
    print(json.dumps(dict(previous_sha256=sha256(path.read_bytes()).hexdigest(),
                          cases=[exercise(previous, reverse, completed)
                                 for reverse in (False, True) for completed in (False, True)]), indent=2))
