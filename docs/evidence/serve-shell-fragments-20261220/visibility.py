"""Read the same interpreter recording with and without an explicit outputs projection."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
reader = Path(sys.argv[1]) / 'tools/serve_responses/stream_client.py'
assert sha256(reader.read_bytes()).hexdigest() == json.loads((HERE / 'readback.json').read_bytes())[
    'files']['tools/serve_responses/stream_client.py']
sys.path.insert(0, str(reader.resolve().parent))
import stream_client

with tarfile.open(HERE.parent / 'serve-responses-interpreter-visibility-20261209/responses.tar.gz') as archive:
    def load(name):
        return archive.extractfile('primary/default-' + name).read().decode()

    request = json.loads(load('create.request.json'))
    for projection in ('default', 'included'):
        selection = [] if projection == 'default' else ['code_interpreter_call.outputs']
        frames = [json.loads(s[6:]) for s in load('replay-' + projection + '.wire').splitlines()
                  if s.startswith('data: ')]
        saved = json.loads(load('get-' + projection + '.wire'))
        assert frames[-1]['response']['output'] == saved['output']
        assert bool(saved['output'][0]['outputs']) == bool(selection)
        for status in ('completed', 'failed', 'incomplete', 'cancelled'):
            end = deepcopy(saved)
            body = dict(request)
            if status == 'cancelled':
                body['background'] = end['background'] = True
            if status != 'completed':
                end.update(status=status, completed_at=None,
                           error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                           incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
            for cut in (5, 6, 7, 9):
                for bad in (False, True):
                    prefix = deepcopy(frames[:cut])
                    if status == 'cancelled':
                        for event in prefix:
                            if 'response' in event:
                                event['response']['background'] = True
                    if bad:
                        prefix[4]['delta'] = 'changed input'
                    cursor = stream_client.ResponseStreamCursor(end['id'])
                    reads = []

                    def lookup(rid):
                        reads.append(rid)
                        return end

                    try:
                        terminal = stream_client.read_response_terminal(
                            prefix, request=body, cursor=cursor,
                            retrieval_include=selection, retrieve_stored=lookup)
                    except stream_client.ResponseStreamProtocolError:
                        assert bad
                    else:
                        assert not bad and terminal is end
                    assert reads == [end['id']] and not cursor.terminal and cursor.sequence_number == 1
        print(projection, '32 checks')
