"""Offline Thor oracle for the actual native pair, including original SDK records."""
from copy import deepcopy
from pathlib import Path
import json
import os
import shutil
import stat
import sys
import tempfile

if not __debug__:
    raise RuntimeError('Assertions required')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from control_kit import run, sha
from tools.serve_recovery import (profile_contract, profile_duplex_reuse,
                                  profile_evidence, profile_record, profile_requests)

DOCS = ROOT/'docs/evidence'
REVIEW = DOCS/'native-live-proof-20261228/review.json'
PAIR = DOCS/'native-release-pair-20261228'
ROLES = ('primary', 'fallback')
NAMES = ('primary', 'light')


def read(path):
    return json.loads(path.read_bytes())


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def confirm_requests(directory, fresh):
    fixed = profile_requests.requests()
    follow = deepcopy(fixed['tool'])
    follow['tool_choice'] = 'none'
    follow['messages'] += [fresh['tool_call']['choices'][0]['message'], fresh['tool_reply']]
    media = profile_evidence.media_request((ROOT/profile_evidence.MEDIA_FILE).read_bytes())
    for label, payload in [('schema', fixed['schema']), ('call', fixed['tool']),
                           ('result', follow), ('embedding', fixed['embedding']),
                           ('media', media)]:
        assert read(directory/(label+'-input.json')) == payload


def contents(path):
    files = {}
    for item in path.rglob('*'):
        info = item.lstat()
        assert info.st_uid == os.getuid() and not info.st_mode & 0o077
        if stat.S_ISDIR(info.st_mode):
            continue
        assert info.st_nlink == 1 and stat.S_ISREG(info.st_mode)
        files[str(item.relative_to(path))] = sha(item)
    return files


def confirm(pair, receipt, cap, live, app, bases):
    review = read(REVIEW)
    original = read(PAIR/'host.json')['images']
    assert not any(receipt[key] for key in ('model_actions','deployment_authorized','managed_service_accepted'))
    assert receipt['forward_sha256'] != receipt['reverse_sha256']
    actual = contents(pair)
    for role, base in zip(ROLES, bases, strict=True):
        d = pair/role
        engine = d/'engine'
        result = receipt[role]
        service = read(d/'manifest.json')
        payload = read(engine/'manifest.json')
        old = read(base/'manifest.json')
        decision = read(engine/'acceptance.json')
        source = read(PAIR/'source.json')['roles'][role]
        assert result['manifest_sha256'] == sha(d/'manifest.json')
        assert result['engine_manifest_sha256'] == service['engine_manifest_sha256'] == sha(engine/'manifest.json')
        assert result['decision_sha256'] == sha(engine/'acceptance.json')
        assert decision['source_commit'] == source['source']
        assert decision['source_tree_sha256'] == source['tree_sha256']
        assert decision['business_review_sha256'] == sha(REVIEW)
        assert not decision['deployment_authorized'] and not payload['managed_service_accepted']
        assert service['version'] == 29 and payload['version'] == 12
        assert 'python' not in service and not {'python','hosted_shell'}.intersection(payload)
        assert payload['settings'] == read(base/'engine/manifest.json')['settings']
        assert payload['live_workers'] == original[role]['live_workers']
        assert sha(d/'images.json') == service['images_sha256'] == review['images'][role]['images_sha256']
        assert result['interruption_profiles'] == 3
        for key in ('engine/client-policy.json','gateway-policy.json'):
            assert sha(d/key) == sha(base/key)
        binary = d/'bin/q4t'
        if 'control_binding_sha256' in review:
            bound = REVIEW.parent/'binding.json'
            assert sha(bound) == review['control_binding_sha256']
            current = read(bound)['files'][role]['current']
            programs = read(DOCS/'native-transition-20261228/host.json')['control_build']
            assert len(programs) == 7 and sha(binary) == programs['q4t']
            assert all(sha(d/'bin'/k) == current['bin/'+k] == v for k, v in programs.items())
        else:
            assert sha(binary) == original[role]['control']['files']['bin/q4t']
        for component, digest in service['files'].items():
            assert sha(d/component) == digest
        for component, digest in payload['files'].items():
            assert sha(engine/component) == digest
        check = json.loads(run(binary,'service','verify-profiles','--package',d,
                               '--manifest-sha256',result['manifest_sha256'],
                               '--model-dir',payload['model_dir']))
        assert not check['launch_authorized'] and not check['model_actions'] and not check['business_requalified']
        assert check['capacity_qualification'] == result['registry_sha256'] == check['registry_sha256']
        registry = service['recovery_profiles']
        profile_contract.validate(registry)
        for name in NAMES:
            filename = 'profile-'+name+'.json'
            path = d/filename
            source = profile_record.read(base/filename)
            v = read(path)
            assert v['profile'] == name and v['format']=='q4t-profile-business-native-v1'
            assert v['reused_business']['previous'] == sha(base/filename) == old['files'][filename]
            assert v['reused_business']['previous_manifest_sha256'] == sha(base/'manifest.json')
            assert v['reused_business']['capacity_sha256'] == sha(cap) == review['capacity_sha256']
            assert v['images_sha256'] == result['images_sha256']
            for key in ('capacity','configuration','startup_memory','environment','capabilities'):
                assert v[key] == read(cap)[role]['profiles'][name][key]
            assert v['identity'] == registry['identity'] == read(cap)[role]['identity']
            assert v['capacity'] == source['capacity'] == registry['profiles'][name]
            computed = profile_contract.qualification(name, v['capacity'],v['identity'],
                v['capabilities'],v['configuration'],v['startup_memory'],sha(path))
            assert computed == check[name]['qualification'] == registry['qualifications'][name]
            observed = v['business']
            retained = v['reused_business']['retained']
            fresh = read(app/role/name/'fresh.json')
            confirm_requests(app/role/name, fresh)
            assert len(retained) == 16 and len(fresh) == 7
            assert set(observed) == set(retained) | fresh.keys() | {'live'}
            assert all(observed[k] == source['business'][k] for k in retained)
            assert all(observed[k] == fresh[k] for k in fresh)
            rtc = live/role/name
            assert observed['live']['workers'] == payload['live_workers']
            assert observed['live']['observation'] == dict(read(rtc/'observation.json'),
                                                             interruption=read(rtc/'interruption.json'))
            hashes = dict(observed['live']['evidence_sha256'])
            voice = 'prompt-voice-capacity.json'
            assert hashes.pop(voice) == source['business']['live']['evidence_sha256'][voice]
            assert all(sha(rtc/k)==h for k,h in hashes.items())
            observed['realtime_duplex'] = profile_duplex_reuse.unpack_text(observed['realtime_duplex'])
            profile_evidence.business(observed, v['identity'], v['capacity'], v['capabilities'])
    return actual


