"""Build the native item validator with the same embedded graph as the service."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='responses-item-', dir=build) as directory:
        work = Path(directory)
        subprocess.run(['cmake', '-P', ROOT / 'cmake/ChatProtocolIdentity.cmake'],
                       cwd=work, check=True)
        binary = work / 'item-contract'
        subprocess.run([
            'g++-14', '-std=c++23', '-Wall', '-Wextra', '-Werror',
            '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
            '-Iinclude', '-I' + str(work / 'generated'),
            'tests/test_main.cpp', 'tests/server_responses_item_shape_test.cpp',
            'src/server/responses_item_shape.cpp', 'src/server/input_contract.cpp',
            'src/server/mcp_content.cpp', 'src/server/completion_response.cpp',
            'src/server/output_schema.cpp', 'src/server/schema_decimal.cpp',
            'src/server/http_response.cpp', 'src/io/json.cpp', 'src/trace/sha256.cpp', '-o', binary,
        ], cwd=ROOT, check=True)
        subprocess.run([binary], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
