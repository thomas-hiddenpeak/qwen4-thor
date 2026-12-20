"""Container requests. Keep the numeric tokens unchanged through validation."""


def create(token, name='scope', file=None):
    text = '{"name":"' + name + '"'
    if file:
        text += ',"file_ids":["' + file + '"]'
    if token:
        text += ',"expires_after":{"anchor":"last_active_at","minutes":' + token + '}'
    return text + '}'


ROUNDED = ['1.00000000000000001', '0.99999999999999999', '2.0000000000000001',
           '199999999999999999e-17', '43200.000000000001']
VALID = ['', '1', '1.0', '2.50e1', '43200']
INVALID = ['1.5', '0', '-1', 'null', 'true', '"20"', '43201', '9007199254740993',
           '153722867280912930', '9223372036854775807']


if __name__ == '__main__':
    for value in ROUNDED + VALID + INVALID:
        print(create(value))
    for value in ['1.00000000000000001', '9007199254740993', '1']:
        print(create(value, file='file_missing'))
