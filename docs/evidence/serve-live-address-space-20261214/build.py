"""Build just the three live worker targets using the existing native dependencies."""
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
cache, output = [Path(a).resolve() for a in sys.argv[1:]]
inputs = output/'inputs'
inputs.mkdir(parents=True, exist_ok=True)
(inputs/'CMakeLists.txt').write_text(f"""cmake_minimum_required(VERSION 3.22)
project(LiveWorkerChecks LANGUAGES CXX)
include("{root}/cmake/NativeWebRTC.cmake")
include("{root}/cmake/NativeSip.cmake")
""")
options = {}
for line in cache.read_text().splitlines():
    m = re.fullmatch(r'(Q4T_(?:SOFIA|WEBRTC|SRTP|SYSTEM_FETCH_SSL|SYSTEM_CRYPTO|OPENSSL)_[A-Z_]+):(?:PATH|FILEPATH)=(.+)', line)
    if m:
        key, path = m.groups()
        assert Path(path).exists(), key
        options[key] = path
assert len(options) == 10, sorted(options)
subprocess.run(['cmake', '-S', inputs, '-B', output/'out', '-DCMAKE_BUILD_TYPE=Release',
                '-DCMAKE_CXX_COMPILER=g++-14', '-DCMAKE_COMPILE_WARNING_AS_ERROR=ON',
                *(f'-D{k}={value}' for k,value in sorted(options.items()))], check=True)
subprocess.run(['cmake', '--build', output/'out', '--parallel', '4', '--target',
                'q4t_live_webrtc', 'q4t_live_sip', 'q4t_sip_media'], check=True)
