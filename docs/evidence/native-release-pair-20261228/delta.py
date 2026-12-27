from copy import deepcopy

def implementation_change(caps, *, reverse=False):
    result = deepcopy(caps)
    for group, field, old, new in [
        ('uploads', 'md5', 'optional_system_libcrypto_request_local',
         'optional_native_request_local'),
        ('structured_output', 'backend', 'xgrammar', 'q4t_native'),
        ('structured_output','backend_revision',
         'ca1acf28bf35b9ba9092800b69aebc7d4ce1f7a7','q4t-grammar-v1'),
    ]:
        assert result[group][field] == (new if reverse else old)
        result[group][field] = old if reverse else new
    return result
