"""Check release inputs, sealed schemas and directed read-only task transitions."""
import argparse
from difflib import SequenceMatcher
import hashlib
import json
import re
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import profile_contract, profile_record
from tools.serve_service import package

SCHEMAS = {
    **package.BUNDLED_SCHEMAS,
    'message': 'serve-message-profile-v3.schema.json',
    'openapi': 'serve-openapi-bundle-v1.json',
    'reasoning': 'serve-reasoning-v1.schema.json',
    'stop': 'serve-stop-v1.schema.json',
    'thinking': 'serve-thinking-v1.schema.json',
}


def checked(path, digest):
    if package.sha(path) != digest:
        raise ValueError(f'File differs from its recorded digest: {path}')
    return path


def task_bindings(packages, *, source_maps=None, native_commits=None):
    """Read each primary model and protocol from the pinned engine, not a role label."""
    from tools.project_tasks import protocol

    if set(packages) != {'primary', 'fallback'}:
        raise ValueError('Expected primary and fallback package records')
    result = {}
    for role, row in packages.items():
        if row['role'] != role:
            raise ValueError('Incorrect package role')
        bundle = Path(row['package']).resolve(strict=True)

        def member(name, pin):
            path = bundle / name
            if path != path.resolve(strict=True):
                raise ValueError(f'Unexpected link in task package: {name}')
            package.regular(path)
            return checked(path, pin)

        service = package.read(member('manifest.json', row['manifest_sha256']))
        core = package.read(member('engine/manifest.json', service['engine_manifest_sha256']))
        release = package.read(member('engine/q4t.release.json', core['files']['q4t.release.json']))
        member('engine/q4t', row['binary'])
        if native_commits is not None:
            commit = release.get('native_source_commit')
            if not isinstance(commit, str) or commit != row.get('native_source'):
                raise ValueError(f'Native source differs from sealed {role}')
            native_commits[role] = commit
        chat = release['chat_protocol']
        template = chat['template']['reference_sha256']
        code = core['protocol_sha256']
        if (not protocol.checksum(code) or not protocol.checksum(template) or
                not isinstance(chat['model'], str) or not chat['model'] or
                core['files']['q4t'] != row['binary'] or
                not (chat['protocol_source_sha256'] == chat['protocol_sha256'] == row['protocol'] == code)):
            raise ValueError('Inconsistent task protocol identity')
        result[role] = dict(model=chat['model'], template_sha256=template, protocol_sha256=code)
        if source_maps is not None:
            shell = core.get('hosted_shell') or {}
            if shell.get('engine_sha256') != row['binary']:
                raise ValueError('Missing engine-bound protocol source manifest')
            inputs = package.read(member('engine/hosted-shell/engine-sources.json',
                                         shell['source_manifest_sha256']))
            if protocol_hash(inputs) != code:
                raise ValueError('Packaged source manifest differs from protocol')
            source_maps[role] = inputs
    if packages['primary']['manifest_sha256'] == packages['fallback']['manifest_sha256']:
        raise ValueError('Expected two independent package manifests')
    return result


def transition_report(bindings, manifests):
    from tools.project_tasks import protocol, store

    registry = store.ROOT / protocol.REGISTRY
    digest = package.sha(registry)
    rows = []
    for group, sources in bindings.items():
        for role, source in sources.items():
            for target_role, target in bindings['candidate'].items():
                if group == 'candidate' and role == target_role:
                    continue
                row = dict(source=group + '/' + role, target='candidate/' + target_role)
                rows.append(row)
                if source == target:
                    row.update(status='unchanged')
                    continue
                try:
                    grant = protocol.reviewed(source, target)
                except store.ContractError as error:
                    row.update(status='needs_review', reason=error.code)
                    continue
                # Proofs are a release input. Historical ledger replay intentionally
                # works without them, so check the archive separately here.
                proof = store.ROOT / grant['evidence']
                if not proof.is_file():
                    row.update(status='needs_review', reason='missing_archive')
                elif proof.resolve() != proof or package.sha(proof) != grant['archive_sha256']:
                    row.update(status='needs_review', reason='archive_mismatch')
                else:
                    row.update(status='reviewed', release=grant['release'],
                               evidence=grant['evidence'], archive_sha256=grant['archive_sha256'])
    checked(registry, digest)
    return dict(contract=protocol.CONTRACT, registry_sha256=digest, manifests=manifests,
                bindings=bindings, transitions=rows,
                needs_review=sum(row['status'] == 'needs_review' for row in rows))


def package_pins(packages):
    return {role: row['manifest_sha256'] for role, row in packages.items()}


def task_transitions(previous, candidate, *, preview=None):
    """Recheck both physical pairs and the current registry, even with a preview."""
    bindings = {'previous': task_bindings(previous), 'candidate': task_bindings(candidate)}
    manifests = {'previous': package_pins(previous), 'candidate': package_pins(candidate)}
    if preview is not None:
        if (preview.get('format') != 'q4t-task-transition-preview-v1' or
                preview.get('candidate_packages_verified') is not False or
                preview.get('manifests') != {'previous': manifests['previous']} or
                preview.get('bindings') != bindings):
            raise ValueError('Sealed task identities differ from preview')
    return transition_report(bindings, manifests)


