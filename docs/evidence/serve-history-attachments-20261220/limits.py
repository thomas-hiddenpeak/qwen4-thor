"""Capture caller-facing indexes before and after guidance/phase adaptation."""
import base64
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture import session


def capture(build, tmp):
    rows = []
    url = 'data:image/png;base64,' + base64.b64encode((build / 'solid-green.png').read_bytes()).decode()
    image = dict(type='input_image', detail='low', image_url=url)
    with session(build / 'after', tmp / 'objects') as call:
        for phase in [None, 'commentary', 'final_answer']:
            for instructions in [None, 'Inspect the last image.']:
                for guidance in [False, True]:
                    for count in [8, 9]:
                        msg = dict(role='assistant', phase=phase, content=[image] * count)
                        request = dict(model='cpu', input=[msg, dict(role='user', content='look')])
                        if instructions:
                            request['instructions'] = instructions
                        if guidance:
                            request['text'] = dict(verbosity='low')
                        for op in ['prepare', 'count']:
                            r = call(op, body=request)
                            rows.append([phase, bool(instructions), guidance, count, op,
                                         r['status'], None if r['status'] == 200 else r['value'].get('param')])
    return dict(probe=hashlib.sha256((build / 'after').read_bytes()).hexdigest(), rows=rows)


if __name__ == '__main__':
    with TemporaryDirectory(dir=sys.argv[2]) as root:
        print(json.dumps(capture(Path(sys.argv[1]).resolve(), Path(root).resolve())))
