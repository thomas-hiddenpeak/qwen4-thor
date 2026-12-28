"""Change only submitted histories while retaining the archived service wire."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = runpy.run_path(str(HERE.parent/'serve-response-cache-20261228'/'cases.py'))
VERSIONS = SOURCE['VERSIONS']


def parts():
    image = dict(type='input_image', detail='low', file_id='file_123')
    file = dict(type='input_file', file_id='file_A')
    text = dict(type='input_text', text='record')
    # Validity is defined by the function input union and the stricter
    # ordinary message and custom result union, respectively.
    return [
        ('text', text, True, True),
        ('text-null', dict(text, prompt_cache_breakpoint=None), True, False),
        ('file', file, True, True),
        ('file-url-null', dict(file, file_url=None), True, False),
        ('file-name-null', dict(file, filename=None), True, False),
        ('file-data-null', dict(file, file_data=None), True, False),
        ('file-mask', dict(file, file_id=None), False, False),
        ('file-both', dict(file, file_data='YQ=='), False, False),
        ('file-ref-null', dict(type='input_file', file_id=None, file_data='YQ=='), True, True),
        ('file-detail-null', dict(file, detail=None), False, False),
        ('image', dict(type='input_image', file_id='file_123'), True, False),
        ('image-detail-null', dict(image, detail=None), False, False),
        ('image-detail', image, True, True),
        ('image-url-null', dict(image, image_url=None), True, True),
        ('image-file-null', dict(image, file_id=None, image_url='https://example.org/p'), True, True),
        ('image-both', dict(image, image_url='AQ=='), False, False),
        ('image-mask', dict(image, file_id=None, image_url=None), False, False),
        ('image-cache-null', dict(image, prompt_cache_breakpoint=None), True, False),
        ('image-cache', dict(image, prompt_cache_breakpoint=dict(mode='explicit', ttl='30m')), True, True),
    ]


def cases():
    stock = SOURCE['cases']()
    rows = {}
    for name, part, function, strict in parts():
        for kind in ('message', 'function_call', 'custom_tool_call', 'program'):
            # Cover each form in JSON and sample both accepted and invalid
            # histories on streaming, resume, lost EOF and keyed recovery.
            routes = ('get',)
            if name in ('file-name-null', 'file-both', 'image', 'image-mask', 'image-url-null'):
                routes += ('direct', 'resume', 'eof', 'key-json', 'key-stream')
            for route in routes:
                for lane in ('ordinary', 'beta'):
                    family = 'query/structured' if kind == 'program' else 'function/native'
                    row = deepcopy(stock['/'.join((family, 'omitted', route, lane))])
                    request = row['body']
                    if kind == 'program':
                        result, = request['input']
                        result['output'] = [part, dict(type='input_text', text=result['output'])]
                    elif kind == 'message':
                        request['input'] = [dict(role='user', content=[
                            part, dict(type='input_text', text=request['input'])])]
                    else:
                        call = dict(type=kind, id='call_old', call_id='old', name='lookup')
                        call['arguments' if kind == 'function_call' else 'input'] = ('{}' if kind == 'function_call' else 'q')
                        result = dict(type=kind+'_output', call_id='old', output=[part])
                        request['input'] = [call, result, dict(role='user', content=request['input'])]
                    row['valid'] = function if kind in ('function_call','program') else strict
                    row['legacy_valid'] = kind != 'message' or strict
                    rows['/'.join((family, kind, name, route, lane))] = row
    return rows
