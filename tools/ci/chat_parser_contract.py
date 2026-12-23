"""Build and run the production Chat output parser with its public wire tests."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SERVER_SOURCES = (
    'chat_response_parser', 'custom_tools', 'http_response', 'input_contract',
    'legacy_tools', 'output_constraints', 'output_schema', 'reasoning_options',
    'schema_decimal', 'schema_graph', 'schema_prefix', 'schema_receipt',
)


def main():
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='chat-parser-', dir=build) as temp:
        binary = Path(temp) / 'chat-parser-tests'
        # http_response also contains the socket entry points. Link the same
        # wire encoders as production without pulling in unrelated services.
        subprocess.run([
            'g++-14', '-std=c++23', '-Wall', '-Wextra', '-Werror',
            '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections', '-Iinclude',
            'tests/test_main.cpp', 'tests/server_chat_response_parser_test.cpp',
            'src/io/json.cpp', 'src/trace/sha256.cpp',
            *(f'src/server/{name}.cpp' for name in SERVER_SOURCES), '-o', binary,
        ], cwd=ROOT, check=True)
        listed = subprocess.check_output([binary, '--list'], text=True).splitlines()
        required = {name for name in (ROOT / 'tools/release/required_host_tests.txt').read_text().splitlines()
                    if name.startswith(('chat_response_', 'refusal_parser_'))}
        if not required or not required.issubset(listed):
            raise ValueError(f'Missing public parser contracts: {sorted(required - set(listed))}')
        subprocess.run([binary], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
