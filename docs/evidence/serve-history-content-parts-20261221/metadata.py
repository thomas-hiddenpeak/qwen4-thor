"""Check legacy pages with and without visible token scores using each source reader."""
from collections import Counter
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_responses import test_write_client as reader


def check():
    cases = runpy.run_path(str(HERE/'cases.py'))
    pages, expected = [], []
    suite = runpy.run_path(str(cases['LEGACY']/'cases.py'))['fixtures']()
    for row in suite['rows']:
        name = row['name']
        if name.startswith('history/') and row['expected']:
            include = [cases['SCORE'], 'message.input_image.image_url']
            mode, valid = 'retained', True
        elif name.startswith('metadata/') and not name.endswith('/create'):
            _, label, mode = name.split('/')
            assert mode in ('shown','hidden')
            include = [cases['SCORE']] if mode == 'shown' else []
            hidden = mode == 'hidden' and label.startswith(('sample_', 'candidate_'))
            valid = label in ('valid','empty') or hidden
        else:
            continue
        reply = row['reply']
        pages.append(dict(name=name,reply=reply,include=include,mode=mode))
        expected.append(valid)
        get = reader.Mock(return_value=reader.response(reply))
        try:
            value = reader.read_conversation_item_page(reader.client(get=get)[0],'conv_A',include=include)
        except ValueError as err:
            assert 'history' in str(err) and not valid, (name,err)
        else:
            assert valid and json.loads(json.dumps(value,default=float)) == reply, name
        get.assert_called_once()
    actual = subprocess.check_output(['node',HERE/'metadata.mjs'], input=json.dumps(pages).encode(), timeout=20)
    assert json.loads(actual) == expected
    counts = Counter((p['mode'],ok) for p,ok in zip(pages,expected,strict=True))
    assert counts == {('retained',True):60, ('shown', True):2, ('shown',False):24, ('hidden',True):10, ('hidden',False):16}
    print('Python and Node historical pages',dict(counts))


if __name__ == '__main__':
    check()