def check(tool, cap, live, app, primary, fallback, old, reserve, pair, report):
    cases = []
    review = read(REVIEW)
    with tempfile.TemporaryDirectory(dir=report.parent) as name:
        work = Path(name)
        trial = work/'new'
        args = [tool, 'stage-pair', sha(REVIEW), REVIEW, cap, live, app, primary, fallback,
                old, reserve, trial]
        receipt = json.loads(run(*args))
        files = confirm(pair, receipt, cap, live, app, (old,reserve))
        assert files == contents(trial)
        run(*args, ok=False)
        assert files == contents(trial)
        cases.append('existing')
        shutil.rmtree(trial)

        def refuse(label, command):
            run(*command, ok=False)
            assert not os.path.lexists(trial)
            cases.append(label)
            temp = trial.with_suffix('.partial')
            if temp.exists():
                shutil.rmtree(temp)

        for key, index in [('live',5), ('images',7), ('base',9)]:
            cmd = args.copy()
            cmd[index:index+2] = reversed(cmd[index:index+2])
            refuse('swapped-'+key,cmd)
        refuse('pin',args[:2]+['0'*64]+args[3:])
        refuse('wrong-capacity',args[:4]+[REVIEW]+args[5:])
        refuse('repeated-engine',args[:8]+[primary]+args[9:])
        alias = work/'alias'
        alias.symlink_to(trial)
        refuse('destination-symlink',args[:-1]+[alias])
        assert alias.is_symlink()
        alias.unlink()
        alias.symlink_to(work)
        refuse('parent-symlink',args[:-1]+[alias/'new'])
        alias.unlink()
        (work/'manifest.json').touch()
        refuse('publication-parent',args)
        (work/'manifest.json').unlink()
        spec = work/'review.json'
        copied = work/'captures'
        for which, directory in [('live',live),('application',app)]:
            dest = copied/which
            shutil.copytree(directory/'lease', dest/'lease')
            for row in review[which]['rows']:
                part = Path(row['role'])/row['profile']
                (dest/part).mkdir(parents=True)
                for key in row['files']:
                    shutil.copyfile(directory/part/key,dest/part/key)
        cmd = args[:3]+[spec,cap,copied/'live',copied/'application']+args[7:]
        shutil.copyfile(REVIEW,spec)
        assert json.loads(run(*cmd)) == receipt
        assert contents(trial) == files
        shutil.rmtree(trial)

        def changed(label, edits):
            doc = deepcopy(review)
            edits(doc)
            put(spec,doc)
            refuse(label,cmd[:2]+[sha(spec)]+cmd[3:])

        changed('duplicate-lease',lambda doc: doc['application'].update(lease=doc['live']['lease']))
        changed('partial-lease',lambda doc: doc['live']['lease'].update(released=False))
        changed('short-role',lambda doc: doc['live']['rows'].pop())
        changed('unreviewed-source',lambda doc: doc['sources']['primary']['options'].update(LEGACY_SHELL='ON'))
        changed('legacy-engine',lambda doc: doc['sources']['primary']['options'].update(XGRAMMAR='OFF'))
        changed('retained',lambda doc: doc['retained'].pop())
        changed('wrong-owner',lambda doc: doc['live']['rows'][0].update(pid=1))
        changed('changed-order',lambda doc: doc['application']['rows'].reverse())
        changed('deployment',lambda doc: doc.update(deployment_authorized=True))

        def raw(label, group, filename, edit):
            file = copied/group/'primary/primary'/filename
            original = file.read_bytes()
            entry = json.loads(original)
            edit(entry)
            put(file,entry)
            changed(label,lambda doc: doc[group]['rows'][0]['files'].update({filename:sha(file)}))
            file.write_bytes(original)

        raw('media-close','live','observation.json',lambda v:v.update(session_closed=False))
        raw('rtc-create','live','observation.json',lambda v:v.update(media_created=503))
        raw('wrong-answer','live','core-after.wire',lambda v:v['choices'][0]['message'].update(content='0'))
        raw('interruption-owner','live','interruption.json',lambda v:v['sdk'].update(other=200))
        raw('legacy-error','live','interruption.json',lambda v:v['sdk']['error'].update(code='background_execution_interrupted'))
        raw('double-terminal','live','interruption.json',lambda v:v['sdk']['replay'].append('response.failed'))
        raw('old-arguments','application','observed-args.json',
            lambda v:v.__setitem__(v.index('--live-worker-sha256')+1,'0'*64))
        raw('tool-reply','application','fresh.json',lambda v:v['tool_reply'].update(tool_call_id='other'))
        raw('tool-record','application','fresh.json',lambda v:v['tool_source'].update(content='changed'))
        raw('schema-http','application','schema-output.json',lambda v:v.update(status=400))
        raw('schema-strict','application','schema-input.json',
            lambda v:v['response_format']['json_schema'].update(strict=False))
        raw('tool-choice','application','call-input.json',lambda v:v.update(tool_choice='auto'))
        raw('follow-choice','application','result-input.json',lambda v:v.update(tool_choice='required'))
        raw('follow-base','application','result-input.json',
            lambda v:v['messages'][0].update(content='different'))
        raw('follow-assistant','application','result-input.json',
            lambda v:v['messages'][1]['tool_calls'][0].update(id='other'))
        raw('follow-tool','application','result-input.json',
            lambda v:v['messages'][2].update(content='{}'))
        raw('follow-order','application','result-input.json',lambda v:v['messages'].reverse())
        raw('embedding-dimensions','application','embedding-input.json',
            lambda v:v.update(dimensions=64))
        raw('video-input','application','media-input.json',lambda v:v.update(input=[]))
        raw('capacity','application','configuration.wire',lambda v:v['runtime'].update(mtp_enabled=False))
        raw('wrong-capabilities','application','capabilities.json',lambda v:v.update(model='other'))
        raw('leftover','application','cleanup.json',lambda v:v.update(remaining=[1]))
        raw('quota','application','quota.json',lambda v:v.update(entries=1))
        raw('not-drained','live','final-drained.json',lambda v:v.update(q4t_active_chats=1.0))
        raw('changed-port','application','plan.json',lambda v:v.update(port=1))
        raw('app-recording','application','configuration.wire',
            lambda v:v['application_state'].update(live_recordings=True))
        raw('foreign-engine','live','plan.json',lambda v:v.update(binary_sha256='0'*64))
        raw('wrong-starts','live','result.json',lambda v:v['counts'].update(starts=2))
        raw('pid','application','model-identity.json',lambda v:v.update(pid=2))
        assert contents(pair)==files
        assert not report.exists()
        put(report,dict(tool=sha(tool),review=sha(REVIEW),receipt=receipt,files=len(files),
                        independently_rebuilt=True,verified_profiles=4,rejected=cases))
        print('Verified',len(files),'private files twice, both dispatchers, four records,',len(cases),'rejections')


if __name__=='__main__':
    os.umask(0o077)
    args = sys.argv[1:]
    if args[:1] == ['--rebound']:
        REVIEW = DOCS/'native-control-rebind-20261228/review.json'
        assert sha(REVIEW) == 'cb57b491e3c3f4da02e1bf32bdaea5662e2e88d368b37eeffe18b5376fc17f37'
        args = args[1:]
    check(*(Path(arg).resolve() for arg in args))
