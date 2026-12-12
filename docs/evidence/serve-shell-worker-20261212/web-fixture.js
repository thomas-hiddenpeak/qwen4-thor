// Browser primitives for these fixed command cases in a bare QuickJS context.
// This CPU fixture exercises well-formed text and bounded one-shot timers.
class TextEncoder {
  encode(text = '') {
    return Uint8Array.from(unescape(encodeURIComponent(text)), c => c.charCodeAt(0));
  }
}
class TextDecoder {
  decode(view) {
    const bytes = new Uint8Array(view?.buffer ?? view, view?.byteOffset ?? 0, view?.byteLength);
    return decodeURIComponent(escape(Array.from(bytes, c => String.fromCharCode(c)).join('')));
  }
}
globalThis.TextEncoder = TextEncoder;
globalThis.TextDecoder = TextDecoder;
globalThis.performance = {now: Date.now.bind(Date)};

let serial = 0;
const timers = new Map();
globalThis.setTimeout = (callback, ms, ...args) => {
  if (typeof callback !== 'function' || timers.size >= 128) throw Error('Timer limit');
  const id = ++serial;
  const delay = Math.max(0, Math.min(2147483647, Number(ms) || 0));
  timers.set(id, {callback, due: Date.now() + delay, args});
  return id;
};
globalThis.clearTimeout = id => { timers.delete(id); };
globalThis.setInterval = () => { throw Error('This fixture uses one-shot timers'); };
globalThis.clearInterval = globalThis.clearTimeout;
globalThis.pollTimers = () => {
  for (const [id, timer] of timers) {
    if (timer.due <= Date.now()) {
      timers.delete(id);
      timer.callback(...timer.args);
      return 0;
    }
  }
  if (!timers.size) return -1;
  return Math.max(0, Math.min(8, ...Array.from(timers.values(), t => t.due - Date.now())));
};
