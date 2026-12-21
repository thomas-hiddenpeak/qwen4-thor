"""Reproduce the review cases separately from the call identity matrix."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path.cwd()))
from tools.examples.test_response_project_receipt import ChatReleaseTests, lookup


def trial(stage, variant):
    t = ChatReleaseTests()
    t.setUp()
    try:
        rec = t.client
        raw = rec.wire['tool-first'] = rec.wire['tool-lookup']
        prefix = raw.split('\r\n\r\n')[0]+'\r\n\r\n'
        raw = prefix if variant.endswith('-prefix') else raw
        stream = {
            'tier':raw.replace(',"service_tier":"default"',''),
            'created':raw.replace('"created":1797454467,',''),
            'scores':raw.replace('"logprobs":null','"logprobs":{"content":[],"refusal":null}',1),
        }[variant.split('-')[0]]
        assert stream != raw
        if stage=='interrupted':
            rec.interrupt = 'answer-first'
        try:
            t.job().start(capabilities=rec.caps)
        except ConnectionResetError:
            assert stage=='interrupted'
        rec.interrupt = None
        path = t.root/'received'
        assert len(rec.calls)==2 and (t.root/'final').exists()==(stage=='offline')
        path.rename(t.root/'original')
        events = lookup._ChatEvents(t.root,lookup._load(t.root/'intent'))
        events.create()
        for line in stream.encode().splitlines(keepends=True):
            events(line)
        before = {p:p.read_bytes() for p in t.root.iterdir()}
        try:
            result = t.job().resume(capabilities=rec.caps)['publication_revision']
        except Exception as error:
            result = lookup.release_lookup_error_code(error)
            assert result=='lookup_invalid'
        if stage=='offline' or result=='lookup_invalid':
            assert before=={p:p.read_bytes() for p in t.root.iterdir()}
        t.read.assert_called_once()
        assert all(key==rec.calls[1][1] for name,key in rec.calls[2:])
        return [result,[name for name,key in rec.calls[2:]]]
    finally:
        t.doCleanups()


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    print(json.dumps({stage+'-'+case:trial(stage,case)
                      for stage in ('interrupted','offline')
                      for key in ('created','scores','tier')
                      for case in (key,key+'-prefix')},indent=2))
