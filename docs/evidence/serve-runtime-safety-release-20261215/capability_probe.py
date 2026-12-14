"""Check the exact declaration extension against snapshots of the previous roles."""
import copy
import json
from pathlib import Path
import sys
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root))
from tools.serve_recovery import profile_migration as migration


def project(before):
    after = copy.deepcopy(before)
    after['chat']['legacy_tools'].update(parallel=True, parallel_default=False,
        parallel_response='tool_calls', parallel_result_role='tool')
    after['file_inputs']['native_video']['containers'].append('mkv')
    return after


def check(before):
    old, new = map(migration.semantic_capabilities, (before, project(before)))
    result = dict(extend=migration.explicit_extension(old, new),
                  remove=migration.explicit_extension(new, old))
    for key in ('chat', 'file_inputs'):
        result[key] = migration.explicit_extension(old, dict(old, **{key: new[key]}))
    return result


if __name__ == '__main__':
    packages = json.loads((root/'docs/evidence/serve-inference-contract-release-20261214/registration/packages.json').read_bytes())
    print(json.dumps({role: check(json.loads((Path(p['package'])/'engine/declarations/capabilities.json').read_bytes()))
                      for role, p in packages.items()}, indent=2))
