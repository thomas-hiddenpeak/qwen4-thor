"""Bounded qualification I/O; ordinary service metadata keeps its 2 MiB limit."""
import hashlib
import json
import os
from pathlib import Path
import stat

from tools.serve_recovery import ledger, profile_live_reuse
from tools.serve_service import package

MAX_BYTES = 8 << 20
LEGACY_BYTES = 2 << 20
_UNPINNED = object()


def shape(value, size):
    ledger.require(size <= MAX_BYTES, 'profile evidence size limit')
    if size <= LEGACY_BYTES:
        return
    ledger.require(type(value) is dict and type(value.get('reused_business')) is dict,
                   'only explicit reviewed source records have the larger evidence bound')
    record = value.get('format')
    source = value['reused_business'].get('format')
    older = {
        'q4t-profile-business-v18': ('q4t-prompt-profile-source-reuse-v1',
            'q4t-prompt-refusal-source-reuse-v1', 'q4t-prompt-refusal-source-assembly-v1'),
        'q4t-profile-business-v19': ('q4t-speech-source-reuse-v1', 'q4t-speech-cancellation-source-reuse-v1'),
        'q4t-profile-business-v20': ('q4t-duplex-source-reuse-v1', 'q4t-duplex-composed-source-reuse-v1'),
        'q4t-profile-business-v21': ('q4t-mcp-profile-source-reuse-v1',),
        'q4t-profile-business-v22': ('q4t-tracing-profile-source-reuse-v1',),
        profile_live_reuse.AGENT_RECORD_FORMAT: (profile_live_reuse.AGENT_REFRESH,),
    }
    ledger.require(isinstance(record, str) and isinstance(source, str) and
                   (profile_live_reuse.REUSE_FORMAT.get(record) == source
                    or source in older.get(record, ())),
                   'only explicit reviewed source records have the larger evidence bound')


def _read_bytes(path):
    package.regular(path)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        package.require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), 'regular file required')
        raw = stream.read(MAX_BYTES + 1)
    ledger.require(len(raw) <= MAX_BYTES, 'profile evidence size limit')
    return raw


def _decode(raw):
    def unique(pairs):
        result = {}
        for key, item in pairs:
            ledger.require(key not in result, 'duplicate profile evidence key')
            result[key] = item
        return result

    value = json.loads(raw, object_pairs_hook=unique,
        parse_constant=lambda _: ledger.require(False, 'non-finite profile evidence'))
    shape(value, len(raw))
    return value


def read(path):
    return _decode(_read_bytes(path))


def read_with_digest(path, *, expected_sha256=_UNPINNED):
    """Return the parsed evidence and SHA-256 of the same bounded file read."""
    raw = _read_bytes(path)
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not _UNPINNED:
        ledger.require(digest == expected_sha256, 'migration qualification file changed')
    return _decode(raw), digest


def save(path, value):
    path = Path(path)
    raw = ledger.canonical(value) + b'\n'
    shape(value, len(raw))
    temporary = path.with_name(path.name + '.new')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)
    ledger.require(read(path) == value, 'profile evidence did not round trip')


def accepted_source(plan_path, manifest, primary, payload):
    """Bind managed actors to verified original or reviewed profile records."""
    from tools.serve_recovery import model_content, profile_evidence
    plan_path = Path(plan_path)
    registry_path = plan_path.parent / 'qualified/registry.json'
    accepted = package.read(plan_path.parent / 'acceptance.json')
    registry = model_content.read_bound(registry_path, accepted.get('registry_sha256'),
                                        'managed profile acceptance or registry')
    formats = {
        'ACCEPT_PRIMARY_LIGHT_QUALIFICATION': None,
        'ACCEPT_TARGETED_REFUSAL_PRIMARY_LIGHT': 'q4t-prompt-refusal-source-reuse-v1',
        'ACCEPT_REVIEWED_REFUSAL_PRIMARY_LIGHT': 'q4t-prompt-refusal-source-assembly-v1',
        'ACCEPT_SPEECH_PRIMARY_LIGHT': 'q4t-speech-source-reuse-v1',
        'ACCEPT_SPEECH_CANCELLATION_PRIMARY_LIGHT': 'q4t-speech-cancellation-source-reuse-v1',
        'ACCEPT_DUPLEX_PRIMARY_LIGHT': 'q4t-duplex-source-reuse-v1',
        'ACCEPT_COMPOSED_DUPLEX_PRIMARY_LIGHT': 'q4t-duplex-composed-source-reuse-v1',
        'ACCEPT_MCP_PRIMARY_LIGHT': 'q4t-mcp-profile-source-reuse-v1',
        'ACCEPT_AGENT_RECOVERY_PRIMARY_LIGHT': 'q4t-agent-profile-requalification-v1',
        'ACCEPT_TRACING_PRIMARY_LIGHT': 'q4t-tracing-profile-source-reuse-v1',
        **{label: profile_live_reuse.REUSE_FORMAT[record]
           for record, label in profile_live_reuse.ACCEPTANCE_LABELS.items()},
    }
    status = accepted.get('status')
    ledger.require(status in formats and package.same_json(registry, manifest['recovery_profiles']),
        'managed profile acceptance or registry identity differs')
    records = {}
    for name in ('primary', 'light'):
        path = plan_path.parent / 'qualified' / (name + '.json')
        value, digest = read_with_digest(path)
        profile_evidence.validate(value, registry, name, digest)
        expected = formats[status]
        # The original v24 publisher used the v23 label. Only the exact two
        # registered records have this historical interpretation.
        if status == 'ACCEPT_LIVE_PRIMARY_LIGHT' and value.get('format') == 'q4t-profile-business-v24':
            ledger.require(digest == profile_live_reuse.BETA_REVIEWED.get(name),
                           'unrecognized historical Beta qualification')
            expected = profile_live_reuse.BETA_FORMAT
        ledger.require(('reused_business' not in value if expected is None else
                        value.get('reused_business', {}).get('format') == expected),
            'managed acceptance does not describe the retained evidence format')
        records[name] = value
    ledger.require(package.same_json(records['primary'], primary) and
        package.same_json(records['light'], read(Path(payload) / 'profile-light.json')),
        'managed payload differs from accepted profile records')
    return package.read(plan_path)