def preview_task_transitions(previous, source_root, manifest, *,
                             fallback_root=None, fallback_manifest=None):
    """Prepare same-model task checks from either one or two CMake manifests."""
    if (fallback_root is None) != (fallback_manifest is None):
        raise ValueError('Supply both fallback source root and manifest')
    originals = {} if fallback_manifest is None else None
    before = task_bindings(previous, source_maps=originals)
    current = package.read(manifest)
    primary_id = protocol_hash(current, source_root)
    return _preview(previous, before, current, primary_id, originals, fallback_root, fallback_manifest)


def _preview(previous, before, current, primary_id, originals, fallback_root=None, fallback_manifest=None,
             *, carried=None):
    if originals is None:
        fallback = package.read(fallback_manifest)
        fallback_id = protocol_hash(fallback, fallback_root)
        scope = dict(mode='independent', fallback_source_count=len(fallback))
    else:
        primary, fallback = originals['primary'], originals['fallback']
        if primary.keys() != fallback.keys():
            raise ValueError('Different registered source membership requires separate role trees')
        if current.keys() != primary.keys() and fallback_manifest is None:
            raise ValueError('Changed source membership needs independent role manifests')
        separate = {path: pin for path, pin in fallback.items() if primary[path] != pin}
        changes = {path: pin for path, pin in current.items() if primary.get(path) != pin}
        updated = {path for path in separate if current.get(path) != primary[path]}
        if updated != set(carried or {}):
            raise ValueError('Changed role-specific source requires separate role trees')
        retained = {path: pin for path, pin in separate.items() if path not in updated}
        scope = dict(mode='incremental', changes=changes, retained_fallback_inputs=retained)
        projected = current | retained
        if carried:
            scope['updated_fallback_inputs'] = carried
            projected.update({path: row['after']['sha256'] for path, row in carried.items()})
        if fallback_manifest is not None:
            # Both candidate manifests must agree on the entire shared delta.
            # A second manifest cannot authorize loss of a role-specific file.
            independent = package.read(fallback_manifest)
            if independent != projected:
                raise ValueError('Fallback protocol inputs differ from the reviewed role projection')
            scope.update(mode='independent', fallback_source_count=len(independent),
                         removed_inputs=sorted(primary.keys() - current.keys()))
        fallback_id = protocol_hash(projected)
    after = {'primary': dict(before['primary'], protocol_sha256=primary_id),
             'fallback': dict(before['fallback'], protocol_sha256=fallback_id)}
    report = transition_report({'previous': before, 'candidate': after},
                               {'previous': package_pins(previous)})
    return dict(report, format='q4t-task-transition-preview-v1', candidate_packages_verified=False,
                source_count=len(current), **scope)


# Roots exported by the native build. The protocol manifest covers only a
# subset. Keep test helpers, CMake inputs and headers even when no prompt or
# protocol digest changes.
NATIVE_ROOTS = ('CMakeLists.txt', 'AGENTS.md', 'LICENSE', '.clang-format', 'cmake',
                'include', 'src', 'tests', 'third_party', 'tools', 'deploy')


def native_tree(repository, commit):
    from tools.ci.release_evidence import Snapshot, require_commit

    snapshot = Snapshot(repository)
    require_commit(snapshot, commit)
    raw = snapshot.git('ls-tree', '-rz', '--full-tree', '--name-only', commit, '--', *NATIVE_ROOTS)
    paths = [name.decode() for name in raw.split(b'\0') if name]
    if 'CMakeLists.txt' not in paths:
        raise ValueError('Missing native build root')
    modes, hashes = {}, {}
    # Limit argv even when many optional tools are present.
    for start in range(0, len(paths), 512):
        hashes.update(snapshot.hashes(commit, paths[start:start + 512], modes=modes))
    if set(paths) != hashes.keys():
        raise ValueError('Incomplete source tree')
    return {name: dict(mode=modes[name], sha256=hashes[name]) for name in paths}


