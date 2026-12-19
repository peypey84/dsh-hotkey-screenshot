// Headless browser smoke test for the dsh-hotkey-screenshot settings client half.
// Runs outside the user's DSH: only a local file page plus a fake fetch.
import { spawn } from 'node:child_process'
import { writeFileSync, readFileSync, existsSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const BROWSERS = [
  process.env.DSH_SMOKE_BROWSER,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
].filter(Boolean)
const EDGE = BROWSERS.find(candidate => existsSync(candidate))
if (!EDGE) {
  console.error('未找到 Edge；请通过 DSH_SMOKE_BROWSER 指定 Chromium 内核浏览器路径。')
  process.exit(2)
}
const PORT = 9334
const work = join(tmpdir(), 'dshs-ui-test')
mkdirSync(work, { recursive: true })
const profile = join(work, 'edge-profile')

const client = readFileSync(join(ROOT, 'client.js'), 'utf8')
const page = `<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;font:13px "Segoe UI",sans-serif;background:#1c1c1e;color:#eee;padding:24px}#root{width:720px}</style></head>
<body><div id="root"></div>
<script>
window.__dsh_log = [];
window.__hid = 0; window.__handlers = {};
window.__click = function (re) { var btn = Array.from(document.querySelectorAll('button')).find(function (x) { return re.test(x.innerText) }); if (!btn) return 'no button ' + re; var hid = btn.getAttribute('data-h-onclick'); if (!hid || !window.__handlers[hid]) return 'no handler on ' + btn.innerText; window.__handlers[hid]({ preventDefault: function () {}, stopPropagation: function () {}, target: btn, currentTarget: btn, nativeEvent: { key: '' } }); return 'clicked ' + btn.innerText }; 
window.__dsh_requests = [];
window.__dsh_state = { value: { hotkey: { get: () => 'Ctrl+Shift+S' } }, user: {}, writable: true, revision: 1, failNext: false, suspendShouldFail: false, running: true, daemonHotkey: 'Ctrl+Shift+S', suspended: false };
window.fetch = function (path, options) {
  options = options || {};
  window.__dsh_requests.push({ path: path, method: options.method || 'GET', body: options.body || null });
  var json = function (status, body) { return Promise.resolve({ status: status, ok: status >= 200 && status < 300, json: function () { return Promise.resolve(body); } }); };
  if (path === '/dsh-hotkey-screenshot/status') return json(200, { ok: true, running: window.__dsh_state.running, hotkey: window.__dsh_state.daemonHotkey, configuredHotkey: window.__dsh_state.value.hotkey.get(), version: '1.4.1', suspended: window.__dsh_state.suspended });
  if (path === '/dsh-hotkey-screenshot/hotkey/suspend') {
    var b = JSON.parse(options.body || '{}');
    if (window.__dsh_state.suspendShouldFail) return json(500, { ok: false, error: 'boom' });
    window.__dsh_state.suspended = !!b.suspended;
    window.__dsh_log.push('suspend:' + window.__dsh_state.suspended);
    return json(200, { ok: true, suspended: window.__dsh_state.suspended });
  }
  return json(404, {});
};
</script>
<script>
// Minimal CommonJS + React (createElement, hooks, Fragment) harness.
(function () {
  var React = window.React = { Fragment: 'fragment', createElement: function (type, props) { var args = Array.prototype.slice.call(arguments); return { type: type, props: props || {}, children: args.length > 2 ? args.slice(2).flat(Infinity).filter(function (x) { return x !== null && x !== undefined && x !== false; }) : [], key: (props && props.key) || null }; } };
  var hooks = [];
  var idx = 0;
  var renderScheduled = false;
  var root = null;
  React.useState = function (init) { var i = idx++; if (!(i in hooks)) hooks[i] = typeof init === 'function' ? init() : init; return [hooks[i], function (v) { hooks[i] = typeof v === 'function' ? v(hooks[i]) : v; schedule(); }]; };
  React.useRef = function (v) { var i = idx++; if (!(i in hooks)) hooks[i] = { current: v }; return hooks[i]; };
  React.useCallback = function (fn, deps) { var i = idx++; var prev = hooks[i]; if (!prev || !prev.deps || prev.deps.length !== deps.length || prev.deps.some(function (d, k) { return !Object.is(d, deps[k]); })) hooks[i] = { fn: fn, deps: deps }; return hooks[i].fn; };
  React.useEffect = function (fn, deps) { var i = idx++; var prev = hooks[i]; var changed = !prev || !prev.deps || prev.deps.length !== deps.length || prev.deps.some(function (d, k) { return !Object.is(d, deps[k]); }); if (changed) { hooks[i] = { deps: deps, cleanup: prev && prev.cleanup }; pending.push(function () { if (hooks[i].cleanup) { try { hooks[i].cleanup(); } catch (e) {} } hooks[i].cleanup = fn(); }); } else { hooks[i].deps = deps; } };
  var pending = [];
  function schedule() { if (renderScheduled) return; renderScheduled = true; Promise.resolve().then(function () { renderScheduled = false; render(); }); }
  function render() {
    if (!root) return;
    idx = 0;
    var tree = root.type(root.props);
    var html = toHtml(tree);
    document.getElementById('root').innerHTML = html;
    var toRun = pending; pending = []; toRun.forEach(function (f) { try { f(); } catch (e) { console.error('effect', e); } });
  }
  function toHtml(node) {
    if (node === null || node === undefined || node === false) return '';
    if (typeof node === 'string' || typeof node === 'number') return String(node).replace(/&/g, '&amp;').replace(/</g, '&lt;');
    if (Array.isArray(node)) return node.map(toHtml).join('');
    if (typeof node.type === 'function') { return toHtml(node.type(node.props)); }
    if (node.type === 'fragment') return node.children.map(toHtml).join('');
    var attrs = '';
    var p = node.props || {};
    for (var k in p) { if (k === 'children' || k === 'key' || k === 'ref') continue; var v = p[k]; if (v === undefined || v === null || v === false) continue; if (/^on[A-Z]/.test(k) && typeof v === 'function') { var hid = 'h' + (++window.__hid); window.__handlers[hid] = v; attrs += ' data-h-' + k.toLowerCase() + '="' + hid + '"'; continue; } if (typeof v === 'function') continue; attrs += ' ' + k + '="' + String(v).replace(/"/g, '&quot;') + '"'; }
    return '<' + node.type + attrs + '>' + (node.children || []).map(toHtml).join('') + '</' + node.type + '>';
  }
  window.__dsh = { mount: function (component, props) { hooks = []; root = { type: component, props: props }; render(); }, rerender: render };
})();
</script>
<script>window.__ModuleLoader__ = { load: function (r) { window.__lastReg = r } };</script>
<script src="client.js"></script>
</body></html>`
writeFileSync(join(work, 'page.html'), page)
writeFileSync(join(work, 'client.js'), client)

const proc = spawn(EDGE, ['--headless=new', '--disable-gpu', '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile, '--no-first-run', '--no-default-browser-check', '--window-size=1100,900', 'file:///' + join(work, 'page.html').replace(/\\/g, '/')], { stdio: 'ignore' })
let wsUrl = null
for (let i = 0; i < 60 && !wsUrl; i++) {
  await new Promise(r => setTimeout(r, 250))
  try {
    const list = await (await fetch('http://127.0.0.1:' + PORT + '/json')).json()
    const tab = list.find(t => t.type === 'page' && /page\.html/.test(t.url))
    if (tab) wsUrl = tab.webSocketDebuggerUrl
  } catch (e) {}
}
if (!wsUrl) { console.error('no devtools page'); proc.kill(); process.exit(2) }
const ws = new WebSocket(wsUrl)
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
let nextId = 0
const waiting = new Map()
ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id) } }
const send = (method, params) => new Promise((res, rej) => { const id = ++nextId; waiting.set(id, m => m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result)); ws.send(JSON.stringify({ id, method, params: params || {} })) })
const evaluate = async expr => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails)); return r.result.value }

