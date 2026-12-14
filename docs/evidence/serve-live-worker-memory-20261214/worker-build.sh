set -eu
wr=$(dirname "$0")
le=docs/evidence/serve-live-address-space-20261214
cache=build/serve-observer-mov-release-20261213/primary/source/build/production/CMakeCache.txt
python3 -IB "$le/build.py" "$cache" "$wr/workers"
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -Iinclude -Isrc/service tests/live_worker_limits_test.cpp -o "$wr/limits"
"$wr/limits" > "$wr/limits.log" 2>&1
python3 -IB - "$wr" "$le" <<'PY'
from pathlib import Path
import hashlib,json,sys,shutil
d,previous=map(Path,sys.argv[1:])
record=json.loads((previous/'candidate.json').read_bytes())['binaries']
actual={}
for name in record:
    source=d/'workers/out'/name
    actual[name]=hashlib.sha256(source.read_bytes()).hexdigest()
    shutil.copy2(source,d/name)
(d/'workers.json').write_text(json.dumps(dict(binaries=actual,identical=(actual==record)),indent=2)+'\n')
print('workers', {k:v==record[k] for k,v in actual.items()})
PY