def _tree_digest(tree):
    payload = json.dumps(tree, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _check_protocol_tree(tree, sources):
    for name, pin in sources.items():
        if tree.get(name, {}).get('sha256') != pin:
            raise ValueError(f'Protocol source differs from committed file: {name}')


def _carry_edits(primary, fallback, candidate):
    """Replay only unique, unchanged line ranges from the registered pair."""
    if any(b'\0' in raw for raw in (primary, fallback, candidate)):
        raise ValueError('Binary role-specific input needs independent review')
    base, other, new = (raw.splitlines(keepends=True) for raw in (primary, fallback, candidate))
    matches = SequenceMatcher(None, base, new, autojunk=False).get_matching_blocks()
    edits = []
    for op, i, j, start, end in SequenceMatcher(None, base, other, autojunk=False).get_opcodes():
        if op == 'equal':
            continue
        # Never search for a nearby occurrence or resolve an overlap by choosing
        # one side. Pure insertions have no original range to prove ownership.
        block = next((m for m in matches if m.a <= i and j <= m.a + m.size), None)
        anchor = base[i:j]
        if (not anchor or not block or
                any(sum(lines[k:k+len(anchor)] == anchor for k in range(len(lines))) != 1
                    for lines in (base, new))):
            raise ValueError('Ambiguous or overlapping role-specific edit')
        offset = block.b - block.a
        edits.append((i + offset, j + offset, other[start:end]))
    for start, end, replacement in reversed(edits):
        new[start:end] = replacement
    return b''.join(new), len(edits)


def _direct_child(repository, commit, parent):
    lineage = subprocess.check_output(['git', 'rev-list', '--parents', '-n', '1', commit, '--'],
                                      cwd=repository, text=True).split()
    if lineage != [commit, parent]:
        raise ValueError('Unexpected native source parent')


def _check_fallback_commit(repositories, parents, old, repository, commit, candidate, fallback_commit):
    """Check a separately assembled fallback tree, including non-protocol inputs."""
    from tools.ci.release_evidence import Snapshot

    def blob(repo, revision, name):
        snapshot = Snapshot(repo)
        oid = snapshot.files(revision, [name])[name]
        return snapshot.git('cat-file', 'blob', oid.decode())

    tree = native_tree(repositories['fallback'], fallback_commit)
    _direct_child(repositories['fallback'], fallback_commit, parents['fallback'])
    expected = candidate.copy()
    carried = {}
    for name, prior in old['fallback'].items():
        primary = old['primary'][name]
        if primary == prior:
            continue
        if name not in candidate or candidate[name]['mode'] != primary['mode'] or primary['mode'] != prior['mode']:
            raise ValueError('Removed or mode-changed role-specific source')
        expected[name] = prior
        if candidate[name] == primary:
            continue
        data, count = _carry_edits(
            blob(repositories['primary'], parents['primary'], name),
            blob(repositories['fallback'], parents['fallback'], name),
            blob(repository, commit, name))
        expected[name] = dict(mode=prior['mode'], sha256=hashlib.sha256(data).hexdigest())
        if not count or expected[name] in (prior, candidate[name]):
            raise ValueError('Missing shared or role-specific edits')
        carried[name] = dict(before=prior, after=expected[name], edits=count)
    if tree != expected:
        raise ValueError('Independent fallback tree differs from reviewed edits')
    return carried


def plan_native(registration, packages, repositories, commit, manifest, repository=ROOT,
                *, fallback_manifest=None, fallback_commit=None):
    """Freeze both native exports without building, granting transitions or touching Git refs."""
    publication = registration.get('publication', registration)
    if package_pins(packages) != {role: publication[role] for role in ('primary', 'fallback')}:
        raise ValueError('Packages differ from registered pair')
    sources, parents = {}, {}
    before = task_bindings(packages, source_maps=sources, native_commits=parents)
    old = {}
    for role, parent in parents.items():
        old[role] = native_tree(repositories[role], parent)
        _check_protocol_tree(old[role], sources[role])
    candidate = native_tree(repository, commit)
    current = package.read(manifest)
    primary, fallback = old['primary'], old['fallback']
    if sources['primary'].keys() != sources['fallback'].keys():
        raise ValueError('Different registered source membership requires separate role trees')
    divergent = {k for k in primary.keys() | fallback.keys() if primary.get(k) != fallback.get(k)}
    if divergent != {k for k in sources['primary'] if sources['primary'][k] != sources['fallback'][k]}:
        raise ValueError('Unreviewed role-specific source or mode requires independent role trees')
    carried = {}
    if fallback_commit is not None:
        if fallback_manifest is None:
            raise ValueError('Independent fallback commit requires its own CMake manifest')
        carried = _check_fallback_commit(repositories, parents, old, repository, commit,
                                         candidate, fallback_commit)
    preview = _preview(packages, before, current, protocol_hash(current), sources,
                       fallback_manifest=fallback_manifest, carried=carried)
    _check_protocol_tree(candidate, current)
    # A renamed or removed input must actually leave the frozen export.
    # Catch the same omission in both manifests, including a new server header.
    retained = (sources['primary'].keys() - current.keys()) & candidate.keys()
    required = {path for path in candidate if re.fullmatch(
        r'(?:src/server|include/q4t/server|src/text|include/q4t/text)/[^/]+\.(?:h|cpp)', path)}
    missing = retained | (required - current.keys())
    if missing:
        raise ValueError(f'Native protocol manifest omits committed inputs: {sorted(missing)}')
    separate = preview['retained_fallback_inputs']
    if any(candidate[k] != primary[k] for k in separate):
        raise ValueError('Unreviewed role-specific source or mode requires independent role trees')
    # Both roles share the same changes outside the verified fallback edits.
    changes = {k: dict(before=primary.get(k), after=candidate.get(k))
               for k in sorted(primary.keys() | candidate.keys()) if primary.get(k) != candidate.get(k)}
    roles = {}
    for role in ('primary', 'fallback'):
        tree = candidate if role == 'primary' else candidate | {k: fallback[k] for k in separate}
        if role == 'fallback':
            tree.update({k: row['after'] for k, row in carried.items()})
        roles[role] = dict(parent=parents[role], previous_files=len(old[role]),
                           previous_sha256=_tree_digest(old[role]), files=len(tree),
                           candidate_sha256=_tree_digest(tree))
    version = 'q4t-native-source-plan-v1'
    if fallback_commit is not None:
        version = 'q4t-native-source-plan-v2'
        roles['fallback']['reviewed_commit'] = fallback_commit
    return dict(format=version, publication_revision=publication['publication_revision'],
                source_commit=commit, roots=list(NATIVE_ROOTS), roles=roles, changes=changes,
                preview=preview)


def verify_export(root, tree):
    """Check the actual compiler input files, including paths outside the protocol manifest."""
    # Archive filters, stale exports and extra headers can all change compiler
    # inputs without changing the verified Git objects. Only build/ is output.
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Expected a native source export directory')
    directories = {parent.as_posix() for name in tree for parent in PurePosixPath(name).parents}
    pending, found = [root], set()
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                if name == 'build':
                    continue
                if name not in directories:
                    raise ValueError(f'Unexpected native source directory: {name}')
                pending.append(path)
                continue
            if not stat.S_ISREG(mode) or name not in tree:
                raise ValueError(f'Unexpected native source file: {name}')
            expected = tree[name]
            executable = bool(mode & stat.S_IXUSR)
            if executable != (expected['mode'] == '100755') or package.sha(path) != expected['sha256']:
                raise ValueError(f'Native source export differs from commit: {name}')
            found.add(name)
    if missing := tree.keys() - found:
        raise ValueError(f'Missing native source file: {min(missing)}')
    return len(found)


def verify_native(plan, role, repository, commit, *, export_root=None):
    """Check the candidate commit and its immediate registered parent before compilation."""
    if (plan.get('format') not in ('q4t-native-source-plan-v1', 'q4t-native-source-plan-v2')
            or plan.get('roots') != list(NATIVE_ROOTS)):
        raise ValueError('Expected a native source plan for these build roots')
    expected = plan['roles'][role]
    if (plan['format'] == 'q4t-native-source-plan-v2' and role == 'fallback'
            and expected.get('reviewed_commit') != commit):
        raise ValueError('Unexpected reviewed fallback commit')
    tree = native_tree(repository, commit)
    parent = expected['parent']
    if commit != parent:
        _direct_child(repository, commit, parent)
    if len(tree) != expected['files'] or _tree_digest(tree) != expected['candidate_sha256']:
        raise ValueError(f'{role} native export differs from frozen source')
    result = dict(source_commit=commit, role=role, parent=parent, files=len(tree),
                  sha256=expected['candidate_sha256'])
    if export_root is not None:
        result['exported_files'] = verify_export(export_root, tree)
    return result


def protocol_identity(root, manifest):
    return protocol_hash(package.read(manifest), root)


def protocol_hash(inputs, root=None):
    if not isinstance(inputs, dict) or not inputs:
        raise ValueError('Expected the CMake protocol source manifest')
    result = hashlib.sha256()
    for name, digest in sorted(inputs.items()):
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or '..' in path.parts or
                path.as_posix() != name or '\n' in name or ':' in name or
                not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)):
            raise ValueError(f'Invalid protocol input: {name}')
        if root is not None:
            checked(root / name, digest)
        result.update(f'{name}:{digest}\n'.encode())
    return result.hexdigest()