const sleep = ms => new Promise(r => setTimeout(r, ms))
const out = {}
out.loaded = await evaluate(`typeof window.__ModuleLoader__ !== 'undefined'`)

// Expose internal test points from the registered module.
await evaluate(`(function(){
  var reg = window.__registered; if (!reg) return 'no registration';
})()`)

// The loader registration stores the module's factory; build a fake ctx with a slots service that calls our component factory and captures the registration.
out.setup = await evaluate(`(function(){
  var captured = window.__captured = {};
  var reg = window.__lastReg;
  if (!reg) return 'registration missing';
  var exports = reg.factory(function (name) { if (name === 'react') return window.React; throw new Error('unexpected require ' + name); });
  window.__exports = exports;
  var forms = {
    whileServed: function (namespaces, cb) {
      window.__serve = function (servedArray) { return cb(new Set(servedArray)); };
      return window.__serve(['dsh-hotkey-screenshot','include:dsh-hotkey-screenshot']);
    },
    get: function (ns) { return captured.form; }
  };
  captured.form = (function () {
    var snap = { status: 'ready', base: { hotkey: 'Ctrl+Shift+S' }, user: window.__dsh_state.user, revision: 1, writable: true };
    Object.defineProperty(snap, 'value', { configurable: true, get: function () { return window.__dsh_state.value } });
    var listeners = [];
    return {
      getSnapshot: function () { return window.__dsh_state.failNext ? { status: 'ready', value: { hotkey: { get: function () { return 'Ctrl+Alt+Bad' } } }, writable: true, revision: 2 } : snap; },
      subscribe: function (fn) { listeners.push(fn); return function () { listeners = listeners.filter(function (x) { return x !== fn }); }; },
      set: function (field, value) { window.__dsh_log.push('set:' + field + '=' + value); if (window.__dsh_state.failSave) return Promise.resolve(false); window.__dsh_state.value = { hotkey: { get: function () { return value; } }, pythonPath: { get: function () { return ''; } } }; window.__dsh_state.daemonHotkey = value; listeners.forEach(function (f) { f(); }); return Promise.resolve(true); },
      unset: function (field) { window.__dsh_log.push('unset:' + field); window.__dsh_state.value = { hotkey: { get: function () { return 'Ctrl+Shift+S'; } } }; window.__dsh_state.daemonHotkey = 'Ctrl+Shift+S'; listeners.forEach(function (f) { f(); }); return Promise.resolve(true); }
    };
  })();
  var ctx = {
    get: function (name) { if (name === 'configForms') return forms; if (name === 'locale') return { getLocale: function () { return { active: 'zh' }; } }; return undefined; },
    slots: { inject: function (slotName, fn) { fn(); return function () {}; }, register: function (options, component) { captured[options.name] = { options: options, component: component }; return function () {}; } }
  };
  if (!exports.inject || exports.inject.indexOf('slots') < 0) return 'inject missing slots';
  exports.apply(ctx);
  window.__captured = captured;
  var section = captured['settings.section'];
  if (!section) return 'section not registered';
  var el = section.component({});
  // el is h(SettingsPage, {ctx});
  window.__dsh.mount(el.type, el.props);
  return 'mounted id=' + section.options.id + ' label=' + section.options.label() + ' icon=' + (captured['settings.section.icon'] ? 'yes' : 'no');
})()`)
await sleep(300)
out.firstRender = await evaluate(`(function(){ var r=document.getElementById('root'); return { text: r.innerText.replace(/\\n+/g,' | '), html: r.innerHTML.length, buttons: Array.from(r.querySelectorAll('button')).map(function(b){return {text:b.innerText,disabled:b.disabled}}), hasStyle: !!document.getElementById('dshs-settings-style'), status: window.__dsh_state.suspended }; })()`)

