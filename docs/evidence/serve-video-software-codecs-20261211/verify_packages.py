"""Verify the published capacity witnesses against the production reader."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_recovery import ledger, profile_live_reuse as live


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt = json.loads((HERE / 'packages.json').read_bytes())
    require(sha(HERE / 'cpu.json') == receipt['cpu_sha256'] and
            sha(HERE / 'device.json') == receipt['device_sha256'] and
            sha(HERE / 'build.json') == receipt['build_sha256'], 'business evidence')
    require(set(receipt['programs']) == {'primary', 'fallback'}, 'two programs')
    observed = set()
    device = json.loads((HERE / 'device.json').read_bytes())
    compiled = json.loads((HERE / 'build.json').read_bytes())['programs']
    for role, kind in [('primary', 'PRIMARY'), ('fallback', 'RETAINED')]:
        row = receipt['programs'][role]
        observed.add((row['binary'], row['protocol'], row['manifest']))
        child = getattr(live, 'VIDEO_SOFTWARE_CODECS_' + kind + '_RECORD')
        parent = getattr(live, 'CHATKIT_FEEDBACK_VISIBILITY_' + kind + '_RECORD')
        leaf, pinned, acceptance, previous, _, _ = live.SCOPED_BUSINESS_PREDECESSORS[child]
        require(previous == parent and acceptance == row['accepted_inputs']
                and pinned == row['witness_hashes'], 'pinned lineage')
        require(live.SCOPED_PROFILE_DIGESTS[child] == row['profile_sha256'] and
                live.SCOPED_PROFILE_DIGESTS[parent] == row['retained_profile_sha256'], 'reversible profiles')
        require(row['predecessor_payloads_recovered'] and len(set(row['negative_controls'])) == 48
                and row['clients'] == 13 and row['model_assets'] == 223, 'verified package inputs')
        changed = row['updated_declarations']
        require(set(changed) == {'capabilities.json', 'configuration.json'}
                and all(c['current'] != c['previous'] for c in changed.values()),
                'standalone and bundled declarations')
        restored = row['source_restoration']
        require(sha(HERE / (role+'-source.bundle')) == restored['portable_sha256'] and
                restored['source'] == row['native_source'] and restored['verified_native_source_files'] == 1131 and
                restored['shared_objects'] is False and restored['source_inventory'] == row['source_inventory'],
                'separately restored native tree')
        helper = row['native_helpers']
        require(helper['unchanged_model_tree_inputs'] == helper['parent_files'] == 86 and
                helper['independent_helper_source_differences'] ==
                ([] if role=='primary' else ['src/service/guardian_main.cpp']), 'native helper continuity')
        require(row['binary'] == compiled[role]['binary_sha256'] and
                row['protocol'] == compiled[role]['protocol_sha256'] and
                row['parent'] == device['registered_predecessor'][role], 'source and installed predecessor')
        for name, witness in row['witnesses'].items():
            require(ledger.digest(witness) == pinned[name] and witness['engine'] == row['binary']
                    and witness['protocol'] == row['protocol'] and witness['capacity']['mtp_enabled'] ==
                    (name == 'primary') and witness['model_pid'] > 0 and witness['lease_cleanup'],
                    'physical program and capacity')
            customer = witness['customer']
            require(customer['revision'] == device['registered_predecessor']['revision'] and
                    customer['requests'] == 7 and customer['model_requests'] == 2 and
                    customer['source_format'] == 'native_video_software_codecs' and
                    customer['hevc'] == {'start': 'red', 'end': 'blue'} and
                    customer['av1'] == {'start': 'blue', 'end': 'red'} and
                    customer['terminal'] == 'response.completed' and customer['bad_status'] == 400 and
                    customer['input_count'] > 0 and
                    customer['official_node'] == ('6.34.0' if role == 'primary' else '7.47.0') and
                    witness['ingress_sha256'] == helper['unchanged_gateway'], 'measured video operation')
            record = dict(format=child, profile=name,
                          identity=dict(binary_sha256=row['binary'], protocol_sha256=row['protocol']),
                          environment=dict(lease_result_sha256=witness['lease_sha256']),
                          business=dict(live=dict(observation=witness, acceptance_sha256=acceptance,
                                                  evidence_sha256={leaf: pinned[name]})))
            require(live.video_software_codecs_witness(record) == witness, 'current reader')
    require(len(observed) == 2, 'independent program identities')
    print('Verified four capacity witnesses, both predecessor lineages and paired package declarations.')


if __name__ == '__main__':
    main()