def compare_schemas(engine, core, docs):
    metadata = package.read(checked(engine / 'q4t.release.json', core['files']['q4t.release.json']))
    declarations = metadata['release_declarations']
    members = set(package.declaration_files(declarations['profile']))
    prefix = 'declarations/'
    if (members != set(declarations['files']) or members !=
            {name[len(prefix):] for name in core['files'] if name.startswith(prefix)}):
        raise ValueError('Declared and packaged file sets differ')
    schemas = {}
    for member in sorted(members):
        old = declarations['files'][member]
        if core['files'][prefix + member] != old:
            raise ValueError(f'Declaration digest differs between the release and manifest: {member}')
        checked(engine / prefix / member, old)
        if member.startswith('schemas/'):
            key = Path(member).stem
            if key not in SCHEMAS:
                raise ValueError(f'Missing source mapping for {member}')
            candidate = package.sha(docs / SCHEMAS[key])
            schemas[member] = {'registered': old, 'candidate': candidate, 'changed': old != candidate}
    return declarations['profile'], schemas


def distribution_files(bundle, service):
    """Read the authenticated installed members, including both copies of shared modules."""
    bundle = bundle.resolve(strict=True)
    engine = bundle / 'engine'
    if engine != engine.resolve(strict=True):
        raise ValueError('Expected the packaged engine directory')
    engine_pin = service['engine_manifest_sha256']
    core = package.read(checked(engine / 'manifest.json', engine_pin))
    files = {}
    for directory, manifest in ((bundle, service), (engine, core)):
        for member, pin in manifest['files'].items():
            if not member.startswith('source/'):
                continue
            path = directory / member
            if (path != path.resolve(strict=True) or
                    not path.is_relative_to(directory / 'source') or
                    PurePosixPath(member).as_posix() != member):
                raise ValueError(f'Invalid packaged source path: {member}')
            package.regular(path)
            checked(path, pin)
            files[path.relative_to(bundle).as_posix()] = pin
    readers = package._verified_client_files(engine, engine_pin)
    files.update({'engine/clients/' + name: pin for name, pin in readers.items()})
    return core['files']['q4t.release.json'], files


def source_hashes(repository, commit, names):
    """Resolve regular Git blobs at the exact commit, independently of the checkout."""
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Expected a full source commit')
    git = ['git', '-C', str(repository), '--literal-pathspecs']
    if subprocess.check_output([*git, 'rev-parse', '--verify', commit + '^{commit}']).decode().strip() != commit:
        raise ValueError('Expected a commit object')
    result = {}
    if names:
        tree = subprocess.check_output([*git, 'ls-tree', '-rz', '--full-tree', commit, '--', *sorted(names)])
        for row in tree.split(b'\0'):
            if not row:
                continue
            mode_type_oid, raw_name = row.split(b'\t', 1)
            mode, kind, oid = mode_type_oid.split()
            name = raw_name.decode()
            if mode not in (b'100644', b'100755') or kind != b'blob' or name not in names:
                raise ValueError(f'Expected a regular source file at the frozen commit: {name}')
            data = subprocess.check_output([*git, 'cat-file', 'blob', oid.decode()])
            result[name] = hashlib.sha256(data).hexdigest()
    missing = names - result.keys()
    if missing:
        raise ValueError('Missing from frozen source: ' + ', '.join(sorted(missing)))
    return result


