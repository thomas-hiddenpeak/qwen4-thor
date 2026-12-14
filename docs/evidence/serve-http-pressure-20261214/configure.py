import re,sys,subprocess
from pathlib import Path
b=Path(__file__).parent
source=b.parent/'serve-observer-mov-release-20261213/primary/source/build/production/CMakeCache.txt'
opts=[line for line in source.read_text().splitlines() if re.match('^(Q4T_|FETCHCONTENT_SOURCE_DIR_Q4T_).+:(BOOL|PATH|FILEPATH|UNINITIALIZED)=',line)]
assert all('NOTFOUND' not in opt for opt in opts)
dest=b/'configured'
subprocess.run(['cmake','-S','.','-B',dest,'-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_CXX_COMPILER=/usr/bin/g++-14','-DCMAKE_CUDA_HOST_COMPILER=/usr/bin/g++-14','-DFETCHCONTENT_FULLY_DISCONNECTED=ON',*['-D'+v for v in opts]],check=True)
cmds=subprocess.check_output(['ninja','-C',dest,'-t','commands','q4t_http_pressure_probe'],text=True).splitlines()
assert all(t in cmds[-1] for t in ('libq4t_server.a','--wrap=accept4','--wrap=poll','http_pressure_probe.cpp.o','startup_reservation.cpp.o','cuda_allocation_quota.cpp.o'))
assert any('-DQ4T_STARTUP_RESERVATION=1' in cmd and 'http_pressure_probe.cpp' in cmd and '-Werror' in cmd for cmd in cmds)
print('q4t_http_pressure_probe compile definitions, targets and link wrappers verified')
