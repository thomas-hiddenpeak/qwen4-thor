"""Source-bound recovery bundle around an already accepted native engine."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import sys

from tools.serve_gateway import client_policy as cp, gateway as ingress
from tools.serve_recovery import binding, core_http, gateway_config, ledger, tls_control
from tools.serve_service import package as engine

ROOT = Path(__file__).resolve().parents[2]
LEGACY_RECOVERY = ('binding', 'bundle', 'child', 'control', 'controller', 'core_http', 'cpu_exec',
            'gateway', 'gateway_config', 'jobs', 'journal', 'ledger',
            'monitor', 'ownership', 'policy', 'service', 'store')
LEGACY_SOURCES = tuple(sorted(set(engine.V9_SOURCES) | {
    'tools/serve_gateway/gateway.py', 'tools/serve_gateway/tls.py',
    *('tools/serve_recovery/'+name+'.py' for name in LEGACY_RECOVERY)}))
RECOVERY = (*LEGACY_RECOVERY, 'native_ingress')
V2_SOURCES = tuple(sorted(set(LEGACY_SOURCES) | {'tools/serve_recovery/native_ingress.py'}))
V3_SOURCES = tuple(sorted(set(V2_SOURCES) | {'tools/serve_recovery/observation_io.py'}))
V4_SOURCES = tuple(sorted(set(V3_SOURCES) | {'tools/serve_recovery/tls_control.py'}))
V5_SOURCES = tuple(sorted(set(V4_SOURCES) | {'tools/serve_recovery/progress.py'}))
V6_SOURCES = tuple(sorted(set(V5_SOURCES) | {'tools/serve_host/native.py',
    'tools/serve_host/native_exporter.py', 'tools/serve_recovery/retention.py',
    'tools/serve_recovery/retention_epoch.py'}))
V7_SOURCES = tuple(sorted(set(V6_SOURCES) | {'tools/serve_recovery/'+name+'.py' for name in
    ('access_policy', 'access_store', 'access_control', 'access_io', 'access_manager')}))
V8_SOURCES = tuple(sorted(set(V7_SOURCES) | {'tools/serve_recovery/'+name+'.py' for name in
    ('quota_policy', 'quota_store', 'quota_control', 'quota_runtime', 'quota_manager',
     'usage_policy', 'usage_store', 'usage_io', 'usage_control', 'usage_runtime',
     'model_admin', 'usage_manager', 'deployment_policy', 'deployment', 'initialization')}))
V9_SOURCES = V8_SOURCES  # v9 adds HTTP transport, with unchanged Python inventory.
V10_SOURCES = tuple(sorted(set(V9_SOURCES) | {'tools/serve_service/capacity.py',
    'tools/serve_recovery/lifecycle.py', *('tools/serve_recovery/'+name+'.py' for name in
    ('publication','publication_policy','publication_files','publication_journal'))}))
V11_SOURCES = V10_SOURCES  # v11 binds native file streams and client policy v4.
V12_SOURCES = tuple(sorted(set(V11_SOURCES) | {'tools/serve_recovery/'+name+'.py' for name in
    ('profile_contract', 'profile_policy', 'profile_memory', 'profile_store',
     'profile_io', 'profile_runtime', 'profile_controller', 'profile_evidence',
     'profile_bundle', 'profile_manager')}))
V13_SOURCES = tuple(sorted(set(V12_SOURCES) | {
    'tools/serve_recovery/profile_migration.py'}))
V14_SOURCES = tuple(sorted(set(V13_SOURCES) | {
    'tools/serve_recovery/profile_compat.py'}))
V15_SOURCES = tuple(sorted(set(V14_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('version_policy', 'version_store', 'version_journal',
                 'version_contract', 'version_registration')}))
V16_SOURCES = tuple(sorted(set(V15_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('version_runtime', 'version_launch')}))
V17_SOURCES = tuple(sorted(set(V16_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('cold_admission', 'device_budget', 'device_store',
                 'device_control', 'device_inventory', 'device_platform',
                 'device_domain', 'cold_compat')}))
V18_SOURCES = tuple(sorted(set(V17_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('outer_policy', 'outer_store', 'outer_instance', 'outer_tree',
                 'outer_reconcile', 'outer_observe', 'outer_manager', 'outer_control', 'outer_runtime',
                 'resource_kernel', 'resource_install', 'resource_launch', 'resource_reconcile',
                 'outer_daemon', 'host_artifact', 'host_install', 'host_entry', 'host_systemd',
                 'host_handoff', 'device_resource', 'cold_requests', 'cold_verify',
                 'cold_authority', 'cold_channel', 'cold_issuer', 'cold_client', 'cold_host',
                 'cold_custody', 'cold_watch_policy', 'cold_watch', 'resource_memory', 'resource_client', 'resource_compat',
                 'runtime_identity')}))
V19_SOURCES = tuple(sorted(set(V18_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('root_version_policy', 'root_checkpoints', 'root_transfer')}))
V20_SOURCES = tuple(sorted(set(V19_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('maintenance', 'publication_archive',
                 'publication_intent_archive', 'version_archive')}))
V21_SOURCES = tuple(sorted(set(V20_SOURCES) | {'tools/serve_recovery/'+name+'.py'
    for name in ('profile_prompt_evidence', 'profile_prompt_reuse', 'profile_record')}))
V22_SOURCES = tuple(sorted(set(V21_SOURCES) | {
    'tools/serve_recovery/profile_refusal_reuse.py'}))
V23_SOURCES = tuple(sorted(set(V22_SOURCES) | {
    'tools/serve_realtime/speech_checks.py',
    *('tools/serve_recovery/'+name+'.py' for name in
      ('profile_speech_evidence', 'profile_speech_reuse', 'profile_speech_source'))}))
V24_SOURCES = tuple(sorted(set(V23_SOURCES) | {
    *('tools/serve_realtime/'+name+'.py' for name in
      ('duplex_checks', 'duplex_quality_checks', 'duplex_task_checks')),
    *('tools/serve_recovery/'+name+'.py' for name in
      ('profile_duplex_evidence', 'profile_duplex_reuse', 'profile_duplex_source',
       'profile_duplex_followup', 'profile_duplex_followup_source',
       'profile_duplex_composed', 'profile_duplex_composed_reuse',
       'profile_duplex_composed_source'))}))
V25_SOURCES = tuple(sorted(set(V24_SOURCES) | {
    'tools/serve_realtime/mcp_checks.py',
    *('tools/serve_recovery/'+name+'.py' for name in
      ('profile_mcp_codec', 'profile_mcp_evidence', 'profile_mcp_reuse',
       'profile_mcp_source'))}))
V26_SOURCES = tuple(sorted(set(V25_SOURCES) | {
    'tools/serve_realtime/tracing_checks.py',
    *('tools/serve_recovery/'+name+'.py' for name in
      ('profile_trace_evidence', 'profile_trace_reuse', 'profile_trace_source'))}))
V27_SOURCES = tuple(sorted((*V26_SOURCES, 'tools/serve_recovery/model_content.py')))
SOURCES = tuple(sorted((*V27_SOURCES, 'tools/serve_recovery/profile_live_reuse.py')))
SOURCES_BY_VERSION = (
    (), LEGACY_SOURCES, V2_SOURCES, V3_SOURCES, V4_SOURCES, V5_SOURCES,
    V6_SOURCES, V7_SOURCES, V8_SOURCES, V9_SOURCES, V10_SOURCES, V11_SOURCES,
    V12_SOURCES, V13_SOURCES, V14_SOURCES, V15_SOURCES, V16_SOURCES,
    V17_SOURCES, V18_SOURCES, V19_SOURCES, V20_SOURCES, V21_SOURCES,
    V22_SOURCES, V23_SOURCES, V24_SOURCES, V25_SOURCES, V26_SOURCES, V27_SOURCES, SOURCES)
LEGACY_EXECUTABLES = ('q4t-guardian', 'q4t-cuda-probe', 'nginx')
EXECUTABLES = ('q4t-guardian', 'q4t-cuda-probe', 'q4t-ingress')
LEGACY_NATIVE_SOURCES = frozenset(('CMakeLists.txt', 'tests/host/CMakeLists.txt',
    'cmake/GuardianProcess.cmake', 'cmake/RecoveryProbe.cmake',
    'cmake/ServiceCLI.cmake', 'include/q4t/service/service_cli.h',
    'src/service/service_cli.cpp', 'tests/service_cli_fixture.cpp',
    'tools/serve_recovery/build_tools.py',
    'include/q4t/status.h', 'include/q4t/io/json.h', 'src/io/json.cpp',
    'src/service/cuda_probe.cu', 'src/service/guardian_main.cpp',
    'src/service/device_control_main.cpp',
    *('include/q4t/service/device_'+name+'.h' for name in ('filter', 'admission')),
    *('src/service/device_'+name+'.cpp' for name in ('filter', 'admission')),
    *('include/q4t/service/guardian_'+name+'.h' for name in
      ('process', 'journal', 'wire', 'quota', 'version')),
    *('src/service/guardian_'+name+'.cpp' for name in ('process', 'journal', 'wire', 'version')),
    'cmake/NativeIngress.cmake', 'cmake/NativeCrypto.cmake',
    'src/service/ingress_main.cpp',
    'include/q4t/io/base64.h', 'include/q4t/server/chat_plan_error.h',
    'include/q4t/server/voice_request.h',
    *('include/q4t/server/'+name+'.h' for name in
      ('native_crypto', 'websocket', 'websocket_protocol')),
    *('src/server/'+name+'.cpp' for name in ('native_crypto', 'websocket')),
    *('include/q4t/service/ingress_'+name+'.h' for name in ('duplex', 'websocket')),
    *('src/service/ingress_'+name+'.cpp' for name in ('duplex', 'websocket')),
    'src/service/ingress_transport.cpp', 'include/q4t/service/ingress_transport.h',
    'include/q4t/service/ingress_access.h', 'src/service/ingress_access.cpp',
    'include/q4t/service/ingress_access_admin.h', 'src/service/ingress_access_admin.cpp',
    'include/q4t/trace/sha256.h', 'src/trace/sha256.cpp', 'include/q4t/trace/router_trace.h',
    *('include/q4t/service/ingress_'+name+'.h' for name in
      ('address', 'tls', 'credentials', 'cors', 'admin')),
    *('src/service/ingress_'+name+'.cpp' for name in
      ('tls', 'credentials', 'cors', 'admin')),
    'src/server/http_request.cpp', 'include/q4t/server/http_framing.h',
    'src/service/ingress_proxy.cpp', 'include/q4t/service/ingress_proxy.h',
    *('include/q4t/server/'+name+'.h' for name in ('http_request', 'http_listener',
        'http_observation', 'http_connection', 'model_catalog',
        'client_identity', 'serve_fault', 'application_routes', 'file_limits',
        'request_limits'))))

# Include the ingress target's tenant-ticket verifier and its transitive project
# headers. Already sealed parents authenticate their original source inventory.
TICKET_NATIVE_SOURCES = LEGACY_NATIVE_SOURCES | frozenset({
    'src/service/ingress_realtime.cpp', 'src/server/realtime_client_ticket.cpp',
    'src/server/managed_chatkit_key.cpp', 'src/server/managed_chatkit_key.h',
    *('include/q4t/server/' + name + '.h' for name in
      ('binary_store', 'file_input', 'file_video', 'grammar_process', 'object_store',
       'realtime_client_ticket', 'worker_io_budget')),
})


# Pin the shared block implementation and the remaining project headers
# observed in the managed ingress dependency graph. A sealed parent retains
# the exact input set with which its original programs were accepted.
NATIVE_SOURCES = TICKET_NATIVE_SOURCES | frozenset({
    'src/server/crypto_blocks.h', 'src/service/ingress_config.h',
    'include/q4t/audio/aligner_postprocess.h', 'include/q4t/audio/tts_config.h',
    'include/q4t/runtime/sequence_capacity.h',
    *('include/q4t/server/' + name + '.h' for name in
      ('access_program', 'actual_usage', 'aligner_service', 'asr_service',
       'auxiliary_resources', 'chat_audio_output', 'chat_plan', 'chat_template',
       'client_policy', 'completion_plan', 'embeddings_plan', 'live_worker',
       'moderation_options', 'output_constraints', 'prediction', 'prompt_cache_policy',
       'request_json', 'sampling', 'separator_service', 'server_options',
       'speaker_service', 'speech_request', 'tts_service')),
})


def file_identity(path):
    info = Path(path).lstat()
    ledger.require(stat.S_ISREG(info.st_mode), 'model asset must be regular')
    return {name: getattr(info, 'st_'+name) for name in
            ('dev', 'ino', 'size', 'mtime_ns', 'ctime_ns')}


def assets(model):
    result = {}
    for path in sorted(Path(model).rglob('*')):
        if path.suffix not in ('.json', '.bin', '.safetensors', '.tiktoken', '.txt'):
            continue
        ledger.require(len(result) < 256, 'model asset inventory bound')
        result[str(path.relative_to(model))] = file_identity(path)
    ledger.require(result and any(name.endswith('.safetensors') for name in result)
                   and any(name.startswith('ple/') for name in result),
                   'incomplete native model asset inventory')
    return result


def observed_assets(model, manifest, binding=None):
    """Original qualifications retain their exact logical model identity."""
    expected = manifest['model_assets']
    binding = manifest.get('model_ctime_binding') if binding is None else binding
    if binding is None:
        return expected
    ledger.keys(binding, ('format', 'original_manifest', 'sealed_inventory',
                           'observed_inventory', 'content_report', 'upstream_index'))
    ledger.require(binding['format'] == 'q4t-model-ctime-content-v1' and
        all(type(v) is str and len(v) == 64 and
            all(c in '0123456789abcdef' for c in v)
            for k,v in binding.items() if k != 'format') and
        ledger.digest(expected) == binding['sealed_inventory'], 'invalid model content binding')
    current = assets(model)
    ledger.require(ledger.digest(current) == binding['observed_inventory'] and
        current.keys() == expected.keys() and all(
            all(row[k] == current[n][k] for k in ('dev','ino','size','mtime_ns'))
            for n,row in expected.items()), 'model changed after content qualification')
    return current


def check_assets(model, expected, *, read_edges=False):
    ledger.require(type(expected) is dict and 1 <= len(expected) <= 256,
                   'invalid model asset inventory')
    for name, wanted in expected.items():
        path = Path(model)/name
        ledger.require(not Path(name).is_absolute() and '..' not in Path(name).parts and
                       path.resolve(strict=True).is_relative_to(Path(model)),
                       'model asset escaped')
        ledger.require(file_identity(path) == wanted, 'model asset identity changed')
        if read_edges:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                size = wanted['size']
                for offset in {0, max(0, size-4096)}:
                    wanted_bytes = min(4096, size-offset)
                    ledger.require(len(os.pread(fd, wanted_bytes, offset)) == wanted_bytes,
                                   'model dependency short read')
            finally:
                os.close(fd)
            ledger.require(file_identity(path) == wanted, 'model asset changed during probe')


def launcher(digest, python):
    # The launcher is derived from the immutable manifest digest, avoiding a
    # circular self-hash. verify() checks its exact bytes as well.
    return f'''#!{python}
import os
from pathlib import Path
import sys
sys.dont_write_bytecode = True
package = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(package/'source'))
from tools.serve_recovery import service
if len(sys.argv) < 2 or sys.argv[1] != 'service':
    raise SystemExit('Usage: q4t service init|run|start|status|stop ...')
raise SystemExit(service.main(sys.argv[2:], package=package, digest='{digest}'))
'''.encode()


def gateway_config_for(package, manifest, directory, *, access=None):
    package = Path(package)
    base = engine.verify(package/'engine', manifest['engine_manifest_sha256'])
    policy = ingress.parse(ingress.read_file(package/'gateway-policy.json', private=True))
    _, backend = cp.read(package/'engine/client-policy.json')
    if manifest['version'] >= 8 and manifest.get('ingress_mode') == 'native':
        from tools.serve_recovery import quota_policy
        backend = quota_policy.from_base(backend)
    tls = None
    if manifest['version'] >= 4 and manifest.get('ingress_mode') == 'native':
        tls = manifest['tls_configuration']
    elif manifest['tls']:
        tls = dict(certificate=str(package/'certificate.pem'), key=str(package/'private-key.pem'))
    native = manifest.get('ingress_mode', 'nginx') == 'native'
    executable = 'q4t-ingress' if native else 'nginx'
    name = 'native_ingress' if native else 'nginx'
    ledger.require(access is None or (native and manifest['version'] >= 7),
                   'credential binding requires native access profile')
    return gateway_config.validate(dict(version=(4 if manifest['version'] >= 8 else 3)
        if access is not None else 2 if native else 1,
        directory=str(directory), **({'access': access} if access is not None else {}),
        **{name: str(package/'bin'/executable),
           name+'_sha256': manifest['files']['bin/'+executable]},
        policy=policy, backend_policy=backend, binary_sha256=base['files']['q4t'],
        protocol_sha256=base['protocol_sha256'], tls=tls,
        **({'capacity_profile':base['settings']['profile']} if base.get('version') == 11 else {}),
        **({'recovery_profiles': manifest['recovery_profiles']}
           if manifest.get('recovery_profiles') is not None else {})))


def verified_native_sources(package, manifest):
    raw = ingress.read_file(Path(package)/'native-build.json', maximum=2 * 1024**2)
    ledger.require(hashlib.sha256(raw).hexdigest() == manifest['files']['native-build.json'],
                   'parent native receipt changed')
    return engine.decode_metadata(raw.decode('utf-8'))['source_files']


def prepare(binary, release, model, guardian, cuda_probe, nginx, policy_path,
            backend_policy_path, output, *, native_receipt, certificate=None, key=None,
            native_ingress=None, ingress_mode='native', client_ca=None, client_crl=None,
            model_names=None, application_state=None, capacity_config=None,
            repository=None, access_program_policy=None, file_input_policy=None,
            embedding_model_dir=None, recovery_profiles=None, recovery_profile_policy=None,
            device_control=None, mcp_policy=None, web_policy=None, webhook_policy=None,
            asr_model_dir=None, asr_limits=None, asr_auxiliary=None,
            tts_model_dir=None, tts_limits=None, tts_base_model_dir=None, tts_design_model_dir=None,
            parent_native_sources=None, sip_trunks_file=None,
            live_webrtc_address=None, live_workers_dir=None, hosted_shell_dir=None,
            shell_network_policy=None):
    repository = ROOT if repository is None else Path(repository).resolve(strict=True)
    ledger.require(ingress_mode in ('native', 'nginx'), 'invalid ingress mode')
    native = ingress_mode == 'native'
    executable = native_ingress if native else nginx
    ledger.require(executable is not None, 'selected entrypoint binary is required')
    policy = ingress.policy(ingress.parse(ingress.read_file(policy_path, private=True)))
    ledger.require('upstream_operations_port' in policy,
                   'recovery bundle requires distinct operations port')
    _, backend = cp.read(backend_policy_path)
    cp.match_clients(policy, backend)
    core_http.self_check_client(backend)
    if capacity_config is not None:
        from tools.serve_service import capacity
        capacity.check_clients(capacity.normalize(capacity_config), backend)
    ledger.require((certificate is None) == (key is None), 'incomplete TLS configuration')
    if native:
        ledger.require(policy['version'] in (2, 3, 4, 5), 'native ingress requires source CIDRs')
    else:
        ledger.require(client_ca is None and client_crl is None and policy['version'] in (1, 2),
                       'nginx package requires legacy policy and no native client CA')
    ledger.require(client_ca is None or certificate is not None,
                   'client CA requires TLS certificate and key')
    ledger.require(client_crl is None or client_ca is not None,
                   'client CRL requires client CA')
    ledger.require(certificate is not None or policy['listen_host'] in ('127.0.0.1', '::1'),
                   'plaintext bundle must remain loopback')
    tls = None
    if native and certificate is not None:
        tls = dict(certificate=str(Path(certificate).absolute()),
            key=str(Path(key).absolute()), ca=str(Path(client_ca).absolute()) if client_ca else '',
            crl=str(Path(client_crl).absolute()) if client_crl else '',
            require_client_certificate=client_ca is not None)
    elif certificate is not None:
        ingress.certificate_check(certificate, key, policy['server_name'])
    native_bytes = ingress.read_file(native_receipt, maximum=2 * 1024**2)
    build = engine.decode_metadata(native_bytes.decode('utf-8'))
    native_sources = NATIVE_SOURCES
    if parent_native_sources is not None:
        for previous in (LEGACY_NATIVE_SOURCES, TICKET_NATIVE_SOURCES):
            if parent_native_sources.keys() == previous:
                native_sources = previous
                break
    ledger.require(type(build) is dict and type(build.get('version')) is int and build['version'] == 1 and
        type(build.get('source_files')) is dict and
        build['source_files'].keys() == native_sources and
        build.get('guardian_sha256') == engine.sha(guardian) and
        build.get('cuda_probe_sha256') == engine.sha(cuda_probe) and
        (not native or build.get('ingress_sha256') == engine.sha(native_ingress)) and
        (device_control is None or build.get('device_control_sha256') == engine.sha(device_control)),
        'native build receipt mismatch')
    # A fresh builder snapshots the source bytes. A sealed parent carries the
    # same verified digests in its own build receipt and can build offline.
    expected_sources = (parent_native_sources if parent_native_sources is not None
                        else {name: engine.sha(ROOT/name) for name in NATIVE_SOURCES})
    ledger.require(build['source_files'] == expected_sources, 'native source changed since build')
    if tls is not None:
        tls_control.check(native_ingress, policy, tls, Path(output).parent)
    target = engine.private_directory(output, repository)
    receipt = engine.prepare(binary, release, model, target/'engine',
        port=policy['upstream_port'], operations_port=policy['upstream_operations_port'],
        client_policy=backend_policy_path, nvml_policy='degrade', model_names=model_names,
        application_state=application_state, capacity_config=capacity_config,
        repository=repository, access_program_policy=access_program_policy,
        file_input_policy=file_input_policy, embedding_model_dir=embedding_model_dir,
        asr_model_dir=asr_model_dir, asr_limits=asr_limits,
        tts_model_dir=tts_model_dir, tts_limits=tts_limits,
        tts_base_model_dir=tts_base_model_dir, tts_design_model_dir=tts_design_model_dir,
        asr_auxiliary=asr_auxiliary,
        mcp_policy=mcp_policy, web_policy=web_policy, webhook_policy=webhook_policy,
        shell_network_policy=shell_network_policy,
        sip_trunks_file=sip_trunks_file, live_webrtc_address=live_webrtc_address,
        live_workers_dir=live_workers_dir, hosted_shell_dir=hosted_shell_dir)
    (target/'bin').mkdir(mode=0o700)
    executables = EXECUTABLES if native else LEGACY_EXECUTABLES
    programs = list(zip(executables, (guardian, cuda_probe, executable)))
    if device_control is not None:
        executables = (*executables, 'q4t-device-control')
        programs.append(('q4t-device-control', device_control))
    for name, source in programs:
        shutil.copyfile(source, target/'bin'/name)
        (target/'bin'/name).chmod(0o500)
    sources = SOURCES
    if capacity_config is not None and 'owned_cuda_mps_limit_mib' in capacity_config:
        sources = sorted(set(sources) | set(engine.OWNED_MPS_SOURCES))
    for name in sources:
        destination = target/'source'/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, destination)
        destination.chmod(0o400)
    ingress.save(target/'gateway-policy.json', ledger.canonical(policy)+b'\n')
    ingress.save(target/'native-build.json', native_bytes)
    (target/'native-build.json').chmod(0o400)
    names = [*('bin/'+name for name in executables),
             *('source/'+name for name in sources), 'gateway-policy.json', 'native-build.json']
    if certificate is not None and not native:
        for name, path in (('certificate.pem', certificate), ('private-key.pem', key)):
            ingress.save(target/name, ingress.read_file(path, private=name.startswith('private')))
            names.append(name)
    base = engine.verify(target/'engine', receipt['manifest_sha256'])
    from tools.serve_recovery import profile_bundle
    model_assets = assets(Path(base['model_dir']))
    qualified, switch_policy, evidence_files = profile_bundle.prepare(
        target, base, model_assets, recovery_profiles, recovery_profile_policy)
    ledger.require(qualified is None or native, 'qualified profiles need native ingress')
    names.extend(evidence_files)
    # A fixed cooperative lease path is part of the deployment identity, not
    # resolved from a copied bundle's source directory at runtime.
    import subprocess
    common = Path(subprocess.check_output(['git', 'rev-parse', '--path-format=absolute',
        '--git-common-dir'], cwd=repository, text=True).strip())
    value = dict(version=28, profile='q4t-service-recovery-v28', repository=str(repository),
        ingress_mode=ingress_mode,
        engine_manifest_sha256=receipt['manifest_sha256'],
        files={name: engine.sha(target/name) for name in names}, python=base['python'],
        model_assets=model_assets, weight_shards_rehashed=False,
        resource_mode='process', require_hard_memory_limit=False,
        lock_path=str(common.parent/'.q4t-work/gpu-exclusive.lock'),
        quota_enforced=bool(native or binding.quota_enforced(backend)), tls=certificate is not None,
        tls_configuration=tls, recovery_profiles=qualified,
        recovery_profile_policy=switch_policy)
    engine.save(target/'manifest.json', value)
    digest = engine.sha(target/'manifest.json')
    ingress.save(target/'bin/q4t', launcher(digest, value['python']['path']))
    (target/'bin/q4t').chmod(0o500)
    verify(target, digest)
    return dict(package=str(target), manifest_sha256=digest,
                engine_binary_sha256=receipt['binary_sha256'], recovery_accepted=False)


def verify(package, digest):
    return _verify(package, digest)


def _verify(package, digest, *, reviewed_binding=None):
    package = Path(package).resolve(strict=True)
    ledger.require(engine.sha(package/'manifest.json') == digest,
                   'recovery manifest identity changed')
    value = engine.read(package/'manifest.json')
    version = value.get('version')
    ledger.keys(value, ('version', 'profile', 'repository', 'engine_manifest_sha256',
        'files', 'python', 'model_assets', 'weight_shards_rehashed', 'resource_mode',
        *(('model_ctime_binding',) if 'model_ctime_binding' in value else ()),
        'require_hard_memory_limit', 'lock_path', 'quota_enforced', 'tls',
        *(('ingress_mode',) if version in range(2, len(SOURCES_BY_VERSION)) else ()),
        *(('tls_configuration',) if version in range(4, len(SOURCES_BY_VERSION)) else ()),
        *(('recovery_profiles', 'recovery_profile_policy') if version in range(12, len(SOURCES_BY_VERSION)) else ())))
    ledger.require(type(version) is int and version in range(1, len(SOURCES_BY_VERSION)) and
        value['profile'] == 'q4t-service-recovery-v'+str(version) and
        value.get('ingress_mode', 'nginx') in ('native', 'nginx') and
        value['resource_mode'] == 'process' and
        value['require_hard_memory_limit'] is False and value['weight_shards_rehashed'] is False and
        type(value['quota_enforced']) is bool and type(value['tls']) is bool,
        'invalid recovery profile')
    native = value.get('ingress_mode', 'nginx') == 'native'
    executables = EXECUTABLES if native else LEGACY_EXECUTABLES
    if version >= 17 and type(value['files']) is dict and 'bin/q4t-device-control' in value['files']:
        executables = (*executables, 'q4t-device-control')
    base = engine.verify(package/'engine', value['engine_manifest_sha256'])
    sources = SOURCES_BY_VERSION[version]
    if 'owned_cuda_mps_limit_mib' in base['settings']['profile']:
        sources = sorted(set(sources) | set(engine.OWNED_MPS_SOURCES))
    names = {*('bin/'+name for name in executables), *('source/'+name for name in sources),
             'gateway-policy.json', 'native-build.json'}
    if value.get('recovery_profiles') is not None:
        names |= {'profile-primary.json', 'profile-light.json'}
    if version in range(4, len(SOURCES_BY_VERSION)):
        ledger.require((value['tls_configuration'] is not None) == (native and value['tls']),
                       'TLS configuration and native mode differ')
    if value['tls'] and not (version in range(4, len(SOURCES_BY_VERSION)) and native):
        names |= {'certificate.pem', 'private-key.pem'}
    ledger.require(type(value['files']) is dict and value['files'].keys() == names,
                   'recovery source inventory changed')
    for name, wanted in value['files'].items():
        engine.regular(package/name)
        ledger.require((package/name).resolve().is_relative_to(package) and
                       engine.sha(package/name) == wanted, 'recovery file identity changed')
    if version >= 12:
        from tools.serve_recovery import profile_bundle
        profile_bundle.verify(package, value, base)
    ledger.require(base.get('version', 1) != 11 or version >= 10,
                   'managed capacity requires recovery profile v10')
    ledger.require(base['python'] == value['python'] and
        (package/'bin/q4t').read_bytes() == launcher(digest, value['python']['path']),
        'recovery launcher/interpreter changed')
    ledger.require(Path(value['lock_path']).is_absolute() and
                   Path(value['repository']).is_absolute(), 'invalid deployment paths')
    gateway = gateway_config_for(package, value, package)
    ledger.require(gateway['policy']['version'] < 4 or (version >= 9 and native),
                   'HTTP policy requires native transport profile v9')
    ledger.require(gateway['policy']['version'] < 5 or (version >= 11 and native),
                   'file HTTP policy requires native transport profile v11')
    ledger.require(gateway['backend_policy']['version'] < 4 or version >= 11,
                   'file client policy requires recovery profile v11')
    core_http.self_check_client(gateway['backend_policy'])
    ledger.require(value['quota_enforced'] == bool((version >= 8 and native) or
        binding.quota_enforced(gateway['backend_policy'])),
                   'quota gate differs from immutable client limits')
    model = Path(base['model_dir'])
    if reviewed_binding is not None:
        ledger.require('model_ctime_binding' not in value and
                       reviewed_binding['original_manifest'] == digest,
                       'content review belongs to another payload')
    check_assets(model, observed_assets(model, value, reviewed_binding))
    return value