def live_worker_plan(repository, commit, record):
    """Use the reviewed artifact at the frozen revision, even in a sparse checkout."""
    path = PurePosixPath(record)
    if (not record.startswith('docs/evidence/') or '..' in path.parts or
            path.as_posix() != record or path.suffix != '.json'):
        raise ValueError('Expected a repository-relative Live worker record')
    digest = source_hashes(repository, commit, {record})[record]
    raw = subprocess.check_output(['git', '-C', str(repository), 'cat-file', 'blob', commit + ':' + record])
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Live worker record differs from frozen source')
    metadata = package.decode_metadata(raw)
    files = metadata.get('binaries') if isinstance(metadata, dict) else None
    if (not isinstance(files, dict) or files.keys() != set(package.LIVE_WORKERS) or
            not all(isinstance(pin, str) and re.fullmatch('[0-9a-f]{64}', pin) for pin in files.values())):
        raise ValueError('Expected all three reviewed Live worker digests')
    return dict(record=record, sha256=digest, files=files)


def verify_live_workers(bundle, service, expected):
    """Check on-disk executable bytes, engine ownership and the separate review."""
    if (not isinstance(expected, dict) or set(expected) != {'record', 'sha256', 'files'} or
            not isinstance(expected['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', expected['sha256'])):
        raise ValueError('Invalid frozen Live worker review')
    engine = bundle / 'engine'
    if engine.is_symlink():
        raise ValueError('Unexpected engine directory link')
    core = package.read(checked(engine / 'manifest.json', service['engine_manifest_sha256']))
    pins = core['files']
    for name in ('q4t', 'q4t.release.json', 'acceptance.json'):
        package.regular(engine / name)
        checked(engine / name, pins[name])
    release = package.read(engine / 'q4t.release.json')
    decision = package.read(engine / 'acceptance.json')
    binary = pins['q4t']
    if (release.get('binary_sha256') != binary or decision.get('binary_sha256') != binary or
            release.get('acceptance_decision_sha256') != pins['acceptance.json'] or
            release.get('observed_configuration', {}).get('live_worker_profile') != 'q4t-live-workers-v1'):
        raise ValueError('Live worker engine or acceptance decision differs')
    selection = package.accepted_live_workers(decision, binary)
    if core.get('live_workers') != selection:
        raise ValueError('Live worker selection differs from engine qualification')
    for name, pin in selection['files'].items():
        package.regular(engine / name)
        package.read_live_worker(engine / name, pin)
    if selection['files'] != expected['files']:
        raise ValueError('Live worker executables differ from frozen review')
    return dict(engine=binary, files=selection['files'], record_sha256=expected['sha256'])


CLIENT_ROOT = 'engine/clients/'
FRESH_DISTRIBUTION = 'q4t-incremental-distribution-v4'


def client_selection(metadata):
    """Pin feature choices even when two modes require the same client files."""
    chat = metadata.get('chat_protocol', {}).get('chat')
    responses = package.response_reader_paths(metadata)
    return dict(compaction=package.RESPONSE_READERS['compaction'] in responses,
                programmatic_tools=package.RESPONSE_READERS['programmatic_tools'] in responses,
                stream=bool(package.response_terminal_paths(metadata)),
                chat_stream=isinstance(chat, dict) and chat.get('stream') is True,
                chat_usage=isinstance(chat, dict) and chat.get('stream_include_usage') is True,
                evals=bool(package.eval_reader_paths(metadata)))


def fresh_client_paths(metadata):
    """Use the new-build reader versions for the registered capabilities."""
    compact = package.RESPONSE_READERS['compaction'] in package.response_reader_paths(metadata)
    terminal = package.response_terminal_paths(metadata)
    paths = package.response_reader_paths(metadata, version=2 if compact else 1)
    paths.extend(package.response_terminal_paths(metadata, version=2 if terminal and not compact else 1))
    paths.extend(package.chat_reader_paths(metadata))
    paths.extend(package.eval_reader_paths(metadata))
    return {CLIENT_ROOT + path for path in paths}


def check_client_changes(plan):
    """New readers must appear in the changed set, even with no previous digest."""
    fresh = plan['format'] == FRESH_DISTRIBUTION
    for row in plan['roles'].values():
        if ('previous_clients' in row) != fresh or ('client_selection' in row) != fresh:
            raise ValueError('Unexpected client inventory version')
        if not fresh:
            continue
        selection = row['client_selection']
        if (not isinstance(selection, dict) or selection.keys() != client_selection({}).keys()
                or not all(isinstance(flag, bool) for flag in selection.values())):
            raise ValueError('Invalid client selection')
        previous = row['previous_clients']
        current = {p: pin for p, pin in row['files'].items() if p.startswith(CLIENT_ROOT)}
        changes = {p: pin for p, pin in row['changes'].items() if p.startswith(CLIENT_ROOT)}
        if (not isinstance(previous, dict) or not previous.keys() <= current.keys()
                or any(not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin)
                       for pin in (*previous.values(), *current.values()))
                or changes != {p: previous.get(p) for p, pin in current.items() if previous.get(p) != pin}):
            raise ValueError('Incomplete client inventory changes')


