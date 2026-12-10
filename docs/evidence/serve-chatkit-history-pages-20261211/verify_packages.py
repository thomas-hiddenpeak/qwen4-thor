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
    require(sha(HERE / 'light.json') == receipt['light_evidence_sha256'] and
            sha(HERE / 'device.json') == receipt['history_evidence_sha256'], 'business evidence')
    require(set(receipt['programs']) == {'primary', 'fallback'}, 'two programs')
    observed = set()
    for role, kind in [('primary', 'PRIMARY'), ('fallback', 'RETAINED')]:
        row = receipt['programs'][role]
        observed.add((row['binary'], row['protocol'], row['manifest']))
        child = getattr(live, 'CHATKIT_HISTORY_PAGES_' + kind + '_RECORD')
        parent = getattr(live, 'CHATKIT_BROWSER_DEADLINE_' + kind + '_RECORD')
        leaf, pinned, acceptance, previous, _, _ = live.SCOPED_BUSINESS_PREDECESSORS[child]
        require(previous == parent and acceptance == row['accepted_inputs']
                and pinned == row['witness_hashes'], 'pinned lineage')
        require(live.SCOPED_PROFILE_DIGESTS[child] == row['profile_sha256'] and
                live.SCOPED_PROFILE_DIGESTS[parent] == row['retained_profile_sha256'], 'reversible profiles')
        require(row['predecessor_payloads_recovered'] and len(set(row['negative_controls'])) == 38
                and row['clients'] == 13 and row['model_assets'] == 223, 'verified package inputs')
        changed = row['updated_declarations']
        require(set(changed) == {'schemas/openapi.json', 'schemas/application.json',
                                 'capabilities.json', 'configuration.json'}
                and all(c['current'] != c['previous'] for c in changed.values()),
                'standalone and bundled declarations')
        for name, witness in row['witnesses'].items():
            require(ledger.digest(witness) == pinned[name] and witness['engine'] == row['binary']
                    and witness['protocol'] == row['protocol'] and witness['capacity']['mtp_enabled'] ==
                    (name == 'primary') and witness['model_pid'] > 0 and witness['lease_cleanup'],
                    'physical program and capacity')
            customer = witness['customer']
            require(customer['revision'] == 746 and customer['peer_http_status'] == 404
                    and customer['visible_history'] and customer['retained_quality_receipt_sha256']
                    == receipt['light_evidence_sha256'], 'history and retained model failures')
            if name == 'light' and role == 'fallback':
                require(customer['acquisition'] == 'signed_chatkit_real_read_release' and
                        customer['tool_executions'] == 1, 'real release lookup')
            record = dict(format=child, profile=name,
                          identity=dict(binary_sha256=row['binary'], protocol_sha256=row['protocol']),
                          environment=dict(lease_result_sha256=witness['lease_sha256']),
                          business=dict(live=dict(observation=witness, acceptance_sha256=acceptance,
                                                  evidence_sha256={leaf: pinned[name]})))
            require(live.chatkit_history_pages_witness(record) == witness, 'current reader')
    require(len(observed) == 2, 'independent program identities')
    print('Verified four capacity witnesses, both predecessor lineages and paired package declarations.')


if __name__ == '__main__':
    main()
