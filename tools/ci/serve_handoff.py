"""Read the Serve handoff at one Git commit without launching or updating a service."""
import argparse
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.ci.client_handoff import PROJECT_TITLE, delivery_pair, followup_delivery, pinned_delivery
from tools.ci.release_evidence import GOALS, Snapshot, deployment_conditions, digest, publication, receipts
from tools.serve_audit.refresh_release_handoff import checked_plan, day_readiness, verify_registration
from tools.serve_service.package import decode_metadata

STATUS = 'docs/STATUS.md'


def operator_record(ledger, record, read):
    """Attach a later, tracked operator receipt without rewriting the issuance."""
    queue = ledger['execution_queue']
    operator = queue.get('current_soak_operator') or {}
    if 'supplement' not in operator:
        return record
    ref = operator['supplement']
    if 'day' in record or not re.fullmatch(r'evidence/[a-z0-9-]+/day[.]json', ref):
        raise ValueError('Expected a separate managed plan for this issuance')
    raw = read('docs/'+ref)
    if hashlib.sha256(raw.encode()).hexdigest() != digest(operator['supplement_sha256']):
        raise ValueError('Managed day receipt differs from the queue')
    day = decode_metadata(raw)
    pub = record['publication']
    task, = (r for r in ledger['tasks'] if r['id'] == 'Q03')
    native = task['current_native_day_handoff']
    hours = (day.get('hours_executed'), operator.get('hours_run'),
             task['current_day_handoff'].get('hours_run'), native.get('hours_executed'))
    # This supplement issues a plan. Elapsed time requires a separate run receipt.
    if any(type(value) is not int or value != 0 for value in hours):
        raise ValueError('Q03 hours must match the unexecuted day receipt')
    if (day['format'] != 'q4t-managed-soak-v1' or
            day['registration'] != queue['registration'] or
            day['publication'] != pub or day['approval'] != record['approval_sha256'] or
            day['package'] != dict(manifest_sha256=pub['primary']) or
            not day_readiness(day)['checked'] or day['day_owned_by'] != 'user' or
            operator['owned_by'] != 'user' or day['model_starts'] != 0 or
            day['business_requests'] != 7250 or day['first_hour_business'] != 304 or
            day['audio_pairs'] != 25 or day['styles'] != ['fast', 'slow']):
        raise ValueError('Managed day receipt does not bind the registered primary and workload')
    if (native['revision'] != pub['publication_revision'] or
            native['plan_sha256'] != digest(day['plan_sha256']) or
            native['package'] != day['package'] or native['owner'] != 'user' or
            native['source'] != day['source'] or
            native['supplement'] != ref):
        raise ValueError('Q03 native operator differs from its supplement')
    return dict(record, day=day)


def private_day(day, installed):
    """Resolve only project-relative files under the original private workspace."""
    path = Path(day['plan'])
    if (path.parts[:1] != ('.q4t-work',) or '..' in path.parts or path.name != 'plan.json'):
        raise ValueError('Expected a private managed plan')
    path = installed.resolve(strict=True).parent/path
    if path.resolve(strict=True) != path:
        raise ValueError('Linked managed plan')
    local = dict(day, plan=str(path), package=dict(day['package'],
                 package=str((installed/'service').resolve(strict=True))))
    for name, field in [('operator', 'operator_sha256'), ('handoff.json', 'handoff_sha256')]:
        target = path.parent/name
        if (target.is_symlink() or not target.is_file() or
                (name == 'operator' and not os.access(target, os.X_OK)) or
                hashlib.sha256(target.read_bytes()).hexdigest() != digest(day[field])):
            raise ValueError('Managed operator or instructions changed')
    _, plan = checked_plan(local)
    if (plan['managed']['publication'] != day['publication'] or
            plan['managed']['approval'] != day['approval'] or
            plan['managed']['format'] != day['format'] or
            plan['managed']['qualification'] != day['qualification']):
        raise ValueError('Private managed plan belongs to another registration')
    return local


