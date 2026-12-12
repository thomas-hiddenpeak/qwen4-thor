// Runs only inside q4t's bounded QuickJS child. All paths belong to one
// disposable virtual filesystem. Only /mnt/data files can be published.
globalThis.TextEncoder = class {
  encode(value = '') {
    return new Uint8Array(q4tEncode(String(value).toWellFormed()));
  }
};
globalThis.TextDecoder = class {
  constructor(label = 'utf-8', options = {}) {
    if (!['utf-8', 'utf8'].includes(String(label).toLowerCase()))
      throw new RangeError('Unsupported shell text encoding');
    this.fatal = Boolean(options.fatal);
    this.ignoreBOM = Boolean(options.ignoreBOM);
  }
  decode(input = new ArrayBuffer(0), options = {}) {
    if (options.stream) throw new TypeError('Expected a complete byte buffer');
    const buffer = ArrayBuffer.isView(input)
      ? input.buffer.slice(input.byteOffset, input.byteOffset + input.byteLength)
      : input;
    const text = q4tDecode(buffer, this.fatal);
    return !this.ignoreBOM && text.startsWith('\uFEFF') ? text.slice(1) : text;
  }
};
globalThis.performance = {now: q4tNow};
const timers = new Map();
let serial = 0;
function schedule(callback, ms, repeat, args) {
  if (typeof callback !== 'function' || timers.size >= 128)
    throw new RangeError('Shell timer capacity');
  const id = ++serial;
  const delay = Math.min(2147483647, Math.max(repeat ? 1 : 0, Number(ms) || 0));
  timers.set(id, {callback, due: q4tNow() + delay, repeat: repeat ? delay : 0, args});
  return id;
}
globalThis.setTimeout = (callback, ms, ...args) => schedule(callback, ms, false, args);
globalThis.setInterval = (callback, ms, ...args) => schedule(callback, ms, true, args);
globalThis.clearTimeout = id => { timers.delete(id); };
globalThis.clearInterval = globalThis.clearTimeout;
globalThis.q4tNextTimer = () => {
  const now = q4tNow();
  let next = Infinity;
  for (const [id, timer] of timers) {
    if (timer.due <= now) {
      if (timer.repeat) timer.due = now + timer.repeat;
      else timers.delete(id);
      timer.callback(...timer.args);
      return 0;
    }
    next = Math.min(next, timer.due - now);
  }
  return next === Infinity ? -1 : Math.min(8, Math.ceil(next));
};

function workspaceView(fs) {
  // The interpreter receives only these operations. Snapshot initialization
  // and final inspection use the private backing filesystem.
  const view = Object.create(null);
  for (const name of ['readFile', 'readFileBuffer', 'readFileBytes', 'exists',
                      'stat', 'lstat', 'readlink', 'realpath', 'resolvePath',
                      'readdir', 'readdirWithFileTypes', 'getAllPaths'])
    view[name] = fs[name].bind(fs);
  function writable(path) {
    const absolute = fs.resolvePath('/', path);
    if (!absolute.startsWith('/mnt/data/') && !absolute.startsWith('/tmp/'))
      throw new Error('EROFS: read-only shell path: ' + absolute);
  }
  for (const name of ['writeFile', 'appendFile', 'mkdir', 'rm',
                      'createExclusive', 'chmod', 'utimes']) {
    view[name] = async (path, ...args) => {
      writable(path);
      return fs[name](path, ...args);
    };
  }
  view.mv = async (source, destination) => {
    writable(source);
    writable(destination);
    return fs.mv(source, destination);
  };
  view.cp = async (source, destination, options) => {
    writable(destination);
    return fs.cp(source, destination, options);
  };
  view.link = view.symlink = async () => { throw new Error('EROFS: links'); };
  return view;
}

async function evaluateShell(request) {
  const dataRoot = '/mnt/data/';
  const fs = new q4tHostedShell.InMemoryFs({}, {maxTotalBytes: 24 << 20});
  for (const dir of ['/mnt/data', '/mnt/skills', '/tmp'])
    await fs.mkdir(dir, {recursive: true});
  const original = new Map();
  for (const file of request.files) {
    if (!file.path.startsWith(file.writable ? dataRoot : '/mnt/skills/') ||
        fs.resolvePath('/', file.path) !== file.path)
      throw new Error('Invalid workspace snapshot');
    await fs.writeFile(file.path, Uint8Array.fromBase64(file.data));
    if (file.writable) original.set(file.path, file.data);
  }
  const shell = new q4tHostedShell.Bash({
    fs: workspaceView(fs), cwd: '/mnt/data', env: {HOME: '/mnt/data'},
    executionLimits: {maxCommandCount: 512, maxLoopIterations: 256,
                      maxWorkUnits: 100000, maxTraversalEntries: 4096,
                      maxLiveBytes: 32 << 20, maxOutputSize: 1 << 20},
  });
  let remaining = request.output_characters;
  function take(text) {
    let end = 0;
    for (const scalar of text) {
      if (!remaining) break;
      end += scalar.length;
      --remaining;
    }
    return text.slice(0, end);
  }
  for (const command of request.commands) {
    const {stdout, stderr, exitCode} = await shell.exec(command);
    q4tCommand(JSON.stringify({stdout: take(stdout), stderr: take(stderr),
                                outcome: {type: 'exit', exit_code: exitCode}}));
  }
  const files = [];
  let count = 0;
  let total = 0;
  for (const path of fs.getAllPaths()) {
    if (!path.startsWith(dataRoot)) continue;
    if (++count > 4096) throw new RangeError('Too many workspace paths');
    const stat = await fs.lstat(path);
    if (stat.isDirectory) continue;
    total += stat.size;
    if (!stat.isFile || stat.isSymbolicLink || stat.size > (8 << 20) ||
        total > (16 << 20)) throw new RangeError('Invalid output file');
    const data = (await fs.readFileBuffer(path)).toBase64();
    if (original.get(path) !== data) files.push({path, data});
    original.delete(path);
  }
  for (const path of original.keys()) files.push({path, deleted: true});
  return {files};
}
