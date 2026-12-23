"""Check local Markdown changes against two Git snapshots without a full site build."""
from io import BytesIO
import json
import posixpath
import re
import subprocess
from urllib.parse import quote, unquote, urlsplit

DAILY = re.compile(r'docs/log/(\d{4}-\d\d-\d\d)\.md')
LINK = re.compile(r'\]\(\s*(?:<([^>\n]+)>|([^\s()]+))(?:\s+["\'][^"\']*["\'])?\s*\)')
FENCE = re.compile(r' {0,3}(`{3,}|~{3,})')
HEADING = re.compile(r' {0,3}#{1,6}\s+(.+)')
ANCHOR = re.compile(r'<a\s+(?:id|name)=["\']([^"\']+)["\']', re.I)


def read_blobs(root, ref, names):
    """Batch only the changed documents, fragment targets or potential referrers."""
    if not names:
        return {}
    names = sorted(names)
    if any('\n' in name for name in names):
        raise ValueError('Unexpected newline in a document path')
    queries = ''.join(f'{ref}:{name}\n' for name in names).encode()
    stream = BytesIO(subprocess.check_output(
        ['git', 'cat-file', '--batch'], cwd=root, input=queries))
    blobs = {}
    for name in names:
        header = stream.readline()
        if header.endswith(b' missing\n'):
            continue
        _, kind, size = header.split()
        data = stream.read(int(size))
        if stream.read(1) != b'\n' or kind != b'blob':
            raise ValueError(f'Expected a document at {ref}:{name}')
        blobs[name] = data.decode('utf-8')
    return blobs


def prose_lines(body):
    """Ignore fenced examples when looking for links and published instructions."""
    fence = None
    for line in body.splitlines():
        if fence:
            if re.fullmatch(r' {0,3}' + fence[0] + '{%d,}' % len(fence) + r'\s*', line):
                fence = None
            continue
        opening = FENCE.match(line)
        if opening:
            fence = opening[1]
            continue
        yield line


def parse(name, body):
    """Local inline links, ATX headings and explicit anchors in project Markdown."""
    links, anchors = set(), set()
    for line in prose_lines(body):
        title = HEADING.fullmatch(line)
        if title:
            text = re.sub(r'\s+#+\s*$', '', title[1]).strip()
            text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
            slug = re.sub(r'[^\w -]', '', text.lower()).replace(' ', '-')
            anchor, suffix = slug, 0
            while anchor in anchors:
                suffix += 1
                anchor = f'{slug}-{suffix}'
            anchors.add(anchor)
        line = re.sub(r'(`+)[^`]*?\1', '', line)
        anchors.update(ANCHOR.findall(line))
        for wrapped, plain in LINK.findall(line):
            url = urlsplit(wrapped or plain)
            if url.scheme or url.netloc:
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
            links.add((target if url.path else name, unquote(url.fragment)))
    return links, anchors


def check_log(name, before, after):
    """Old entries, including line endings and historical mistakes, stay intact."""
    if before is None:
        return
    title, _, history = before.partition('\n')
    if (not history or after is None or not after.startswith(title + '\n') or
            not after.endswith(history)):
        raise ValueError(f'{name}: preserve existing daily log entries, prepend a correction')


def inbound(root, head, targets):
    """A title or file removal can break links in completely unchanged pages."""
    if not targets:
        return set()
    patterns = {posixpath.basename(target) for target in targets}
    patterns.update(quote(p) for p in list(patterns))
    # Evidence trees can pin every file as binary, including their Markdown.
    # Search committed Markdown as text in full and sparse checkouts alike.
    result = subprocess.run(['git', 'grep', '-alzF', '-f', '-', head, '--', '*.md'],
                            cwd=root, input='\n'.join(patterns).encode(), stdout=subprocess.PIPE)
    if result.returncode != 1:
        result.check_returncode()
    return {item.decode().removeprefix(head + ':') for item in result.stdout.split(b'\0') if item}


