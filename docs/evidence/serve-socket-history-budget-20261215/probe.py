"""Link just the observation driver to the already checked native server archive."""
from pathlib import Path
import sys,hashlib,subprocess
work=Path(__file__).resolve().parent
stage=(work.parent/sys.argv[1]).resolve()
which=sys.argv[2]
src=work.parents[1]/'docs/evidence'/work.name/'probe.cpp'
# The selected archive already contains all native definitions. Reuse only
# its compile/link recipe here. Avoid reconfiguring the parent or writing to it.
obj=work/(which+'.o')
exe=work/(which+'-probe')
recipe=stage/'probe-unit.py' if stage==work else work.parents[1]/'docs/evidence'/stage.name/'probe-unit.py'
code=recipe.read_text()
code=code[:code.index('with ThreadPoolExecutor(max_workers=3)')]+"""objects=[unit('probe')]
"""+code[code.index("args=[]\nfor part in links['q4t']"):]
code=code.replace("dest=stage/(stem+'.o')","dest=obj").replace("(root/'tests')/(stem+'.cpp')","src").replace("part=stage/'http-tests'","part=exe").replace("stage=Path(__file__).resolve().parent","stage=stage")
code=code.replace("(overlay/'CMakeLists.txt').write_text(","if False:(overlay/'CMakeLists.txt').write_text(").replace("save(stage/'external.json',sorted(external))","assert sorted(external)==read(stage/'external.json')")
exec(code)
target=src.parent
with (target/(which+'.jsonl')).open('x') as out:subprocess.run([exe,*sys.argv[3:]],timeout=120,check=True,stdout=out)
print(which,sha(lib),sha(exe),sha(src),flush=True)
