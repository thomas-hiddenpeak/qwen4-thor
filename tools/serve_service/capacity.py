"""Explicit managed capacity, shared by preparation, execution and observation."""
from tools.serve_service.package import PROFILE, require, same_json

NAME = 'text-managed-capacity-v1'
NATIVE_NAME = 'native-managed-capacity-v2'
BOUNDS = dict(max_seq=(1, 8192), max_len=(1, 2**31-1),
    max_prefill=(1, 8192), max_tokens=(1, 2**31-1), mtp_k=(1, 16),
    max_inflight_requests=(1, 4096), max_queued_requests=(0, 4096),
    min_available_memory_mib=(0, 1048576),
    memory_recovery_margin_mib=(1, 1048576),
    startup_memory_headroom_mib=(0, 1048576),
    request_deadline_ms=(1000, 10800000))


def validate(value):
    native = type(value) is dict and value.get('name') == NATIVE_NAME
    fields = {'name', 'host', 'mtp_enabled', *BOUNDS}
    if native:
        fields.add('allow_media')
    require(type(value) is dict and fields <= value.keys() <=
            fields | {'cuda_allocation_limit_mib', 'cuda_async_pool_limit_mib', 'require_cuda_mps', 'owned_cuda_mps_limit_mib',
                      'owned_cuda_mps_next_client_limit_mib'}, 'invalid managed capacity fields')
    require(value['name'] in (NAME, NATIVE_NAME) and value['host'] == '127.0.0.1',
            'invalid managed capacity identity')
    require(type(value['mtp_enabled']) is bool, 'MTP switch must be boolean')
    if 'owned_cuda_mps_limit_mib' in value:
        limit = value['owned_cuda_mps_limit_mib']
        require(type(limit) is int and 1 <= limit <= 1048576 and
                value.get('require_cuda_mps') is True, 'invalid private CUDA MPS limit or requirement')
    if 'owned_cuda_mps_next_client_limit_mib' in value:
        later = value['owned_cuda_mps_next_client_limit_mib']
        require(type(later) is int and 1 <= later <= value.get('owned_cuda_mps_limit_mib', 0),
                'invalid later CUDA MPS client memory limit')
    if 'require_cuda_mps' in value:
        require(type(value['require_cuda_mps']) is bool, 'require_cuda_mps must be boolean')
    if native:
        require(type(value['allow_media']) is bool, 'media switch must be boolean')
        require(not value['allow_media'] or value['max_seq'] == 1,
                'managed media requires one execution slot')
    for key, (low, high) in BOUNDS.items():
        require(type(value[key]) is int and low <= value[key] <= high,
                'invalid managed capacity: '+key)
    if 'cuda_allocation_limit_mib' in value:
        limit = value['cuda_allocation_limit_mib']
        require(limit == 'auto' or (type(limit) is int and 0 <= limit <= 1048576),
                'invalid managed capacity: cuda_allocation_limit_mib')
    if 'cuda_async_pool_limit_mib' in value:
        limit = value['cuda_async_pool_limit_mib']
        require(type(limit) is int and 0 <= limit <= 1048576,
                'invalid managed capacity: cuda_async_pool_limit_mib')
    require(value['max_seq'] <= value['max_prefill'],
            'max-seq exceeds effective max-prefill forward rows')
    require(value['max_queued_requests'] <= value['max_inflight_requests'],
            'max-queued-requests exceeds max-inflight-requests')
    return dict(value)


def normalize(value):
    """Versioned user input; omissions inherit the documented managed defaults.

    Context/prefill/admission are explicit positive capacities. This contract
    requests exact effective capacities; a startup budget clipping a request
    cannot silently pass the readiness identity check.
    """
    native = type(value) is dict and value.get('version') == 2
    require(type(value) is dict and value.get('version') in (1, 2) and
        type(value.get('version')) is int and
        value.keys() <= {'version', 'mtp_enabled', 'cuda_allocation_limit_mib',
                         'cuda_async_pool_limit_mib', 'require_cuda_mps', 'owned_cuda_mps_limit_mib',
                         'owned_cuda_mps_next_client_limit_mib', *BOUNDS} |
            ({'allow_media'} if native else set()),
        'invalid capacity configuration')
    defaults = dict(PROFILE, name=NAME, mtp_enabled=True,
                    request_deadline_ms=1200000)
    if 'owned_cuda_mps_limit_mib' in value:
        defaults['require_cuda_mps'] = True
    if native:
        defaults.update(name=NATIVE_NAME, allow_media=False)
    return validate(defaults | {k: v for k, v in value.items() if k != 'version'})


def check_clients(profile, clients):
    from tools.serve_gateway import client_policy
    client_policy.validate(clients)
    require(not clients.get('fair_queue', False) or (
        profile['max_queued_requests'] >= len(clients['clients']) and
        sum(c['max_inflight'] for c in clients['clients']) <=
            profile['max_inflight_requests']),
        'client fairness exceeds global capacity')


def observation(profile, observed):
    """Additional fields were not part of historical supervision contracts."""
    validate(profile)
    expected = dict(default_output_tokens=profile['max_tokens'],
        request_deadline_ms=profile['request_deadline_ms'],
        mtp_k=profile['mtp_k'] if profile['mtp_enabled'] else None,
        startup_memory_headroom_mib=profile['startup_memory_headroom_mib'])
    if 'allow_media' in profile:
        expected['media_enabled'] = profile['allow_media']
    if 'cuda_allocation_limit_mib' in profile or 'cuda_allocation_limit_mib' in observed:
        expected['cuda_allocation_limit_mib'] = profile.get('cuda_allocation_limit_mib', 'auto')
    if 'cuda_async_pool_limit_mib' in profile or 'cuda_async_pool_limit_mib' in observed:
        expected['cuda_async_pool_limit_mib'] = profile.get('cuda_async_pool_limit_mib', 0)
    for key in ('owned_cuda_mps_limit_mib', 'owned_cuda_mps_next_client_limit_mib'):
        require((key in observed) == (key in profile) and same_json(observed.get(key), profile.get(key)),
                'effective private CUDA MPS memory limit differs')
    require(observed.get('require_cuda_mps', False) is profile.get('require_cuda_mps', False),
            'effective CUDA MPS startup requirement differs')
    require(all(k in observed and same_json(observed[k], v)
                for k, v in expected.items()), 'effective capacity differs')