// Screenshot for visual inspection
try {
  const shot = await send('Page.captureScreenshot', { format: 'png' })
  writeFileSync(join(work, 'shot-1-initial.png'), Buffer.from(shot.data, 'base64'))
} catch (e) { out.shotErr = String(e) }

// Start recording
await evaluate(`(function(){ window.__click(/录制新快捷键/) })()`)
await sleep(300)
out.recording = await evaluate(`(function(){ return { text: document.getElementById('root').innerText.replace(/\\n+/g,' | '), suspended: window.__dsh_state.suspended, log: window.__dsh_log.slice() }; })()`)
try { const shot = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(join(work, 'shot-2-recording.png'), Buffer.from(shot.data, 'base64')) } catch (e) {}

// Press modifiers only, then the full combo while still recording; listener is on window in capture phase.
await evaluate(`(function(){ window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Alt', code: 'AltLeft', altKey: true, ctrlKey: true, bubbles: true, cancelable: true })); })()`)
out.preMods = await evaluate(`document.querySelector('.dshs-recPreview') ? document.querySelector('.dshs-recPreview').innerText : '(none)'`)
await evaluate(`(function(){ window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', code: 'KeyK', altKey: true, ctrlKey: true, bubbles: true, cancelable: true })); })()`)
await sleep(400)
out.afterKey = await evaluate(`(function(){ return { text: document.getElementById('root').innerText.replace(/\\n+/g,' | '), suspended: window.__dsh_state.suspended, value: window.__dsh_state.value.hotkey.get(), log: window.__dsh_log.slice(), requests: window.__dsh_requests.filter(function(r){return r.method==='POST'}).map(function(r){return r.path+' '+r.body}) }; })()`)
try { const shot = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(join(work, 'shot-3-saved.png'), Buffer.from(shot.data, 'base64')) } catch (e) {}

// Reset to default
await evaluate(`(function(){ window.__click(/恢复默认/) })()`)
await sleep(300)
out.afterReset = await evaluate(`(function(){ return { value: window.__dsh_state.value.hotkey.get(), text: document.getElementById('root').innerText.replace(/\\n+/g,' | '), log: window.__dsh_log.slice() }; })()`)

// Escape during recording cancels and resumes.
await evaluate(`(function(){ window.__click(/录制新快捷键/) })()`)
await sleep(250)
await evaluate(`window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }))`)
await sleep(250)
out.afterEscape = await evaluate(`(function(){ return { text: document.getElementById('root').innerText.replace(/\\n+/g,' | '), suspended: window.__dsh_state.suspended, value: window.__dsh_state.value.hotkey.get() }; })()`)

console.log(JSON.stringify(out, null, 1))
ws.close()
proc.kill()
process.exit(0)
