import sys, unittest
from pathlib import Path
stage=Path(__file__).resolve().parent
sys.path.insert(0,str(Path.cwd()))
import tools.examples
tools.examples.__path__ = [str(stage), *tools.examples.__path__]
from tools.examples import response_project_receipt as app
assert Path(app.__file__).resolve().parent==stage
from tools.examples import test_response_project_receipt as tests
assert Path(tests.__file__).resolve().parent==stage
unittest.main(module=tests)
