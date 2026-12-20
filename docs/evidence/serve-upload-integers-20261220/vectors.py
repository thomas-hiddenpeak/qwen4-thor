"""Send the original numeric spelling, without a round trip through binary64."""


def body(size, ttl):
    return ('{"filename":"data.txt","purpose":"user_data","mime_type":"text/plain",'
            '"bytes":' + size + ',"expires_after":{"anchor":"created_at","seconds":' + ttl + '}}')


def vectors():
    for field, values in (
        ('bytes', ['3.00000000000000001', '2.99999999999999999', '300000000000000001e-17',
                   '8589934592.0000001']),
        ('expires_after', ['3599.9999999999999', '3600.0000000000001',
                           '36000000000000001e-13', '2592000.0000000001'])):
        for token in values:
            raw = body(token, '3600') if field == 'bytes' else body('3', token)
            yield raw, '400 invalid_request ' + field
    for size, ttl in [('0', '3600'), ('3.0', '3.6e3'), ('30e-1', '2592000.0'),
                      ('8589934592.0', '3600')]:
        yield body(size, ttl), '200 pending ' + str({'3.0': 3, '30e-1': 3, '8589934592.0': 8589934592, '0': 0}[size])
    for size, ttl, reason in [('3.1', '3600', '400 invalid_request bytes'),
                              ('3', '3599', '400 invalid_request expires_after'),
                              ('3', '2592001', '400 invalid_request expires_after'),
                              ('8589934593', '3600', '413 upload_too_large ')]:
        yield body(size, ttl), reason


if __name__ == '__main__':
    for raw, _ in vectors():
        print(raw)