SDK_GUIDE = 'docs/SDK_METHOD_COMPATIBILITY.md'
SERVE_GOALS = 'docs/serve-master-goals-v2.json'


def check_client_links(root, head, paths):
    """An older delivery may still exist, so link existence alone is insufficient."""
    if SDK_GUIDE not in paths and SERVE_GOALS not in paths:
        return
    from tools.ci.client_handoff import FOLLOWUP, PACKAGE, PROJECT_TITLE

    current = read_blobs(root, head, {SERVE_GOALS, SDK_GUIDE})
    queue = json.loads(current.get(SERVE_GOALS, '{}')).get('execution_queue', {})
    lines = list(prose_lines(current.get(SDK_GUIDE, '')))
    for key, package in (('chat_responses_client_handoff', PACKAGE),
                         (FOLLOWUP.key, FOLLOWUP.package), (PROJECT_TITLE.key, PROJECT_TITLE.package)):
        rows = [line.rstrip().removesuffix('|').rsplit('|', 2) for line in lines
                if line.startswith(f'| `{package}` |')]
        if key not in queue:
            if rows:
                raise ValueError(f'{SDK_GUIDE}: unregistered client package {package}')
            continue
        row = queue[key]
        guide = 'docs/' + row['reader_delivery']
        readback = posixpath.join(posixpath.dirname(guide), 'readback.json')
        if (row['package'] != package or len(rows) != 1 or len(rows[0]) != 3
                or parse(SDK_GUIDE, rows[0][-2])[0] != {(guide, '')}
                or parse(SDK_GUIDE, rows[0][-1])[0] != {(readback, '')}):
            raise ValueError(f'{SDK_GUIDE}: update the delivery and readback links for {package} to {guide}')


def check(root, paths, base, head):
    check_client_links(root, head, paths)
    docs = {p for p in paths if p.endswith('.md')}
    if not docs:
        return
    before = read_blobs(root, base, docs)
    after = read_blobs(root, head, docs)
    added, removed, headings, outgoing = set(), {}, {}, {}
    for name in docs:
        if DAILY.fullmatch(name):
            check_log(name, before.get(name), after.get(name))
        old, previous = parse(name, before.get(name, ''))
        new, current = parse(name, after.get(name, ''))
        outgoing[name] = new
        headings[name] = current
        added.update((name, target, anchor) for target, anchor in new - old)
        if name not in after or previous - current:
            removed[name] = previous - current

    sources = inbound(root, head, removed)
    for name, body in read_blobs(root, head, sources - docs).items():
        outgoing[name] = parse(name, body)[0]
    for name in sorted(sources):
        for target, anchor in outgoing[name]:
            if target in removed and (target not in after or anchor in removed[target]):
                raise ValueError(f'{name}: restore or update link to {target}#{anchor}')

    if added:
        files = set(subprocess.check_output(
            ['git', 'ls-tree', '-rtz', '--name-only', head], cwd=root).decode().split('\0'))
        fragments = set()
        for name, target, anchor in sorted(added):
            if not (root / target).resolve().is_relative_to(root):
                raise ValueError(f'New link in {name} leaves the repository: {target}')
            if target != '.' and target not in files:
                raise ValueError(f'New link in {name} has no target: {target}')
            if (anchor and target.endswith('.md') and
                    not re.fullmatch(r'L\d+(?:-L\d+)?', anchor)):
                fragments.add((name, target, anchor))
        missing = {target for _, target, _ in fragments} - headings.keys()
        for name, body in read_blobs(root, head, missing).items():
            headings[name] = parse(name, body)[1]
        for name, target, anchor in sorted(fragments):
            if anchor not in headings[target]:
                raise ValueError(f'{name}: no heading or anchor at {target}#{anchor}')
    print(f'Documentation: {len(docs)} changed Markdown files, {len(added)} new local '
          f'link targets, {len(sources)} potential referrers checked', flush=True)
