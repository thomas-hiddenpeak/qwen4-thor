// Build the offline command interpreter for the native QuickJS worker.
// Invocation and source identities are documented next to this build tool.
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import * as fs from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const here = path.dirname(fileURLToPath(import.meta.url));
const lock = JSON.parse(fs.readFileSync(path.join(here, 'lock.json'), 'utf8'));
const names = ['upstream', 'modules', 'typescript', 'output'];
const {values} = parseArgs({
  options: {...Object.fromEntries(names.map(name => [name, {type: 'string'}])),
            workspace: {type: 'boolean', default: false}},
});
if (names.some(name => !values[name])) {
  throw new Error('Use --upstream GIT_CHECKOUT --modules NODE_MODULES ' +
                  '--typescript TYPESCRIPT_DIR --output NEW_DIRECTORY');
}
const upstream = path.resolve(values.upstream);
const modules = path.resolve(values.modules);
const compiler = path.resolve(values.typescript);
const output = path.resolve(values.output);
const sha = value => createHash('sha256').update(value).digest('hex');
const json = name => JSON.parse(fs.readFileSync(name, 'utf8'));
const require = createRequire(import.meta.url);
if (json(path.join(modules, 'esbuild/package.json')).version !== lock.esbuild_version ||
    json(path.join(compiler, 'package.json')).version !== lock.typescript_version ||
    sha(fs.readFileSync(path.join(compiler, 'lib/typescript.js'))) !== lock.typescript_sha256) {
  throw new Error('Shell build tools differ from the reviewed versions');
}
const esbuild = require(path.join(modules, 'esbuild'));
const ts = require(path.join(compiler, 'lib/typescript.js'));

const commands = new Set(lock.commands);
function offlineRegistry(original) {
  const tree = ts.createSourceFile('registry.ts', original,
                                   ts.ScriptTarget.Latest, true);
  const lists = new Set(['commandLoaders', 'networkCommandLoaders',
                         'pythonCommandLoaders', 'jsCommandLoaders']);
  const changes = [];
  for (const statement of tree.statements) {
    for (const declaration of statement.declarationList?.declarations ?? []) {
      const name = declaration.name.getText(tree);
      if (!lists.delete(name)) continue;
      const list = declaration.initializer;
      if (!list || !ts.isArrayLiteralExpression(list))
        throw new Error('Expected an explicit interpreter command list');
      const selected = new Map();
      if (name === 'commandLoaders') {
        for (const entry of list.elements) {
          const key = entry.properties.find(p => p.name.getText(tree) === 'name');
          if (!key || !ts.isStringLiteral(key.initializer))
            throw new Error('Expected a named upstream command');
          const command = key.initializer.text;
          if (!commands.has(command)) continue;
          if (selected.has(command)) throw new Error('Duplicate command ' + command);
          selected.set(command, entry.getText(tree));
        }
        if (selected.size !== commands.size)
          throw new Error('A selected interpreter command is missing');
      }
      changes.push([list.getStart(tree), list.end, [...selected.values()].join(',')]);
    }
  }
  if (lists.size) throw new Error('Upstream command registration changed');
  for (const [begin, end, entries] of changes.reverse())
    original = original.slice(0, begin) + '[' + entries + ']' + original.slice(end);
  return original;
}

function copyLibrary(work, name, files) {
  for (const [file, expected] of Object.entries(files)) {
    const bytes = fs.readFileSync(path.join(modules, name, file));
    if (sha(bytes) !== expected) throw new Error('Library input changed: ' + name + '/' + file);
    const target = path.join(work, 'node_modules', name, file);
    fs.mkdirSync(path.dirname(target), {recursive: true});
    fs.writeFileSync(target, bytes);
  }
}

