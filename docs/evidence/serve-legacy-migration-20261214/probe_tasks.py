from pathlib import Path
import json,sys,tempfile
sys.path.insert(0,str(Path.cwd()))
from tools.project_tasks import test_tasks as t
with tempfile.TemporaryDirectory(dir=Path.cwd()/"build") as d:
    t.BASE=Path(d)
    suite=t.Tasks('test_whole_tool_batch_checked_before_any_execution')
    suite.setUp()
    try:
        driver=t.FakeClient(batch=True)
        result=suite.execute(driver)
        print(json.dumps(dict(state=result['state'],configured_parallel=driver.calls[0]['parallel_tool_calls'],
              requests=len(driver.calls),reads=suite.count(),outcome=result['outcome'])))
    finally:suite.doCleanups()
