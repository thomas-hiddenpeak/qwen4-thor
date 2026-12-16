"""Each message has its own ID. Offsets refer to one output_text part."""
from copy import deepcopy
import json


def cases():
    url = dict(type='url_citation', url='https://q4t.invalid/', title='来源', start_index=1, end_index=2)
    file = dict(type='file_citation', file_id='file_a', filename='a', index=2)
    container = dict(type='container_file_citation', start_index=0, end_index=2,
                     file_id='file_a', filename='a', container_id='box')
    path = dict(type='file_path', file_id='file_a', index=0)
    score = dict(token='中🌱', logprob=-0.3, bytes=list('中🌱'.encode()),
                 top_logprobs=[dict(token='a', logprob=-2.5, bytes=[97])])
    text = dict(type='output_text', text='中🌱', annotations=[url, file, container, path], logprobs=[score])

    def row(name, field='', **changes):
        part = {**deepcopy(text), **changes}
        item = dict(type='message', id='msg_' + name, role='assistant', status='completed',
                    content=[dict(type='output_text', text='preamble', annotations=[]), part])
        return dict(case=name, items=[item], field=field)

    yield row('valid')
    yield row('empty', annotations=[], logprobs=[])
    for name, i, key, value in [
        ('utf16', 0, 'end_index', 3), ('utf8', 0, 'end_index', 7),
        ('url_negative', 0, 'start_index', -1), ('url_fraction', 0, 'start_index', 0.5),
        ('url_zero', 0, 'end_index', 1), ('url_reversed', 0, 'end_index', 0),
        ('file_oversize', 1, 'index', 3), ('file_negative', 1, 'index', -1),
        ('container_oversize', 2, 'end_index', 3), ('path_fraction', 3, 'index', 1.5),
        ('url_relative', 0, 'url', 'local'), ('url_blank', 0, 'url', 'doc:bad value'),
        ('file_id', 1, 'file_id', ''), ('filename', 1, 'filename', ''),
        ('container_id', 2, 'container_id', ''), ('path_id', 3, 'file_id', ''),
    ]:
        refs = deepcopy(text['annotations'])
        refs[i][key] = value
        yield row(name, f'annotations[{i}].{key}', annotations=refs)
    for prefix in ('sample', 'candidate'):
        for label, key, value in [('score', 'logprob', 0.01), ('negative', 'bytes', [-1]),
                                  ('large', 'bytes', [256]), ('fraction', 'bytes', [0.75])]:
            clone = deepcopy(score)
            top = prefix == 'candidate'
            (clone['top_logprobs'][0] if top else clone)[key] = value
            field = 'logprobs[0].' + ('top_logprobs[0].' if top else '')
            yield row(prefix+'_'+label, field + ('bytes[0]' if key == 'bytes' else key), logprobs=[clone])


if __name__ == '__main__':
    for case in cases():
        print(json.dumps(case, ensure_ascii=False, separators=(',', ':')))