def check_identity(ledger, record):
    """Check current pointers only. Historical and candidate identities may differ."""
    queue = ledger['execution_queue']
    pair = publication(record)
    pub = record['publication']
    revision = pub['publication_revision']
    ref = queue['registration']
    delivery, = (r['latest_release'] for r in ledger['tasks'] if r['id'] == 'Q02')
    expected = dict(revision=revision, state=pub['desired'], evidence=ref,
                    primary_manifest_sha256=pair['primary'],
                    fallback_manifest_sha256=pair['fallback'],
                    binary_sha256=digest(pub['engine']), new_gpu_starts=pub['model_starts'])
    if any(delivery.get(k) != v for k, v in expected.items()):
        raise ValueError('Q02 latest_release differs from the registration receipt')
    if 'registered_revision' not in queue['bounded_next'] or 'tracks' not in queue['bounded_next']:
        raise ValueError('Expected a revisioned bounded queue. Inspect earlier receipts separately.')
    if (queue['registered_baseline'] != revision or
            queue['bounded_next']['registered_revision'] != revision):
        raise ValueError('Queue and registration revisions differ')
    upcoming = queue.get('next_integrated_release') or {}
    if (upcoming.get('state') == 'not_scheduled' and
            upcoming.get('registered_parent', revision) != revision):
        raise ValueError('Next release queue refers to a different registered parent')
    soak = queue.get('current_soak_operator')
    if soak and (soak['publication_revision'] != revision or soak['receipt'] != ref):
        raise ValueError(f"Long-run handoff rev{soak['publication_revision']} or its receipt "
                         f"does not match registered rev{revision}")
    if soak and 'hours_run' in soak:
        operator, = (r['current_day_handoff'] for r in ledger['tasks'] if r['id'] == 'Q03')
        for field, key in (('revision', 'publication_revision'), ('receipt', 'receipt'),
                           ('owner', 'owned_by'), ('hours_run', 'hours_run')):
            if operator[field] != soak[key]:
                raise ValueError(f'Q03 disagrees with the operator handoff on {field}')
        # Older queues (e.g. rev774) did not duplicate the plan digest.
        plan = digest(record['day']['plan_sha256'])
        if operator['plan_sha256'] != plan or soak.get('plan_sha256', plan) != plan:
            raise ValueError('Q03 plan differs from the registered plan')
    for row in queue.get('conditional_deployment_blockers', []):
        if row.get('package_status') == 'observed_on_installed_pair':
            if row['observed_packages'] != pair or row['observed_on_revision'] != revision:
                raise ValueError('Deployment observation belongs to another revision or pair')
    return pub


def check_summary(text, pub, ref):
    """Also check the first match consumed by existing Python and Node fixtures."""
    revision = str(pub['publication_revision'])
    first = re.search(r'默认\s*rev([0-9]+)', text)
    if not first or first[1] != revision:
        seen = 'rev' + first[1] if first else 'no revision'
        raise ValueError(f'STATUS readers see {seen}, receipt says rev{revision}')
    title = '## 当前实际默认\n'
    end = '## 全部任务进展与剩余缺口\n'
    if text.count(title) != 1 or text.count(end) != 1:
        raise ValueError('Expected one current registration and one task section')
    start = text.index(title)
    stop = text.index(end)
    block = text[start:stop]
    if not start <= first.start() < stop or f']({ref})' not in block:
        raise ValueError('First version and receipt must belong to the current handoff')
    for label, key in (('主服务包清单', 'primary'), ('回退服务包清单', 'fallback'),
                       ('默认引擎', 'engine')):
        if f"| {label} | `{pub[key]}` |" not in block:
            raise ValueError(f'STATUS identity differs for {key}')


def add_evidence_ages(repo, view, as_of):
    """Age of the last first-parent change to each referenced proof, never a delivery SLA."""
    if as_of.utcoffset() is None:
        raise ValueError('Use an observation time with a UTC offset')
    commit = view['commit']
    if as_of.timestamp() < int(repo.git('show', '-s', '--format=%ct', commit)):
        raise ValueError('Observation predates the chosen commit')
    shallow = repo.git('rev-parse', '--is-shallow-repository').strip() == b'true'
    view['observed_at'] = as_of.isoformat()
    view['shallow_history'] = shallow
    for item in view['deployment_conditions']:
        ages = {}
        for path in item['evidence']:
            # A shallow boundary may look like the first introduction of a file.
            ages[path] = None
            if shallow:
                continue
            result = repo.git('log', '-1', '--first-parent', '--no-renames',
                              '--format=%H %ct', commit, '--', path).split()
            if result:
                sha, timestamp = result
                age = int(as_of.timestamp()) - int(timestamp)
                if age >= 0:
                    ages[path] = dict(commit=sha.decode(), seconds=age)
        item['evidence_age'] = ages


