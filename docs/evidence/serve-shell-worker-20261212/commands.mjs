const fs = new q4tHostedShell.InMemoryFs({'/mnt/data/input': 'one\ntwo\n'});
const shell = new q4tHostedShell.Bash({
  fs, cwd: '/mnt/data', commands: ['cat', 'wc', 'pwd', 'printf', 'sleep'],
  executionLimits: {maxLoopIterations: 32, maxCommandCount: 120},
});
async function run(command) {
  const {stdout, stderr, exitCode} = await shell.exec(command);
  observedCommand(JSON.stringify({stdout, stderr, exit_code: exitCode}));
}
await run('cat input | wc -l; printf diagnostic >&2; exit 3');
if (slowCase) await run('sleep 4');
else await run('printf kept > project; cat project');
