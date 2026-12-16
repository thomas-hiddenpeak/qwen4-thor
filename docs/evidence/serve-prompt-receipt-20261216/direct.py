"""Compare old and new standalone tool release decisions. Never execute the selected calls."""
from copy import deepcopy
import json
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[1])
import stream_client as reader


def rows(folder):
    frames = [json.loads(line[5:]) for line in (folder/'background-tool.wire').read_bytes().splitlines()
              if line.startswith(b'data:')]
    source = json.loads((folder/'background-tool.request.json').read_bytes())['request']
    for case in ('valid','different_id','different_version','no_version','missing','variables'):
        values = deepcopy(frames)
        snapshot = values[-1]['response']
        if case=='different_id':
            snapshot['prompt']['id'] = 'prompt_other'
        if case=='different_version':
            snapshot['prompt']['version'] = '2'
        if case=='no_version':
            del snapshot['prompt']['version']
        if case=='missing':
            del snapshot['prompt']
        if case=='variables':
            snapshot['prompt']['variables'] = {'k':'other'}
        yield case, values, source


if __name__=='__main__':
    out = {}
    for case,frames,source in rows(Path(sys.argv[2])):
        pinned = dict(source,prompt=dict(source['prompt'],version='1'))
        result = {}
        for mode in ('direct','stream','lookup'):
            try:
                if mode=='direct':
                    reply = frames[-1]['response']
                elif mode=='lookup':
                    reply = reader.read_response_terminal(frames[:-1],request=source,
                        retrieve_stored=lambda key:frames[-1]['response'])
                else:
                    reply = reader.read_response_terminal(frames,request=source)
                selected = reader.response_client_calls(reply,request=pinned if mode=='direct' else source)
                result[mode] = [x['name'] for x in selected]
            except reader.ResponseStreamProtocolError as err:
                assert 'prompt' in str(err)
                result[mode] = 'rejected'
        out[case] = result
    print(json.dumps(out))
