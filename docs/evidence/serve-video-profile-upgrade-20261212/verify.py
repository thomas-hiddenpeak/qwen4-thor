"""Replay the exact public codec declarations and check both Thor transition results."""
import base64
import copy
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import profile_contract, profile_migration
from tools.serve_service import package


def read(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    packs = {label: read(HERE.parent / folder / 'packages.json')['programs'] for label, folder in (
        ('previous', 'serve-chatkit-feedback-visibility-20261211'),
        ('candidate', 'serve-video-software-codecs-20261211'))}
    captures = json.loads(gzip.decompress((HERE/'declarations.json.gz').read_bytes()))
    report = read(HERE/'measured.json')
    reader_sha = hashlib.sha256((ROOT/'tools/serve_recovery/profile_migration.py').read_bytes()).hexdigest()
    host = read(HERE/'device.json')
    require(host['arch'] == 'aarch64' and 'Thor' in host['model'] and report['state'] == 'STOPPED'
            and report['model_starts'] == 0 and report['revision'] == 760, 'Thor fixture identity')
    require(set(report['roles']) == set(captures) == {'primary','fallback'}, 'Both received packages')
    for role, observed in report['roles'].items():
        original, fixed = observed['original'], observed['corrected']
        for label in ('previous','candidate'):
            require(fixed[label] == original[label] == packs[label][role]['manifest'], 'Package binding')
        require(packs['candidate'][role]['parent'] == original['previous'], 'Paired ancestor')
        require(original['old_refusal'] and original['migration_reader'] != fixed['migration_reader']
                and fixed['migration_reader'] == reader_sha, 'Changed manager identity')
        require(re.fullmatch(r'[a-f0-9]{64}',fixed['explicit']) and fixed['permit_format'] == profile_migration.VOICE_FORMAT
                and all(fixed[key] is True for key in ('reverse_refused','implicit_refused','automatic_refused')),
                'Actual authorized direction and mode')
        contract = {}
        for label, encoded in captures[role].items():
            raw = base64.b64decode(encoded, validate=True)
            require(hashlib.sha256(raw).hexdigest() == packs[label][role]['witnesses']['primary']['capabilities_sha256'],
                    'Actual HTTPS capability declaration')
            value = profile_contract.capabilities(json.loads(raw), True)
            del value['protocol_source_sha256']
            contract[label] = profile_migration.semantic_capabilities(value)
        old, new = contract['previous'], contract['candidate']
        reconstructed = copy.deepcopy(old)
        video = reconstructed['file_inputs']['native_video']
        video['codecs'] += ['hevc','av1']
        video['containers'] += ['mov']
        require(package.same_json(reconstructed,new), 'Unrelated qualified field changed')
        require(profile_migration.explicit_extension(old,new) and not profile_migration.explicit_extension(new,old),
                'Retained and candidate wire declarations')
        for field, value in (('codecs',video['codecs']+['unknown']), ('core_readiness_dependency',True)):
            bad = copy.deepcopy(new)
            bad['file_inputs']['native_video'][field] = value
            require(not profile_migration.explicit_extension(old,bad), 'Unqualified change accepted')
    print('Verified both registered parents, two qualified candidates and all stopped-upgrade decisions.')


if __name__ == '__main__':
    main()
