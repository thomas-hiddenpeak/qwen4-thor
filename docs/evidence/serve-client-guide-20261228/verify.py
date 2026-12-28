"""Compare a standalone client dump with the four original engine tables."""
import argparse
from collections import defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
INDEX = HERE.parent / 'serve-loss-read-index-20261222'
GUIDE = HERE.parent / 'serve-compute-selectors-20261221' / 'guide.csv'
SOURCES = [INDEX / name for name in ('sdk.csv', 'errors.csv', 'matrix.csv')] + [GUIDE]
PAIRS = {'read_visibility': 'delete_visibility', 'read_status': 'cancel_status',
         'read_activity': 'search_activity'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table(path):
    with path.open(encoding='ascii', newline='') as stream:
        for row in csv.DictReader(stream):
            yield (row['method'], row.get('target', row.get('path')), row['sdk']), row


def check(tools, export):
    require(type(export) is dict and set(export) == {'engine_source', 'publication_revision', 'records'}
            and type(export['publication_revision']) is int and type(export['records']) is list,
            'Unexpected export envelope')
    pins = json.loads((HERE / 'identity.json').read_bytes())
    if tools is not None:
        for name, signature in pins['checkout'].items():
            require(digest(tools / name) == signature, 'Changed client file ' + name)
    for path in SOURCES:
        require(digest(path) == pins['tables'][path.name], 'Changed source ' + path.name)
        if tools is not None and path.name != 'matrix.csv':
            require(digest(tools / 'tools/recovery_index' / path.name) == digest(path),
                    'Changed public table ' + path.name)

    require(export['engine_source'] == pins['engine'] and export['publication_revision'] == 794,
            'Wrong declaration or evidence source')
    sdk, errors, guide = (dict(table(path)) for path in (SOURCES[0], SOURCES[1], GUIDE))
    events = defaultdict(list)
    for key, observation in table(INDEX / 'matrix.csv'):
        require(key in sdk, 'Observation without a matching SDK entry')
        events[key].append(observation)
    require((len(sdk), len(errors), len(guide), len(events)) == (1434, 84, 120, 882),
            'Unexpected index size')

    seen = set()
    reads = observations = beta = 0
    for item in export['records']:
        require(set(item) == {'contract', 'responses_errors', 'first_send', 'read_after_loss',
                              'automatic_retry', 'original_result_confirmed'}, 'Unexpected fields')
        row = item['contract']
        key = row['method'], row['target'], row['sdk']
        require(key not in seen and sdk.get(key) == row, 'Repeated or changed contract')
        seen.add(key)
        require(item['automatic_retry'] is False and item['original_result_confirmed'] is False,
                'Unsafe action or confirmation')
        require(item['responses_errors'] == errors.pop(key, None), 'Wrong error record')
        actual = events.get(key, [])
        require(len(actual) == int(row['observations']), 'Mismatched observation count')
        for field, column in [('sdk_access', 'observed_access'), ('operation', 'operations'),
                              ('source', 'sources'), ('outcome', 'outcomes'), ('evidence', 'evidence')]:
            expected = ' '.join(sorted({event[field] for event in actual}))
            require(row[column] == expected, 'Changed observation field ' + column)
        observations += len(actual)
        if key[1].endswith('?beta=true'):
            beta += len(actual)

        advice = guide.pop(key, None)
        require(item['first_send'] == advice, 'Wrong guide record')
        after = item['read_after_loss']
        if not advice or not advice['get_target']:
            require(after is None, 'Invented a read after loss')
            continue
        get_key = 'GET', advice['get_target'], key[2]
        target = sdk[get_key]
        require(advice['get_history'] == target['historical_http_status_counts']
                and advice['get_access'] == target['sdk_access'], 'Wrong GET contract')
        prefix = PAIRS[advice['next_step']]
        paired = sum(e['operation'] in (prefix + '_sync', prefix + '_async')
                     for e in events[get_key])
        require(paired == int(advice['offline_read_pairs']) and paired > 0,
                'Wrong paired read count')
        require(after == dict(target=target['target'], sdk_access=target['sdk_access'],
                              current_state_only=True, paired_observations=paired,
                              total_get_observations=len(events[get_key]))
                and after['current_state_only'] is True, 'Wrong read boundary')
        reads += paired
    require(seen == sdk.keys() and not errors and not guide, 'Unmatched SDK entry')
    require((observations, beta, reads) == (9150, 2114, 1420), 'Unexpected totals')
    return dict(sdk_rows=len(seen), observations=observations,
                beta_observations=beta, paired_reads=reads)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tools', type=Path, nargs='?', help='trusted tools checkout')
    parser.add_argument('dump', type=Path, nargs='?', help='JSON from tools/recovery.py --dump')
    args = parser.parse_args()
    if (args.tools is None) != (args.dump is None):
        parser.error('Provide both the checkout and its dump, or neither')
    original = gzip.decompress((HERE / 'dump.json.gz').read_bytes())
    if args.dump is not None:
        require(original == args.dump.read_bytes(), 'Public export differs from the retained dump')
    print(json.dumps(check(args.tools, json.loads(original)), sort_keys=True))
