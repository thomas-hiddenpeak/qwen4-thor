"""Replay ordinary Chat job directories at published source versions."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-chat-answer-proof-20261220'
SOURCE = 'tools/examples/response_project_receipt.py'


def main():
    root = HERE.parents[2]
    assert Path.cwd().resolve() == root
    old = json.loads((PRIOR/'migration.json').read_bytes())
    with tempfile.TemporaryDirectory(dir=root/'.q4t-work') as work:
        work = Path(work)
        for name, commit in [('v1', '2218cb040f8c97d10b36ff04cd0ce14df7bd1853'),
                             ('before', '6b8b7dcb654dc7e13cf7b3418440953b1bcd7f77'),
                             ('v3', '595bb95f007dec5a9f307dae671ce45e006fa907')]:
            code = subprocess.check_output(['git', 'show', commit+':'+SOURCE])
            (work/(name+'.py')).write_bytes(code)
        legacy = runpy.run_path(str(PRIOR/'migration.py'))
        legacy['main'](work)
        rows = json.loads((work/'migration.json').read_bytes())
        assert [r['rows'] for r in rows] == [r['rows'] for r in old]

        # The historical quality control deliberately resumes in the old
        # program. Here we need to reopen the previous v3 with this reader.
        program = (PRIOR/'migration.py').read_text()
        assert program.count('states.append(step(start.resume))') == 1
        program = program.replace('states.append(step(start.resume))', 'states.append(step(resume.resume))')
        probe = work/'probe.py'
        probe.write_text(program)
        compare = runpy.run_path(str(probe))
        v3 = compare['load'](work/'v3.py')
        checks = []
        for test in ('tool-first', 'answer-first', 'final', 'typed', 'quality'):
            checks.append(compare['run'](work/test, v3, test))
        assert checks == old[2]['rows']
        rows.append(dict(name='main-v3', sha256=sha256((work/'v3.py').read_bytes()).hexdigest(), rows=checks))
        assert rows == json.loads((HERE/'migration.json').read_bytes())
    print('Four ordinary Chat application versions, 20 controls matched')


if __name__ == '__main__':
    main()
