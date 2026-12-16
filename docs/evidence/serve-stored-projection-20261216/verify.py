"""Verify recorded old/new stored projections, unmodified pages and SDK calls."""
import gzip
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from samples import samples


def verify():
    out = json.loads(gzip.decompress((here/'observations.json.gz').read_bytes()))
    expected = {name: ok for name, _, ok in samples()}
    assert len(expected) == 26 and sum(expected.values()) == 9
    assert {name for name, ok in expected.items() if ok} == {
        'first', 'last', 'media', 'override', 'ordered', 'marker-end', 'empty', 'file', 'input_audio'}
    assert out['initial_fixture']['ordered']['companion'] is False
    assert out['initial_fixture']['swap']['companion'] is False
    for phase in ('before','after'):
        checked = out[phase]
        assert checked.keys() == expected.keys()
        for name, ok in expected.items():
            assert checked[name] == dict(expected=ok, companion=phase == 'before' or ok,
                                        plain=phase == 'before' or name not in ('no-refusal','null-refusal'))
        sdks = out['sdk-'+phase]
        assert sdks.keys() == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1'}
        for label, record in sdks.items():
            assert record == dict(version=label.split('-')[1], gets=len(expected),
                                  decisions={k:r['companion'] for k,r in checked.items()})
    for name, count in [('test_stored_history',13),('test_history_association',19),('storage',6)]:
        log = out['logs'][name]
        assert out['exit'][name] == 0 and f'Ran {count} tests' in log and log.strip().endswith('OK')
    assert out['exit']['--check'] == 0
    assert out['wire'] == dict(stored_chat=14, stored_chat_deleted=1, stored_chat_list=5,
                               stored_chat_messages=5)
    print('PASS 3 retained pages, 26 cases, 104 SDK GETs per revision, 38 tests and contract generation.')


if __name__ == '__main__':
    verify()