def observe_soak_space(day, operator, primary, installed):
    """Measure the registered output filesystem, independently of the issue-time sample."""
    from tools.serve_soak.evidence import DISK_RESERVE_BYTES

    if not operator or 'hours_run' not in operator or not day:
        raise ValueError('No verified Q03 day plan for this registration')
    day_readiness(day)
    if 'supplement' in operator:
        day = private_day(day, installed)
    required = day['minimum_evidence_free_bytes']
    if type(required) is not int or required != DISK_RESERVE_BYTES:
        raise ValueError('Day evidence reserve differs from the local space check')
    path = Path(day['plan'])
    if not path.is_absolute() or path.name != 'plan.json' or not path.is_file() or (
            path.resolve(strict=True) != path):
        raise ValueError('Expected the original regular day plan at its registered path')
    _, plan = checked_plan(day)
    package = dict(package=str((installed / 'service').resolve(strict=True)),
                   manifest_sha256=primary)
    if (plan['profile'] != 'day' or plan['day_run_owner'] != operator['owned_by'] or
            plan['source_commit'] != day['source'] or
            plan['package'] != package or day['package'] != package):
        raise ValueError('Day plan does not match its registered owner, source or primary')
    free = shutil.disk_usage(path.parent).free
    return dict(observed_at=datetime.now(timezone.utc).isoformat(),
                required_free_bytes=required, observed_free_bytes=free,
                shortfall_bytes=max(0, required - free), meets_reserve=free >= required)


def deployment_counts(conditions, *, has_mapping):
    """Count package states and source cases separately after validating the mapping."""
    states = ('source_qualified_not_in_registered_pair', 'observed_on_installed_pair',
              'requires_package_review')
    by_status = {state: sum(row.get('package_status') == state for row in conditions)
                 for state in states}
    # Historical snapshots can have no status or predate the case mapping.
    by_status['other'] = len(conditions) - sum(by_status.values())
    mapping = None
    if has_mapping:
        groups = [row['source_cases'] for row in conditions if 'source_cases' in row]
        mapping = dict(conditions=len(groups), other_conditions=len(conditions) - len(groups),
                       issues=sum(len(group) for group in groups),
                       receipts=len({path for group in groups for path in group.values()}))
    return dict(total=len(conditions), by_status=by_status, source_mapping=mapping)


def deployment_summary(view):
    # Never render arbitrary status strings, Issue labels or paths in the CI summary.
    counts = view['deployment_counts']
    states = counts['by_status']
    text = (f"部署条件共 {counts['total']} 项。"
            f"源码已验但登记双包未含 {states['source_qualified_not_in_registered_pair']} 项，"
            f"在登记双包观察到 {states['observed_on_installed_pair']} 项，"
            f"需重新核包 {states['requires_package_review']} 项，其他 {states['other']} 项。"
            "观察记录也可能是限制。")
    mapping = counts['source_mapping']
    if mapping is None:
        return text + "此版未登记来源映射，涉及的 Issue 和回执数未知。"
    return (text + f"其中 {mapping['conditions']} 项关联 {mapping['issues']} 个待随包验证的 Issue，"
            f"对应 {mapping['receipts']} 份不同的来源回执。另查其余 {mapping['other_conditions']} 项条件。")