def plan_distribution(registration, packages, commit, repository=ROOT, *,
                      live_worker_record=None, client_commit=None, fresh_clients=False):
    """Freeze inherited members or plan new clients for the same capabilities."""
    if fresh_clients:
        packager = 'tools/serve_service/package.py'
        if source_hashes(repository, commit, {packager})[packager] != package.sha(Path(package.__file__)):
            raise ValueError('Run the packager from the frozen service source')
        if client_commit is None:
            client_commit = commit
    previous = registration.get('publication', registration)
    if previous['primary'] == previous['fallback']:
        raise ValueError('Expected independent primary and fallback manifests')
    roles = {}
    for role in ('primary', 'fallback'):
        row = packages[role]
        if row['manifest_sha256'] != previous[role]:
            raise ValueError(f'Package differs from registered {role}')
        bundle = Path(row['package'])
        service = package.read(checked(bundle / 'manifest.json', previous[role]))
        release, files = distribution_files(bundle, service)
        roles[role] = dict(manifest=previous[role], release=release, files=files)
        if fresh_clients:
            metadata = package.read(checked(bundle / 'engine/q4t.release.json', release))
            selected = fresh_client_paths(metadata)
            existing = {p: pin for p, pin in files.items() if p.startswith(CLIENT_ROOT)}
            if not existing.keys() <= selected:
                raise ValueError(f'Fresh inventory would drop a registered {role} client')
            roles[role].update(previous_clients=existing, client_selection=client_selection(metadata))
            for name in selected - existing.keys():
                files[name] = None
    if roles['primary']['release'] == roles['fallback']['release']:
        raise ValueError('Expected independent primary and fallback engine releases')
    # After the optional engine directory, remove the installed "source/" or "clients/" prefix.
    paths = {member: member.removeprefix('engine/').split('/', 1)[1]
             for row in roles.values() for member in row['files']}
    clients = {member for member in paths if member.startswith('engine/clients/')}
    if client_commit is not None and not clients:
        raise ValueError('No packaged clients for a separate client commit')
    separate = clients if client_commit is not None else set()
    frozen = source_hashes(repository, commit, {paths[p] for p in paths.keys() - separate})
    readers = source_hashes(repository, client_commit, {paths[p] for p in separate}) if separate else {}
    pins = {p: (readers if p in separate else frozen)[path] for p, path in paths.items()}
    for row in roles.values():
        expected = {member: pins[member] for member in sorted(row['files'])}
        row['changes'] = {member: old for member, old in sorted(row['files'].items()) if old != expected[member]}
        row['files'] = expected
    plan = dict(format='q4t-incremental-distribution-v1', source_commit=commit,
                publication_revision=previous['publication_revision'], roles=roles)
    if live_worker_record is not None:
        # Older readers must reject a plan whose media checks they cannot perform.
        plan['format'] = 'q4t-incremental-distribution-v2'
        plan['live_workers'] = live_worker_plan(repository, commit, live_worker_record)
    if client_commit is not None:
        plan.update(format=FRESH_DISTRIBUTION if fresh_clients else 'q4t-incremental-distribution-v3',
                    client_commit=client_commit, require_live_workers=live_worker_record is not None)
    check_client_changes(plan)
    return plan


def verify_distribution(bundle, service, plan, role):
    version = plan.get('format')
    separate = version in ('q4t-incremental-distribution-v3', FRESH_DISTRIBUTION)
    media = plan.get('require_live_workers') if separate else version == 'q4t-incremental-distribution-v2'
    if ((not separate and not media and version != 'q4t-incremental-distribution-v1') or
            separate != ('client_commit' in plan) or separate != ('require_live_workers' in plan) or
            role not in ('primary', 'fallback') or media is not ('live_workers' in plan)):
        raise ValueError('Expected an incremental distribution plan and package role')
    check_client_changes(plan)
    row = plan['roles'][role]
    release, actual = distribution_files(bundle, service)
    metadata = package.read(checked(bundle / 'engine/q4t.release.json', release))
    if separate:
        client = plan['client_commit']
        if (not isinstance(client, str) or not re.fullmatch('[0-9a-f]{40}', client) or
                metadata.get('client_distribution_source_commit') != client or
                not any(p.startswith('engine/clients/') for p in actual)):
            raise ValueError('Packaged clients differ from reviewed client commit')
    if release != row['release']:
        if metadata.get('inherited_release', {}).get('sha256') != row['release']:
            raise ValueError(f'Engine release does not descend from registered {role}')
    if version == FRESH_DISTRIBUTION:
        if client_selection(metadata) != row['client_selection']:
            raise ValueError('Sealed client selection differs from the registered role')
        readers = {name for name in actual if name.startswith(CLIENT_ROOT)}
        if readers != fresh_client_paths(metadata):
            raise ValueError('Sealed package lacks the fresh client inventory')
    expected = row['files']
    mismatches = sorted(name for name in actual.keys() | expected.keys()
                        if name not in expected or name not in actual or actual[name] != expected[name])
    if mismatches:
        raise ValueError(f'{role} distribution differs from frozen source: ' + ', '.join(mismatches))
    directories = [bundle / name for name in ('source', 'engine/source', 'engine/clients')
                   if (bundle / name).exists() or (bundle / name).is_symlink()]
    while directories:
        directory = directories.pop()
        if directory.is_symlink():
            raise ValueError(f'Unexpected distribution directory link: {directory}')
        for path in directory.iterdir():
            if path.is_dir() and not path.is_symlink():
                directories.append(path)
            elif path.relative_to(bundle).as_posix() not in expected:
                raise ValueError(f'Undeclared distribution member: {path.relative_to(bundle)}')
    result = dict(role=role, predecessor=row['manifest'], source_commit=plan['source_commit'],
                  members=len(expected))
    if separate:
        result['client_commit'] = client
    if media:
        result['live_workers'] = verify_live_workers(bundle, service, plan['live_workers'])
    return result


