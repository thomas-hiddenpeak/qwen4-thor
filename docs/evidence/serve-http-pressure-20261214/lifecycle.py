"""Build the affected lifecycle cases against the real server instead of the retired generation stubs."""
from pathlib import Path
import subprocess, sys
stage=Path(__file__).resolve().parent
root=stage.parents[1]
exec((stage/'probe.py').read_text().split('def compile_one(obj):')[0])
src=root/'tools/serve_reliability'
life=(src/'http_lifecycle_test.cpp').read_text()
def pick(a,b):
    p=life.index(a)
    return life[p:life.index(b,p+1)]
selected=pick('// Production HTTP','std::atomic<bool> observation_failure')+'}\n'
selected+=pick('namespace {\nusing namespace std::chrono_literals;', 'ChatServer* publishing_server =')
selected+=pick('int Connect(ChatServer&','bool ConfigureClients')+'}\n'
selected+=pick('namespace {\nstruct ReservedPort','const std::string kMetrics')+'}\n'
for name in ('http_thread_creation_failure_rolls_back','http_operations_early_fault_and_shutdown_release_both_planes','http_operations_bind_failure_closes_both_unpublished_listeners','http_operations_prepublication_exception_releases_both_sockets'):
    selected+=pick('Q4T_TEST('+name+')','Q4T_TEST(')
selected+='#undef Q4T_ENABLE_XGRAMMAR\n#include "'+str(root/'tests/test_main.cpp')+'"\n'
(stage/'lifecycle.cpp').write_text(selected)
def compile_one(path):
    destination=stage/(path.stem+'-fault.o')
    args=[]; skip=False
    for arg in recipes[server_prefix+'src/server/chat_http.cpp.o']:
        if skip:skip=False;continue
        if arg in ('-c','-o','-MF','-MT'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        args.append(arg)
    run([args[0],'-I'+str(stage/'identity/generated'),'-I'+str(src),'-I'+str(root/'include'),*args[1:],
         '-Wall','-Wextra','-Werror','-DQ4T_SERVE_FAULT_INJECTION=1','-c',path,'-o',destination])
    return destination
with ThreadPoolExecutor(max_workers=2) as workers:
    objects=list(workers.map(compile_one,[stage/'lifecycle.cpp',root/'src/server/chat_http.cpp']))
args=[]
for part in links['q4t']:
    if part.startswith('-Wl,--dependency-file='):continue
    if part.endswith('/main.cpp.o'):args.extend(objects);continue
    if part in ('CMakeFiles/q4t.dir/src/server/serve_diagnostics.cpp.o','CMakeFiles/q4t.dir/src/service/live_worker_exec.cpp.o'):continue
    if part=='q4t':part=stage/'lifecycle'
    elif part==lib.name:part=lib
    elif part in retained:part=mapping[part]
    args.append(part)
run(args)
