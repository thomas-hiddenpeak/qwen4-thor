"""Verify caller-visible classifications, unchanged request sequences and SDK results."""
import gzip
import itertools
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
assert __debug__
before, after = [json.loads((HERE/name).read_bytes()) for name in ('before.json', 'after.json')]
cases = itertools.product(('chat', 'responses'), ('sync', 'async'), ('refused', 'mismatch', 'invalid'))
for (kind, mode, fault), old, new in zip(cases, before, after, strict=True):
    assert (old['kind'], old['mode'], old['fault']) == (new['kind'], new['mode'], new['fault']) == (kind, mode, fault)
    assert old['code'] is None and new['code'] == 'lookup_'+fault
    assert 'private-example' not in new['message']
    assert old['requests'] == new['requests'] == (['tool-first', 'answer-first'] if kind == 'chat'
                                                   else ['call-create', 'answer-create', 'answer-get'])
    if kind == 'chat' and mode == 'async':
        assert old['message'] == 'invalid release lookup or receipt'
    if kind == 'responses' and fault != 'invalid':
        assert old['message'] == 'answer does not match the pinned publication'

logs = json.loads(gzip.decompress((HERE/'contracts.json.gz').read_bytes()))
assert len(logs) == 6
for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
    item = logs['python-'+version]
    assert item['chat'].count('\nOK\n') == 2 and 'Ran 6 tests' in item['chat'] and 'Ran 2 tests' in item['chat']
    assert 'test_in_band_service_error_is_not_a_refusal' in item['chat']
    assert 'test_chat_failure_codes_keep_the_first_answer' in item['chat']
    session, remote = item['responses']
    assert session['version'] == remote['version'] == version
    for (mode, beta), row in zip(itertools.product((False, True), repeat=2), remote['cases'], strict=True):
        assert row == dict(asynchronous=mode, beta=beta, fault='remote', methods=['POST', 'POST'],
                           outcomes=['lookup_remote'], reads=1)
    cases = itertools.product((False, True), (False, True), ('http', 'pending', 'refused', 'mismatch', 'invalid'))
    for (mode, beta, fault), row in zip(cases, session['cases'], strict=True):
        assert row['asynchronous'] is mode and row['beta'] is beta and row['fault'] == fault
        short = fault in ('http', 'pending')
        assert row['outcomes'] == ([fault] if short else ['lookup_invalid', 'lookup_'+fault])
        assert row['methods'] == (['POST'] if short else ['POST', 'POST', 'GET'])
        assert row['reads'] == int(not short)
for version in ('6.34.0', '7.47.0'):
    general, status, remote = logs['node-'+version]
    for output, passed in ((general, 15), (status, 1), (remote, 1)):
        assert f'# pass {passed}\n# fail 0\n# cancelled 0\n# skipped 0' in output
        assert len(re.findall('^ok [0-9]+ - ', output, re.M)) == passed
    assert 'Chat lookup errors retain decisions' in general
    assert general.count(' - Responses lookup errors after an interrupted answer, beta=') == 2
    assert 'SDK status errors retain their original code' in status
    assert 'In-band errors cannot supply a local lookup code' in remote
review = json.loads(gzip.decompress((HERE/'review.json.gz').read_bytes()))
assert review['intent-before.log'].count("None != 'lookup_invalid'") == 2
assert "TypeError: Cannot read properties of null (reading 'getReader')" in review['empty-before.tap']
assert review['intent-after.log'].endswith('OK\n') and '# pass 1\n# fail 0' in review['empty-after.tap']
for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
    text = review['fix-python-'+version+'.log']
    assert 'Ran 2 tests' in text and text.endswith('OK\n')
for version in ('6.34.0', '7.47.0'):
    text = review['fix-node-'+version+'.tap']
    assert 'Damaged intent and empty 200 or 204' in text
    assert '# pass 4\n# fail 0\n# cancelled 0\n# skipped 0' in text
print('Release lookup errors: 12 pairs, 96 Responses cases, 32 Python and 34 Node runs, review controls passed')
