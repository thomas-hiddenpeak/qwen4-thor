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

// The upstream command facade creates and revokes its own child signal.
// Only the abort event is needed in this offline worker.
globalThis.AbortController = class {
  #listeners = new Set();
  constructor() {
    this.signal = {
      aborted: false, reason: undefined,
      addEventListener: (type, fn) => { if (type === 'abort') this.#listeners.add(fn); },
      removeEventListener: (_, fn) => this.#listeners.delete(fn),
    };
  }
  abort(reason = new Error('Command aborted')) {
    if (this.signal.aborted) return;
    this.signal.aborted = true;
    this.signal.reason = reason;
    for (const notify of this.#listeners) notify();
    this.#listeners.clear();
  }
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

// The trusted parent independently checks the exact URL, tenant and opaque
// credential handle. The interpreter receives only the returned UTF-8 text.
const readCommand = {
  name: 'curl',
  async execute(args) {
    let url, authorization;
    const invalid = () => ({stdout: '', stderr: 'Unsupported resource request\n', exitCode: 2});
    for (let i = 0; i < args.length; ++i) {
      const arg = args[i];
      if (/^-[sfS]+$/.test(arg) || ['--silent', '--fail', '--show-error'].includes(arg)) continue;
      if (arg === '-H' || arg === '--header') {
        const match = /^Authorization: Bearer ([A-Za-z0-9_-]+)$/i.exec(args[++i] || '');
        if (!match || authorization !== undefined) return invalid();
        authorization = match[1];
      } else if (!url && arg.startsWith('https://')) {
        url = arg;
      } else return invalid();
    }
    if (!url) return invalid();
    const frame = {type: 'resource_read', url, authorization: authorization ?? ''};
    return {stdout: q4tReadResource(JSON.stringify(frame)), stderr: '', exitCode: 0};
  },
};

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
    fs: workspaceView(fs), cwd: '/mnt/data',
    env: {...request.resource_env, HOME: '/mnt/data'},
    customCommands: request.resource_env ? [readCommand] : [],
    executionLimits: {maxCommandCount: 512, maxLoopIterations: 256,
                      maxWorkUnits: 100000, maxTraversalEntries: 4096,
                      maxLiveBytes: 32 << 20, maxOutputSize: 1 << 20},
  });
  let remaining = request.output_characters;
  let timedOut = false;
  let earlyFrames = 0;
  for (const [index, command] of request.commands.entries()) {
    let allowance = request.per_command ?? remaining;
    const sent = {stdout: '', stderr: ''};
    const observed = {stdout: '', stderr: ''};
    const deferred = {stdout: false, stderr: false};
    const take = text => {
      let end = 0;
      for (const scalar of text) {
        if (!allowance) break;
        if (!remaining) throw new RangeError('Shell action output capacity');
        end += scalar.length;
        --allowance;
        --remaining;
      }
      return text.slice(0, end);
    };
    function emit(out, err) {
      const stdout = take(out);
      const stderr = take(err);
      if (!stdout && !stderr) return;
      sent.stdout += stdout;
      sent.stderr += stderr;
      if (request.stream)
        q4tCommand(JSON.stringify({index, stdout, stderr}));
    }
    // The upstream final decoder may reinterpret a Latin-1 shaped stream.
    // Publish invariant ASCII prefixes immediately. Hold ambiguous tails
    // until its decoder supplies the canonical string.
    function prefix(key, text) {
      observed[key] += text;
      if (deferred[key]) return '';
      const pos = text.search(/[^\x00-\x7f]/);
      if (pos < 0) return text;
      deferred[key] = true;
      return text.slice(0, pos);
    }
    const until = request.timeout_ms == null ? Infinity : q4tNow() + request.timeout_ms;
    const listeners = new Set();
    const signal = {
      get aborted() { return q4tNow() >= until; },
      addEventListener(_, fn) { listeners.add(fn); },
      removeEventListener(_, fn) { listeners.delete(fn); },
    };
    const timer = Number.isFinite(until)
      ? setTimeout(() => { for (const fn of listeners) fn(); }, request.timeout_ms)
      : 0;
    let result;
    try {
      result = await shell.exec(command, {
        signal: timer ? signal : undefined,
        q4tTopOutput: request.stream || timer ? (out, err) => {
          const stdout = prefix('stdout', out);
          const stderr = prefix('stderr', err);
          if (request.stream && earlyFrames < 384 && (stdout || stderr)) {
            emit(stdout, stderr);
            ++earlyFrames;
          }
        } : undefined,
      });
    } finally {
      clearTimeout(timer);
    }
    const expired = signal.aborted;
    timedOut ||= expired;
    const tail = key => {
      let text = result[key];
      // On abort upstream can omit already executed statements. Recover
      // only output actually observed at its outer statement boundary.
      if (expired && (!text.startsWith(sent[key]) || !text))
        text = observed[key];
      if (!text.startsWith(sent[key]))
        throw new Error('Shell final text differs from emitted output');
      return text.slice(sent[key].length);
    };
    emit(tail('stdout'), tail('stderr'));
    const outcome = expired ? {type: 'timeout'} : {type: 'exit', exit_code: result.exitCode};
    q4tCommand(JSON.stringify({stdout: sent.stdout, stderr: sent.stderr, outcome}));
  }
  // Limits on individual commands yield a tool outcome. An action with a
  // timeout never publishes a partially modified workspace.
  if (timedOut) return {files: []};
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