async function build(work, pending) {
  // Read the pinned git object. Uncommitted files and adjacent node_modules in
  // the caller's checkout cannot supply source code to the compiler.
  const directory = 'packages/just-bash';
  const archive = execFileSync('git', ['-C', upstream, 'archive', lock.upstream_commit,
      directory + '/src', directory + '/LICENSE', directory + '/package.json'],
      {maxBuffer: 64 * 1024 * 1024});
  execFileSync('tar', ['-x', '-C', work], {input: archive});
  const root = path.join(work, directory);
  if (json(path.join(root, 'package.json')).version !== lock.upstream_version)
    throw new Error('Unexpected shell source version');
  for (const [name, files] of Object.entries(lock.packages)) copyLibrary(work, name, files);
  const browserShim = path.join(root, 'src/shims/browser-unsupported.js');
  const plugin = {name: 'offline-command-set', setup(context) {
    context.onLoad({filter: /[/\\]commands[/\\]registry\.ts$/}, input => ({
      contents: offlineRegistry(fs.readFileSync(input.path, 'utf8')),
      loader: 'ts', resolveDir: path.dirname(input.path),
    }));
    if (values.workspace) {
      // Only the outer exec receives the observer. Piped, redirected and
      // substituted intermediate streams must stay private to their command.
      const observer = (source, before, after) => {
        if (source.split(before).length !== 2)
          throw new Error('Upstream shell output boundary changed');
        return source.replace(before, after);
      };
      context.onLoad({filter: /[/\\]Bash\.ts$/}, input => {
        let source = fs.readFileSync(input.path, 'utf8');
        source = observer(source, 'export interface ExecOptions {',
          'export interface ExecOptions {\n  q4tTopOutput?: (out: string, err: string) => void;');
        source = observer(source, 'await interpreter.executeScript(ast);',
          'await interpreter.executeScript(ast, execDepth === 0 ? effectiveOptions.q4tTopOutput : undefined);');
        return {contents: source, loader: 'ts', resolveDir: path.dirname(input.path)};
      });
      context.onLoad({filter: /[/\\]interpreter[/\\]interpreter\.ts$/}, input => {
        let source = fs.readFileSync(input.path, 'utf8');
        source = observer(source, 'async executeScript(node: ScriptNode)',
          'async executeScript(node: ScriptNode, observe?: (out: string, err: string) => void)');
        source = observer(source, 'output.appendResult(result, decodedTextFromResult(result));',
          'const text = decodedTextFromResult(result);\n' +
          '        output.appendResult(result, text);\n        observe?.(text, result.stderr);');
        return {contents: source, loader: 'ts', resolveDir: path.dirname(input.path)};
      });
      // Upstream treats unknown redirection errnos as an interpreter failure.
      // Keep the shell's ordinary per-statement status for our readonly mounts
      // and for a full virtual filesystem, including inside compound commands.
      context.onLoad({filter: /[/\\]interpreter[/\\]redirections\.ts$/}, input => {
        const source = fs.readFileSync(input.path, 'utf8');
        const anchor = '  ["ENOTDIR", "Not a directory"],';
        if (source.split(anchor).length !== 2)
          throw new Error('Upstream redirection error table changed');
        const extra = [anchor, '  ["EROFS", "Read-only file system"],',
                       '  ["ENOSPC", "No space left on device"],'].join('\n');
        return {contents: source.replace(anchor, extra), loader: 'ts',
                resolveDir: path.dirname(input.path)};
      });
    }
    context.onResolve({filter: /^node:(async_hooks|dns|module)$/},
                      () => ({path: browserShim}));
  }};
  const entry = [
    'import {Bash} from "./packages/just-bash/src/Bash.ts";',
    'import {InMemoryFs} from "./packages/just-bash/src/fs/in-memory-fs/in-memory-fs.ts";',
    'globalThis.q4tHostedShell = Object.freeze({Bash, InMemoryFs});',
  ].join('\n');
  const result = await esbuild.build({
    absWorkingDir: work, stdin: {contents: entry, resolveDir: work,
                                  sourcefile: 'q4t-shell.mjs'},
    bundle: true, platform: 'browser', format: 'iife', target: 'es2022',
    define: {__BROWSER__: 'true'}, plugins: [plugin], logLevel: 'silent',
    metafile: true, write: false, legalComments: 'eof',
  });
  // Esbuild can resolve ancestor modules. Reject any input outside the exact
  // git tree and the digest-checked library files before publishing output.
  const libraries = new Set(Object.entries(lock.packages).flatMap(([name, files]) =>
    Object.keys(files).map(file => 'node_modules/' + name + '/' + file)));
  const inputs = Object.keys(result.metafile.inputs).sort();
  for (const name of inputs) {
    if (name !== 'q4t-shell.mjs' && !name.startsWith(directory + '/src/') &&
        !libraries.has(name)) throw new Error('Unexpected build input ' + name);
  }
  if (Object.values(result.metafile.outputs).some(out => out.imports.length))
    throw new Error('The runtime has an unresolved import');
  const bytes = result.outputFiles[0].contents;
  const digest = sha(bytes);
  const expected = values.workspace
    ? fs.readFileSync(path.join(here, '../../../src/server/contracts/shell_workspace.sha256'), 'utf8').trim()
    : lock.runtime_sha256;
  if (digest !== expected)
    throw new Error('Runtime digest mismatch: ' + digest);
  fs.writeFileSync(path.join(pending, 'shell.js'), bytes);
  fs.mkdirSync(path.join(pending, 'licenses'));
  fs.writeFileSync(path.join(pending, 'licenses/NOTICE'),
      'Contains just-bash 3.6.4 by its contributors, Apache-2.0.\n' +
      'Source: https://github.com/vercel-labs/just-bash/tree/' +
      lock.upstream_commit + '\n' +
      'q4t modifies command registration during bundling to select the offline ' +
      'command list in manifest.json. The browser stubs are from upstream.\n' +
      (values.workspace ? 'q4t observes outer statement output and maps readonly and full filesystem errors to exit status.\n' : '') +
      'Includes re2js (MIT) and sprintf-js (BSD-3-Clause). See the accompanying licenses.\n');
  fs.copyFileSync(path.join(root, 'LICENSE'), path.join(pending, 'licenses/just-bash'));
  for (const name of Object.keys(lock.packages)) {
    const library = path.join(work, 'node_modules', name);
    fs.copyFileSync(path.join(library, 'LICENSE'), path.join(pending, 'licenses', name));
    if (fs.existsSync(path.join(library, 'CONTRIBUTORS.md')))
      fs.copyFileSync(path.join(library, 'CONTRIBUTORS.md'),
                      path.join(pending, 'licenses', name + '-CONTRIBUTORS.md'));
  }
  fs.writeFileSync(path.join(pending, 'manifest.json'), JSON.stringify({
    upstream_commit: lock.upstream_commit, commands: lock.commands,
    sha256: digest, bytes: bytes.length, inputs,
  }, null, 2) + '\n');
}

if (fs.existsSync(output)) throw new Error('Output directory already exists');
const parent = path.dirname(output);
fs.mkdirSync(parent, {recursive: true});
const temp = fs.mkdtempSync(path.join(parent, '.q4t-shell-'));
try {
  const pending = path.join(temp, 'result');
  fs.mkdirSync(pending);
  await build(temp, pending);
  fs.renameSync(pending, output);
  console.log(path.join(output, 'manifest.json'));
} finally {
  fs.rmSync(temp, {recursive: true, force: true});
}