def snapshot(root, ref, *, check=False, installed=None, soak_space=False):
    if soak_space and installed is None:
        raise ValueError('--soak-space requires --installed BUILD')
    repo = Snapshot(root)
    commit = repo.git('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()

    def read(name):
        oid = repo.files(commit, [name]).get(name)
        if not oid:
            raise ValueError(f'No tracked handoff input at {commit}: {name}')
        return repo.git('cat-file', 'blob', oid.decode()).decode()

    ledger = decode_metadata(read(GOALS))
    queue = ledger['execution_queue']
    receipt = queue['registration']
    if not receipt.startswith('evidence/') or not receipt.endswith('/issued.json'):
        raise ValueError('Expected a project issuance receipt')
    record = decode_metadata(read('docs/' + receipt))
    record = operator_record(ledger, record, read)
    pub = check_identity(ledger, record)
    warning = None
    try:
        check_summary(read(STATUS), pub, receipt)
    except ValueError as error:
        if check:
            raise
        warning = str(error)
    if installed is not None:
        verify_registration(installed, pub, stopped_handoff=True)

    scope = queue['bounded_next']
    pending = deployment_conditions(queue, record, lambda path: repo.read(commit, path))
    proof_paths = set(receipts(pending))
    missing = proof_paths - repo.files(commit, proof_paths).keys()
    if missing:
        raise ValueError(f'Untracked deployment evidence: {sorted(missing)}')
    changes = [dict(condition=p['condition'], remaining=p.get('remaining'),
                    package_status=p.get('package_status'), evidence=sorted(set(receipts(p))))
               for p in pending]
    for row, item in zip(pending, changes):
        if 'source_cases' in row:
            item['source_cases'] = row['source_cases']
    tracks = [{key: t[key] for key in ('task', 'level', 'depends_on', 'estimate',
                                       'blocks', 'user_window') if key in t}
              for t in scope['tracks']]
    view = dict(commit=commit, goal=ledger['goal_state'], receipt='docs/' + receipt,
                publication=pub, installed_checked=installed is not None, summary_warning=warning,
                standalone_client=delivery_pair(repo, commit, queue),
                tool_followup_client=followup_delivery(repo, commit, queue),
                project_title_client=pinned_delivery(repo, commit, queue, PROJECT_TITLE),
                remaining={r['id']: r['remaining_required'] for r in ledger['tasks']
                           if r.get('remaining_required')},
                deferred=scope.get('deferred_by_user', []), tracks=tracks,
                independent=scope.get('independent_work'), deployment_conditions=changes,
                deployment_counts=deployment_counts(changes, has_mapping='source_condition_version' in queue),
                next_release=queue.get('next_integrated_release'),
                long_run=queue.get('current_soak_operator'))
    if soak_space:
        view['soak_space'] = observe_soak_space(
            record.get('day'), view['long_run'], pub['primary'], installed)
    return view


def release_conditions(view):
    """Extra conditions on the next release can exist without a pending package."""
    release = view['next_release'] or {}
    return {name: item for name, item in release.items()
            if isinstance(item, dict) and item.get('condition')}


def optional_clients(view):
    for key, label in (('tool_followup_client', '工具续答'), ('project_title_client', '项目标题与引用')):
        if row := view.get(key):
            yield label, row


def client_summary(view):
    pair = view['standalone_client']
    if pair is None:
        return '独立客户端 · 旧快照未核对双版本记录'
    extra = ''
    for label, row in optional_clients(view):
        state = '与当前文件一致' if row['matches_tree'] else '构建需原提交'
        extra += f" · {label} {row['sha256'][:12]}（{row['files']} 个文件，{state}）"
    return (f"独立客户端 · 当前 {pair['current']['sha256'][:12]} · "
            f"回退 {pair['previous']['sha256'][:12]} · {pair['files']} 个文件 · "
            "已核对 Git 记录，未读取独立包实物" + extra)


def job_summary(view):
    # Keep PR-supplied narrative and links out of the rendered Markdown.
    revision = view['publication']['publication_revision']
    return (f"### Serve 交接核对通过 · rev{revision}\n\n"
            f"仍有剩余工作的任务 {len(view['remaining'])} 项，"
            f"条件性部署记录 {len(view['deployment_conditions'])} 项，"
            f"下次发行单列条件 {len(release_conditions(view))} 项。\n\n"
            f"{deployment_summary(view)}\n\n"
            f"{client_summary(view)}\n\n"
            "核对范围为拟合入的 Git 快照。设备现状和业务验收另查对应回执。\n\n")


def describe_track(item):
    """Show dependencies and impact together. A pause does not erase the estimate."""
    level = item.get('level')
    if type(level) is int:
        label = f'L{level}'
    else:
        label = {'human': '人工复核', 'operator': '用户执行'}.get(level, level)
    print('-', label or '级别未记录', '·', item['task'])
    if item.get('user_window'):
        print('  窗口 ·', item['user_window'])
    dependencies = item.get('depends_on') or []
    if isinstance(dependencies, str):
        dependencies = [dependencies]
    for dependency in dependencies:
        print('  依赖 ·', dependency)
    if item.get('blocks'):
        print('  影响 ·', item['blocks'])
    if item.get('estimate'):
        print('  预计 ·', item['estimate'])


def describe(view):
    pub = view['publication']
    print(f"{view['commit'][:12]} · Serve {view['goal']} · 登记 rev{pub['publication_revision']}"
          f" · 登记时 {pub['desired']} · " +
          ('已核对本机停止态登记' if view['installed_checked'] else '未读取在机状态'))
    print(view['receipt'])
    print(client_summary(view))
    if pair := view['standalone_client']:
        print('  当前说明 ·', pair['current']['guide'])
        print('  回退说明 ·', pair['previous']['guide'])
    for label, row in optional_clients(view):
        print('  ' + label + ' ·', row['guide'], '· 源码', row['source_commit'])
    if view['summary_warning']:
        print('警告 ·', view['summary_warning'])
    print('列有剩余工作的任务 ·', ' '.join(view['remaining']))
    print('暂缓 ·', ', '.join(view['deferred']))
    print('可并行 ·', view['independent'])
    print(deployment_summary(view))
    release = view['next_release'] or {}
    print('综合发行 ·', release.get('state', '未知'), release.get('gate', ''))
    for name, item in release_conditions(view).items():
        print('- 下次发行 ·', name, '·', item.get('status', '未知'), '·', item['condition'])
        if item.get('dependency'):
            print(' ', item['dependency'])
    for item in view['deployment_conditions']:
        print('-', item['condition'], item['package_status'])
        if 'source_cases' in item:
            print('  来源 Issue ·', ' '.join('#' + issue for issue in item['source_cases']))
        print(' ', item['remaining'])
        for path, age in item.get('evidence_age', {}).items():
            label = '未知' if age is None else f"{age['seconds'] // 60} 分钟"
            print('  回执最近变更距观察时刻 ·', label, path)
    print('需单独满足的保证 ·', len(view['tracks']), '项')
    for item in view['tracks']:
        describe_track(item)
    day = view['long_run'] or {}
    print('长稳 ·', day.get('owned_by', '未知'), '· 已记录小时', day.get('hours_run', '未知'))
    if space := view.get('soak_space'):
        state = '达到空间门槛' if space['meets_reserve'] else '空间不足'
        print(f"长稳证据目录 · {state} · {space['observed_at']} · "
              f"可用 {space['observed_free_bytes']:,} 字节 · "
              f"要求 {space['required_free_bytes']:,} 字节 · "
              f"缺口 {space['shortfall_bytes']:,} 字节")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ref', default='HEAD', help='Resolve once, ignoring uncommitted edits')
    parser.add_argument('--check', action='store_true', help='Reject a stale reader or summary')
    parser.add_argument('--installed', type=Path, metavar='BUILD',
                        help='Also verify the local stopped deployment, read only')
    parser.add_argument('--soak-space', action='store_true',
                        help='With --installed, check the day output disk now. Exit 1 if low')
    parser.add_argument('--as-of', type=datetime.fromisoformat, metavar='ISO_TIME',
                        help='Measure receipt ages on the selected first-parent history')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        view = snapshot(ROOT, args.ref, check=args.check, installed=args.installed,
                        soak_space=args.soak_space)
        if args.as_of:
            add_evidence_ages(Snapshot(ROOT), view, args.as_of)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
    else:
        describe(view)
    if args.soak_space and not view['soak_space']['meets_reserve']:
        raise SystemExit(1)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if args.check and args.ref == 'HEAD' and summary and os.environ.get('GITHUB_ACTIONS') == 'true':
        with Path(summary).open('a', encoding='utf-8') as stream:
            stream.write(job_summary(view))


if __name__ == '__main__':
    main()
