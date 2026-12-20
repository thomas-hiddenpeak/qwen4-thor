"""Reopen real v1 and v2 application directories using recorded Chat replies."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as current
from tools.examples.test_response_project_receipt import RecordedChat


def load(path):
    spec = importlib.util.spec_from_file_location('legacy', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(folder, module, case):
    client = RecordedChat()
    start = module.ChatReleaseLookup(folder, client.api, **client.options)
    resume = current.ChatReleaseLookup(folder, client.api, **client.options)
    reads = []
    original = current._read_revision

    def read(intent):
        reads.append(intent['version'])
        return original(intent)

    def step(action):
        try:
            return action(capabilities=client.caps)['publication_revision']
        except (current.UnresolvedRead, ConnectionResetError, ValueError) as exc:
            return type(exc).__name__

    with patch.object(module, '_read_revision', read), patch.object(current, '_read_revision', read):
        if case in ('tool-first', 'answer-first'):
            client.interrupt = case
        if case == 'quality':
            raw = json.loads(client.wire['answer-first'])
            assert raw['choices'][0]['message']['content'] == '792'
            raw['choices'][0]['message']['content'] = '793'
            client.wire['answer-first'] = json.dumps(raw)
        states = [step(start.start)]
        files = {p.name: p.read_bytes() for p in folder.iterdir()}
        old_version = current._load(folder/'intent')['version']
        assert old_version in reads or not reads
        if case == 'quality':
            states.append(step(start.resume))
        elif case == 'typed':
            path = folder/'final'
            raw = current._load(path)
            path.unlink()
            current._save(path, dict(raw, answer=dict(raw['answer'], publication_revision=792.0)))
            states += [step(start.resume), step(resume.resume)]
        else:
            states += [step(resume.resume), step(resume.resume)]
        unchanged = all((folder/p).read_bytes() == raw for p, raw in files.items()
                        if p not in ('received', 'answer-history') and not (case == 'typed' and p == 'final'))
        assert unchanged
        for log in ('received', 'answer-history'):
            if log in files:
                assert (folder/log).read_bytes().startswith(files[log])
        assert len(reads) == 1
        assert not any(k == 'tool-lookup' for k, _ in client.calls) or case == 'tool-first'
        return dict(case=case, version=old_version, states=states, reads=len(reads),
                    calls=[name for name, _ in client.calls], retained=unchanged,
                    history=(folder/'answer-history').exists(), final=(folder/'final').exists())


def main(work):
    results = []
    for name in ('v1', 'before', 'current'):
        path = ROOT/'tools/examples/response_project_receipt.py' if name == 'current' else work/(name+'.py')
        module = current if name == 'current' else load(path)
        rows = []
        for case in ('tool-first', 'answer-first', 'final', 'typed', 'quality'):
            with tempfile.TemporaryDirectory(dir=work) as folder:
                rows.append(run(Path(folder)/'operation', module, case))
        results.append(dict(name=name, sha256=sha256(path.read_bytes()).hexdigest(), rows=rows))
    (work/'migration.json').write_text(json.dumps(results, indent=2)+'\n')
    print([(r['name'], [s['states'] for s in r['rows']]) for r in results])


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
