"""Prepare the two-client query and asynchronous SDK matrix in a fresh work directory."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'serve-project-beta-20261220'
ROOT = HERE.parents[2]
pins = json.loads((HERE.parent/'serve-response-action-refusal-20261220/readback.json').read_bytes())
stage, archive = (Path(a).resolve(strict=True) for a in sys.argv[1:])
assert __debug__ and stage.parent == ROOT/'.q4t-work'
assert sha256(archive.read_bytes()).hexdigest() == pins['final_archive_sha256']
with tarfile.open(archive) as bundle:
    for path, pin in pins['files'].items():
        content = bundle.extractfile(path).read()
        assert sha256(content).hexdigest() == pin and (ROOT/path).read_bytes() == content
        target = stage/'client'/path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as out:
            out.write(content)


def adapt(name, *edits):
    source = (BASE/name).read_text()
    for old, new in edits:
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    if name == 'matrix.py':
        start = source.index('        api = openai.AsyncOpenAI(')
        end = source.index('\n\n\nasync def main', start)
        source = source[:start] + '\n'.join('    ' + s for s in source[start:end].split('\n')) + source[end:]
    compile(source, name, 'exec')
    with (stage/name).open('x') as out:
        out.write(source)


adapt('matrix.py',
      ('import json', 'import asyncio\nimport json'),
      ('record = RecordedResponses()', 'record = RecordedResponses()\n    record.structured()'),
      ('root, api, beta=beta,', 'root, api, beta=beta, structured=True,'),
      ('def exercise(', 'async def exercise('),
      ('with httpx.Client(', 'async with httpx.AsyncClient('),
      ('trust_env=False) as http, patch.object(module, "_read_revision", read):',
       'trust_env=False) as http:\n        with patch.object(module, "_read_revision", read):'),
      ('api = openai.OpenAI(', 'api = openai.AsyncOpenAI('),
      ('result = (instance.resume if step else instance.start)',
       'result = await (instance.resume_async if step else instance.start_async)'),
      ('def main():', 'async def main():'),
      ('data = exercise(', 'data = await exercise('),
      ('    main()', '    asyncio.run(main())'))
adapt('driver.py', ('serve-structured-phase-20261219', 'serve-response-action-refusal-20261220'))

for name in ('action.py', 'action.mjs', 'exercise.py'):
    source = (HERE/name).read_bytes()
    if name.endswith('.py'):
        compile(source, name, 'exec')
    with (stage/name).open('xb') as output:
        output.write(source)