def verify_seal(bundle, digest, docs, expected_profile=package.APPLICATION_DECLARATION_PROFILE,
                *, distribution=None, role=None):
    service = package.read(checked(bundle / 'manifest.json', digest))
    engine = bundle / 'engine'
    core = package.read(checked(engine / 'manifest.json', service['engine_manifest_sha256']))
    profile, schemas = compare_schemas(engine, core, docs)
    if profile != expected_profile:
        raise ValueError(f'Expected declarations {expected_profile}, found {profile}')
    changed = [name for name, row in schemas.items() if row['changed']]
    if changed:
        raise ValueError('Frozen schemas differ from sealed members: ' + ', '.join(changed))
    result = {'manifest': digest, 'profile': profile,
              'schemas': {name: row['registered'] for name, row in schemas.items()}}
    if distribution is not None:
        result['distribution'] = verify_distribution(bundle, service, distribution, role)
    return result


def compare(registration, role, bundle, source_root, sources, docs, binary=None):
    if role not in ('primary', 'fallback'):
        raise ValueError('Expected a registered primary or fallback role')
    previous = registration.get('publication', registration)
    service = package.read(checked(bundle / 'manifest.json', previous[role]))
    engine = bundle / 'engine'
    core = package.read(checked(engine / 'manifest.json', service['engine_manifest_sha256']))
    registry = service['recovery_profiles']
    identity = registry['identity']
    old_engine = core['files']['q4t']
    old_protocol = core['protocol_sha256']
    checked(engine / 'q4t', old_engine)
    if (old_engine, old_protocol) != (identity['binary_sha256'], identity['protocol_sha256']):
        raise ValueError('Registered engine and recovery identities disagree')
    profiles = {}
    if (set(registry['profiles']) != set(profile_contract.NAMES) or
            set(registry['profiles']) != set(registry['qualifications'])):
        raise ValueError('Registered capacities and their qualifications differ')
    for name, row in registry['qualifications'].items():
        member = f'profile-{name}.json'
        digest = service['files'][member]
        record = profile_record.read(checked(bundle / member, digest))
        if (row['evidence_sha256'] != digest or record['profile'] != name or
                not package.same_json(record['identity'], identity)):
            raise ValueError(f'Qualification belongs to a different capacity or program: {name}')
        profiles[name] = {'format': record['format'], 'sha256': digest}
    new_protocol = protocol_identity(source_root, sources)
    new_engine = package.sha(binary) if binary is not None else None
    if new_protocol != old_protocol or (new_engine is not None and new_engine != old_engine):
        match = 'changed'
    elif new_engine is None:
        match = 'awaiting_binary'
    else:
        match = 'matching'

    _, schemas = compare_schemas(engine, core, docs)
    return {'role': role, 'revision': previous['publication_revision'], 'manifest': previous[role],
            'registered_engine': old_engine, 'candidate_engine': new_engine,
            'registered_protocol': old_protocol, 'candidate_protocol': new_protocol,
            'program_identity': match, 'registered_capacity_records': profiles, 'schemas': schemas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    compare_cmd = commands.add_parser('compare', help='Compare a source tree to an issued package')
    compare_cmd.add_argument('--registration', required=True, type=Path)
    compare_cmd.add_argument('--role', required=True, choices=('primary', 'fallback'))
    compare_cmd.add_argument('--package', required=True, type=Path)
    compare_cmd.add_argument('--source-root', required=True, type=Path)
    compare_cmd.add_argument('--sources', required=True, type=Path,
                             help='CMake-generated q4t/server/chat_protocol_sources.json')
    compare_cmd.add_argument('--docs', type=Path, help='Defaults to <source-root>/docs')
    compare_cmd.add_argument('--binary', type=Path, help='Optional built candidate executable')
    tasks = commands.add_parser('task-transitions', help='Report same-model project task protocol coverage')
    tasks.add_argument('--previous', required=True, type=Path, help='Previous registration/packages.json')
    tasks.add_argument('--candidate', required=True, type=Path, help='Candidate registration/packages.json')
    tasks.add_argument('--preview', type=Path, help='Check sealed identities against a reviewed preview')
    tasks.add_argument('--preview-sha256', help='Reviewed SHA-256 of --preview')
    preview = commands.add_parser('preview-task-transitions',
                                  help='Plan incremental task checks without candidate packages')
    preview.add_argument('--previous', required=True, type=Path)
    preview.add_argument('--source-root', required=True, type=Path)
    preview.add_argument('--sources', required=True, type=Path,
                         help='CMake-generated primary q4t/server/chat_protocol_sources.json')
    preview.add_argument('--fallback-root', type=Path, help='Independent candidate fallback source tree')
    preview.add_argument('--fallback-sources', type=Path, help='Fallback CMake source manifest')
    native = commands.add_parser('plan-native', help='Compare both issued native Git trees with a frozen commit')
    native.add_argument('--registration', required=True, type=Path)
    native.add_argument('--packages', required=True, type=Path)
    native.add_argument('--primary-repository', required=True, type=Path)
    native.add_argument('--fallback-repository', required=True, type=Path)
    native.add_argument('--fallback-commit', help='Independent direct child carrying exact registered fallback edits')
    native.add_argument('--source-commit', required=True)
    native.add_argument('--sources', type=Path, required=True, help='Primary CMake protocol manifest')
    native.add_argument('--fallback-sources', type=Path,
                        help='Independent fallback CMake manifest, required when inputs are added or removed')
    verify = commands.add_parser('verify-native', help='Check a native source commit before building it')
    verify.add_argument('--plan', required=True, type=Path)
    verify.add_argument('--plan-sha256', required=True)
    verify.add_argument('--role', choices=('primary', 'fallback'), required=True)
    verify.add_argument('--repository', required=True, type=Path)
    verify.add_argument('--commit', required=True)
    verify.add_argument('--export-root', type=Path,
                        help='Also check the isolated compiler source directory, excluding build/')
    planned = commands.add_parser('plan-distribution', help='Freeze an incremental two-package distribution')
    planned.add_argument('--registration', required=True, type=Path, help='Issued publication record')
    planned.add_argument('--packages', required=True, type=Path, help='Registered primary and fallback package records')
    planned.add_argument('--source-commit', required=True, help='Full reviewed commit for the distributed clients and modules')
    planned.add_argument('--client-commit',
                         help='Optional separate full commit for engine/clients only')
    planned.add_argument('--fresh-clients', action='store_true',
                         help='Plan a new build with the registered capabilities and current reader versions. '
                              'Defaults the client commit to the service source commit.')
    planned.add_argument('--live-worker-record',
                         help='Optional tracked docs/evidence JSON with reviewed Live worker binaries for both roles')
    sealed = commands.add_parser('verify-seal', help='Check sealed schema bytes against the frozen source')
    sealed.add_argument('--package', required=True, type=Path)
    sealed.add_argument('--manifest-sha256', required=True, help='Expected outer service manifest digest')
    sealed.add_argument('--docs', required=True, type=Path, help='Frozen public schema directory')
    sealed.add_argument('--profile', default=package.APPLICATION_DECLARATION_PROFILE,
                        help='Expected declaration profile (defaults to the current application profile)')
    sealed.add_argument('--distribution-plan', type=Path, help='Frozen result of plan-distribution')
    sealed.add_argument('--plan-sha256', help='Reviewed digest of the distribution plan')
    sealed.add_argument('--role', choices=('primary', 'fallback'))
    argv = sys.argv[1:]
    # Keep the original invocation for callers comparing an issued package.
    if argv and argv[0].startswith('-') and argv[0] not in ('-h', '--help'):
        argv = ['compare', *argv]
    args = parser.parse_args(argv)
    if args.command == 'task-transitions':
        if (args.preview is None) != (args.preview_sha256 is None):
            tasks.error('--preview and --preview-sha256 must be supplied together')
        plan = package.read(checked(args.preview, args.preview_sha256)) if args.preview else None
        result = task_transitions(package.read(args.previous), package.read(args.candidate), preview=plan)
        if plan is not None:
            result['preview_sha256'] = args.preview_sha256
    elif args.command == 'preview-task-transitions':
        result = preview_task_transitions(package.read(args.previous), args.source_root, args.sources,
                                          fallback_root=args.fallback_root,
                                          fallback_manifest=args.fallback_sources)
    elif args.command == 'plan-native':
        repositories = {'primary': args.primary_repository, 'fallback': args.fallback_repository}
        result = plan_native(package.read(args.registration), package.read(args.packages), repositories,
                             args.source_commit, args.sources, fallback_manifest=args.fallback_sources,
                             fallback_commit=args.fallback_commit)
    elif args.command == 'verify-native':
        result = verify_native(package.read(checked(args.plan, args.plan_sha256)), args.role,
                               args.repository, args.commit, export_root=args.export_root)
        result['plan_sha256'] = args.plan_sha256
    elif args.command == 'plan-distribution':
        result = plan_distribution(package.read(args.registration), package.read(args.packages), args.source_commit,
                                   live_worker_record=args.live_worker_record, client_commit=args.client_commit,
                                   fresh_clients=args.fresh_clients)
    elif args.command == 'verify-seal':
        parts = [part is not None for part in (args.distribution_plan, args.plan_sha256, args.role)]
        if any(parts) and not all(parts):
            sealed.error('--distribution-plan, --plan-sha256 and --role must be supplied together')
        plan = package.read(checked(args.distribution_plan, args.plan_sha256)) if all(parts) else None
        result = verify_seal(args.package, args.manifest_sha256, args.docs, args.profile,
                             distribution=plan, role=args.role)
        if plan is not None:
            result['distribution']['plan_sha256'] = args.plan_sha256
    else:
        docs = args.docs if args.docs is not None else args.source_root / 'docs'
        result = compare(package.read(args.registration), args.role, args.package, args.source_root,
                         args.sources, docs, args.binary)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
