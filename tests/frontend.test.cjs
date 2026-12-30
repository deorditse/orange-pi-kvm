const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');
// Existing operational fixtures explicitly model a server-verified generation.
const resolvedUpdate = {job_id:'a'.repeat(32),phase:'unchanged',installed_sha:'b'.repeat(40),available_sha:'b'.repeat(40),resolved:true,can_continue:false,acknowledged:false,error:null};
const verifiedSetup = {complete:true,step:'ready',wifi_ready:true,tailscale_ready:true,update:resolvedUpdate};

test('wizard keeps radio recovery in the Wi-Fi step and authorization before the long guide', () => {
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  const recovery = html.indexOf('Одна радиокарта:');
  assert(recovery > html.indexOf('id="wizardWifi"') && recovery < html.indexOf('id="wizardTailscale"'),
    'Radio handoff instructions must not crowd the Tailscale and verification steps');
  assert(html.indexOf('id="tailscaleLogin"') < html.indexOf('class="remote-guide"'),
    'Show the primary authorization action before detailed instructions on a phone');
});

// Small deterministic DOM boundary: execute the shipped script, not a copy of it.
function page(status = {onboarding_complete: false, setup:verifiedSetup}, protocol = 'https:', routes = {}) {
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  class Element {
    constructor(id) {
      this.id = id; this.value = ''; this.checked = false; this.disabled = false;
      this.hidden = false; this.textContent = ''; this.children = []; this.dataset = {};
      const classes = new Set();
      this.classList = {add: x => classes.add(x), remove: x => classes.delete(x),
        contains: x => classes.has(x), toggle: (x, yes) => yes ? classes.add(x) : classes.delete(x)};
    }
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute(k,v) {this[k] = v;}
    removeAttribute(k) {delete this[k];}
    focus() {}
    click() {return this.onclick?.({preventDefault() {}});}
    requestPointerLock() {document.pointerLockElement = this;}
    requestFullscreen() {document.fullscreenElement = this;}
  }
  const elements = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m => [m[1], new Element(m[1])]));
  const tabs = [...html.matchAll(/class="tab[^"]*" data-panel="([^"]+)"/g)].map(m => {
    const e = new Element(); e.dataset.panel = m[1]; return e;
  });
  const document = {getElementById: id => elements[id] || null, createElement: () => new Element(),
    body: new Element(), addEventListener(name, fn) {this['on' + name] = fn;},
    querySelector: q => tabs.find(t => q.includes(t.dataset.panel)),
    querySelectorAll: q => q === '.tab' ? tabs : [...tabs, ...Object.values(elements)],
    exitPointerLock() {this.pointerLockElement = null; this.onpointerlockchange?.();},
    exitFullscreen() {this.fullscreenElement = null; this.onfullscreenchange?.();}};
  const calls = [], sockets = [], intervals = [], timeouts = [];
  class WebSocket {
    static OPEN = 1;
    constructor(url) {this.url = url; this.readyState = 1; this.bufferedAmount = 0; this.sent = []; sockets.push(this);}
    send(data) {this.sent.push(JSON.parse(data)); if (this.autoBuffer) this.bufferedAmount += Buffer.byteLength(data);}
    close() {
      this.readyState = 2;
      if (!this.deferClose) this.finishClose();
    }
    finishClose() {this.readyState = 3; this.onclose?.({code:1000});}
  }
  let response = {ok: true, message: 'saved'};
  const window = {open() {throw Error('Use an explicit safe link, not an async popup');}};
  let now = 0;
  const context = {document, window, performance:{now:()=>now}, location: {protocol, host: 'kvm.local'}, WebSocket,
    URL, console, confirm: () => true,
    setTimeout: fn => {timeouts.push(fn); return timeouts.length;}, clearTimeout() {}, setInterval: fn => intervals.push(fn), clearInterval() {},
    fetch: async (url, options = {}) => {
      calls.push({url, ...options, body: options.body ? JSON.parse(options.body) : undefined});
      const data = await (routes[url] ?? (url === '/api/auth/session' ? {authenticated:Boolean(status.onboarding_complete), password_change_required:false, factory_login_available:false, username:'admin', csrf_token:'csrf-fixture'} : url === '/api/status' ? status : url === '/api/setup/update/status' ? status.setup?.update : url === '/api/network/scan' ? {networks: []} : response));
      if (data instanceof Error) throw data;
      return {ok: !data?.detail, status: data?.httpStatus || (data?.detail ? 400 : 200), json: async () => data};
    }};
  vm.runInNewContext(fs.readFileSync(path.join(root, 'web/app.js'), 'utf8'), context);
  return {elements, calls, document, window, sockets, intervals, timeouts, status,
    elapse(ms) {now += ms;},
    setResponse(v) {response = v;},
    async settle() {await new Promise(setImmediate);},
    async submit(id) {await elements[id].onsubmit({preventDefault() {}});}};
}

test('layout is plain and supports mobile controls without fixed-width forms', () => {
  const css = fs.readFileSync(path.join(root, 'web/style.css'), 'utf8');
  assert.doesNotMatch(css, /gradient\(/);
  assert.match(css, /min-height:\s*44px/);
  assert.match(css, /minmax\(0,\s*1fr\)/);
  assert.match(css, /@media\s*\(max-width:\s*640px\)/);
});

test('everyday surface has only screen actions and one settings entry; advanced starts closed', () => {
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  const header = html.match(/<header>[\s\S]*?<\/header>/)[0];
  assert.match(header, /id="capture"[^>]*>Подключиться</);
  assert.match(header, /Настройки/);
  assert.doesNotMatch(header, /id="cad"|Захватить|data-panel="statusPanel"/);
  assert.match(html, /<details id="advancedSettings" hidden>/);
  const advanced = html.split('<details id="advancedSettings" hidden>')[1].split('</details>')[0];
  for (const id of ['hostnameForm', 'videoSettings', 'updateStatus', 'statusGrid', 'serviceName', 'reboot', 'keyboardState']) assert.ok(advanced.includes(`id="${id}"`), id);
  assert.match(html, /<details id="wifiSection">/);
  assert.match(html, /<details id="credentialsSection">/);
});

test('connect toggles to disconnect, navigation releases and returning never reconnects', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  assert.equal(p.elements.capture.textContent, 'Подключиться');
  assert.equal(p.elements.cad.disabled, false);
  p.elements.capture.click();
  p.sockets[0].onopen();
  assert.equal(p.elements.capture.textContent, 'Отключиться');
  assert.equal(p.elements.cad.disabled, false);
  p.elements.capture.click();
  assert.equal(p.sockets[0].readyState, 3);
  assert.equal(p.elements.capture.textContent, 'Подключиться');
  assert.equal(p.elements.cad.disabled, false);
  p.elements.capture.click(); p.sockets[1].onopen();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.sockets[1].sent.at(-1).type, 'release');
  assert.equal(p.sockets[1].readyState, 3);
  assert.equal(p.elements.capture.hidden, true);
  p.document.querySelector('[data-panel="kvmPanel"]').click();
  assert.equal(p.sockets.length, 2);
  assert.equal(p.elements.capture.hidden, false);
  assert.equal(p.elements.capture.textContent, 'Подключиться');
});

test('input heartbeat keeps only an explicitly opened controller alive without HID events', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  assert.equal(p.sockets.length, 0);
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  assert.equal(p.intervals.length, 2, 'Control needs its own liveness timer in addition to status polling');
  p.intervals.at(-1)();
  assert.deepEqual(channel.sent, [{type:'ping'}]);
});

test('input heartbeat cannot leak from a departed or superseded controller', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const old = p.sockets[0]; old.onopen();
  const stale = p.intervals.at(-1);
  p.elements.release.click();
  const oldSent = old.sent.length;
  p.elements.capture.click(); const current = p.sockets[1]; current.onopen();
  stale();
  assert.equal(old.sent.length, oldSent);
  assert.deepEqual(current.sent, []);
  p.intervals.at(-1)();
  assert.deepEqual(current.sent, [{type:'ping'}]);
  p.document.hidden = true; p.document.onvisibilitychange();
  const currentSent = current.sent.length;
  p.intervals.at(-1)();
  assert.equal(current.sent.length, currentSent);
  assert.equal(p.sockets.length, 2, 'Liveness never reacquires control');
});

test('input heartbeat uses the same bounded backpressure contract as input', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 4096;
  p.intervals.at(-1)();
  assert.deepEqual(channel.sent, []);
  assert.equal(channel.readyState, 3);
  assert.match(p.elements.status.textContent, /не подтверждено/);
});

test('high-frequency mouse movement coalesces without losing relative displacement', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  for (let i=0;i<20;i++) p.document.onmousemove({movementX:3,movementY:-1});
  assert.deepEqual(p.sockets[0].sent, [{type:'mouse',dx:3,dy:-1,wheel:0,buttons:0}], 'First motion must not wait for the batching timer');
  const flush = p.timeouts.at(-1);
  assert.equal(typeof flush, 'function');
  flush();
  assert.deepEqual(p.sockets[0].sent, [
    {type:'mouse',dx:3,dy:-1,wheel:0,buttons:0},
    {type:'mouse',dx:19*3,dy:-19,wheel:0,buttons:0},
  ]);
});

test('socket backpressure retains one summed motion until the transport drains', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 256;
  for (let i=0;i<100;i++) p.document.onmousemove({movementX:3,movementY:-2});
  p.timeouts.at(-1)();
  assert.deepEqual(channel.sent, [], 'Do not add motion to a nonempty TCP send queue');
  channel.bufferedAmount = 0;
  const drain = p.timeouts.at(-1); drain(); drain();
  assert.deepEqual(channel.sent, [{type:'mouse',dx:300,dy:-200,wheel:0,buttons:0}]);
});

test('a key-up boundary fails closed rather than overtaking blocked motion', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  channel.bufferedAmount = 256;
  p.document.onmousemove({movementX:4,movementY:2});
  const stale = p.timeouts.at(-1);
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  assert.equal(channel.readyState, 3, 'A blocked boundary terminates control for server disconnect cleanup');
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.elements.status.className, 'bad');
  assert.match(p.elements.status.textContent, /не подтверждено/);
  channel.bufferedAmount = 0; stale();
  assert.deepEqual(channel.sent, [{type:'key',code:'KeyA',down:true}]);
});

test('critical key-up does not enter an already congested websocket queue', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 4096;
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  assert.deepEqual(channel.sent, []);
  assert.equal(channel.readyState, 3);
  assert.equal(p.elements.status.className, 'bad');
});

test('blur reports an unconfirmed release when the transport is congested', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 4096; p.window.onblur();
  assert.deepEqual(channel.sent, []);
  assert.equal(channel.readyState, 3);
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.elements.status.className, 'bad');
  assert.match(p.elements.status.textContent, /не подтверждено/);
});

test('motion older than 100ms is not replayed even if the socket has drained', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 256;
  p.document.onmousemove({movementX:4,movementY:2});
  p.elapse(100); channel.bufferedAmount = 0;
  p.timeouts.at(-1)();
  assert.deepEqual(channel.sent, []);
  assert.equal(channel.readyState, 3);
  assert.equal(p.elements.status.className, 'bad');
});

test('large relative displacement is preserved in server-range reports', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 1;
  p.document.onmousemove({movementX:3000,movementY:-3000});
  p.document.onmousemove({movementX:3000,movementY:-3000});
  channel.bufferedAmount = 0; p.timeouts.at(-1)();
  assert.equal(channel.sent.reduce((n,m)=>n+m.dx,0), 6000);
  assert.equal(channel.sent.reduce((n,m)=>n+m.dy,0), -6000);
  assert.ok(channel.sent.every(m=>Math.abs(m.dx)<=4096 && Math.abs(m.dy)<=4096), 'The server clamps larger reports');
});

test('motion capacity overflow fails closed instead of losing relative displacement silently', async () => {
  for (const buffered of [0, 1]) {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
    channel.bufferedAmount = buffered;
    p.document.onmousemove({movementX:32769,movementY:0});
    assert.deepEqual(channel.sent, []);
    assert.equal(channel.readyState, 3);
    assert.equal(p.elements.status.className, 'bad');
  }
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.bufferedAmount = 1;
  for (let i=0;i<9;i++) p.document.onmousemove({movementX:4096,movementY:0});
  assert.equal(channel.readyState, 3, 'Summed pending motion has the same capacity bound');
});

test('a websocket send failure closes control instead of silently losing a key release', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.send = () => {throw new Error('transport failed');};
  assert.doesNotThrow(()=>p.document.onkeyup({code:'KeyA',preventDefault(){}}));
  assert.equal(channel.readyState, 3);
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.elements.status.className, 'bad');
});

test('a queued key report that does not drain times out even without subsequent input', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.autoBuffer = true;
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  assert.ok(channel.bufferedAmount > 0);
  const watch = p.timeouts.at(-1);
  assert.equal(typeof watch, 'function', 'Transport progress needs a watchdog even with no mouse movement');
  p.elapse(100); watch();
  assert.equal(channel.readyState, 3);
  assert.equal(p.elements.status.className, 'bad');
});

test('an observed drain starts a fresh transport deadline and invalidates the old watchdog', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen(); channel.autoBuffer = true;
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  const stale = p.timeouts.at(-1);
  p.elapse(99); channel.bufferedAmount = 0;
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  const fresh = p.timeouts.at(-1);
  p.elapse(1); stale();
  assert.equal(channel.readyState, 1, 'A drained old batch must not close a fresh report');
  assert.notEqual(fresh, stale);
  p.elapse(99); fresh();
  assert.equal(channel.readyState, 3);
});

test('CAD flushes pending movement before its reliable event boundary', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  p.document.onmousemove({movementX:1,movementY:0});
  p.document.onmousemove({movementX:7,movementY:2});
  const stale = p.timeouts.at(-1);
  p.elements.cad.click(); stale();
  assert.deepEqual(channel.sent, [
    {type:'mouse',dx:1,dy:0,wheel:0,buttons:0},
    {type:'mouse',dx:7,dy:2,wheel:0,buttons:0},
    {type:'cad'},
  ]);
});

test('departure on a closing transport reports that release is unconfirmed', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  channel.readyState = 2; p.window.onblur();
  assert.deepEqual(channel.sent, []);
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.elements.status.className, 'bad');
  assert.match(p.elements.status.textContent, /не подтверждено/);
});

test('an empty batching slot cannot delay fresh motion across a key boundary', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  p.document.onmousemove({movementX:1,movementY:0});
  channel.bufferedAmount = 1;
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  channel.bufferedAmount = 0;
  p.document.onmousemove({movementX:9,movementY:0});
  assert.deepEqual(channel.sent.at(-1), {type:'mouse',dx:9,dy:0,wheel:0,buttons:0});
});

test('deferred pointer-lock cleanup cannot erase a failed-release warning', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  p.document.exitPointerLock = () => {p.document.pointerLockElement = null;};
  channel.bufferedAmount = 4096; p.window.onblur();
  assert.equal(p.elements.status.className, 'bad');
  p.document.onpointerlockchange();
  await p.intervals[0]();
  assert.equal(p.elements.status.className, 'bad');
  assert.match(p.elements.status.textContent, /не подтверждено/);
  p.elements.capture.click(); p.sockets[1].onopen();
  assert.equal(p.elements.status.className, 'ok', 'Only explicit reconnection clears the failure');
});

// Characterization: all ordinary event boundaries share the same ordered flush.
for (const [name, invoke, boundary] of [
  ['button-down', p=>p.document.onmousedown({button:0,preventDefault(){}}), {type:'mouse',dx:0,dy:0,wheel:0,buttons:1}],
  ['button-up', p=>p.document.onmouseup({button:0,preventDefault(){}}), {type:'mouse',dx:0,dy:0,wheel:0,buttons:0}],
  ['wheel', p=>p.document.onwheel({deltaY:-10,preventDefault(){}}), {type:'mouse',dx:0,dy:0,wheel:-1,buttons:0}],
  ['key-down', p=>p.document.onkeydown({code:'KeyB',repeat:false,preventDefault(){}}), {type:'key',code:'KeyB',down:true}],
  ['key-up', p=>p.document.onkeyup({code:'KeyB',preventDefault(){}}), {type:'key',code:'KeyB',down:false}],
]) {
  test(`${name} preserves pending motion ordering and invalidates its timer`, async () => {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
    p.document.onmousemove({movementX:1,movementY:0});
    p.document.onmousemove({movementX:5,movementY:2});
    const stale = p.timeouts.at(-1); invoke(p); stale();
    assert.deepEqual(channel.sent, [
      {type:'mouse',dx:1,dy:0,wheel:0,buttons:0},
      {type:'mouse',dx:5,dy:2,wheel:0,buttons:0}, boundary,
    ]);
  });
  test(`${name} closes rather than silently dropping a congested boundary`, async () => {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
    channel.bufferedAmount = 4096; invoke(p);
    assert.deepEqual(channel.sent, []);
    assert.equal(channel.readyState, 3);
    assert.equal(p.elements.status.className, 'bad');
  });
}

test('an old-session transport watchdog cannot close the explicitly acquired replacement', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const old = p.sockets[0]; old.onopen(); old.autoBuffer = true;
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  const stale = p.timeouts.at(-1);
  await p.elements.logout.click();
  p.setResponse({authenticated:true,password_change_required:false,csrf_token:'next'});
  p.elements.loginPassword.value = 'fixture'; await p.submit('loginForm');
  assert.equal(p.sockets.length, 1, 'Authentication does not acquire control');
  p.elements.capture.click(); const fresh = p.sockets[1]; fresh.onopen(); fresh.autoBuffer = true;
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  const watch = p.timeouts.at(-1);
  p.elapse(100); stale();
  assert.equal(fresh.readyState, 1);
  watch(); assert.equal(fresh.readyState, 3);
});

test('a new authentication attempt cannot send immediate input on the old control epoch', async () => {
  const login = deferred();
  const p = page({onboarding_complete:true, setup:verifiedSetup}, 'https:', {'/api/auth/login':login.promise}); await p.settle();
  p.elements.capture.click(); const channel = p.sockets[0]; channel.onopen();
  p.elements.loginPassword.value = 'fixture'; const flight = p.submit('loginForm');
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  assert.deepEqual(channel.sent, []);
  assert.equal(channel.readyState, 3);
  login.resolve({authenticated:false}); await flight;
});

test('pending motion reaches its old button state before a click boundary', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  p.document.onmousemove({movementX:12,movementY:-4});
  p.document.onmousedown({button:0,preventDefault(){}});
  assert.deepEqual(p.sockets[0].sent, [
    {type:'mouse',dx:12,dy:-4,wheel:0,buttons:0},
    {type:'mouse',dx:0,dy:0,wheel:0,buttons:1},
  ]);
  p.timeouts.at(-1)();
  assert.equal(p.sockets[0].sent.length, 2, 'A stale timer cannot repeat a flushed displacement');
});

test('release discards pending motion before a fresh controller epoch', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  p.sockets[0].bufferedAmount = 1;
  p.document.onmousemove({movementX:70,movementY:8});
  const stale = p.timeouts.at(-1);
  p.window.onblur();
  assert.deepEqual(p.sockets[0].sent, [{type:'release'}]);
  p.elements.capture.click(); p.sockets[1].onopen();
  p.sockets[1].bufferedAmount = 1;
  p.document.onmousemove({movementX:4,movementY:1});
  const fresh = p.timeouts.at(-1);
  assert.notEqual(fresh, stale, 'New control must own a new pending motion slot');
  stale();
  assert.deepEqual(p.sockets[1].sent, []);
  p.sockets[1].bufferedAmount = 0;
  fresh();
  assert.deepEqual(p.sockets[1].sent, [{type:'mouse',dx:4,dy:1,wheel:0,buttons:0}]);
});

test('manually connected LAN is displayed ready without a project profile name', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup, network:{mode:'other',state:'connected',connection:'resume-wifi'}});
  await p.settle();
  assert.equal(p.elements.networkState.className, 'ok');
});


test('configured settings change hostname, credentials and Wi-Fi independently', async () => {
  const p = page({onboarding_complete: true, setup:verifiedSetup, hostname:'old-kvm'}); await p.settle();
  assert.equal(p.elements.deviceSettings.hidden, false);
  p.elements.settingsHostname.value = 'new-kvm';
  assert.ok(p.elements.hostnamePassword, 'Hostname change requires reauthentication');
  p.elements.hostnamePassword.value = 'old-secret';
  await p.submit('hostnameForm');
  assert.equal(p.calls.find(c => c.url === '/api/settings/hostname').body.hostname, 'new-kvm');
  assert.equal(p.calls.find(c => c.url === '/api/settings/hostname').body.current_password, 'old-secret');
  assert.equal(p.elements.hostnamePassword.value, '');
  p.elements.currentPassword.value = 'old-secret'; p.elements.currentUsername.value = 'owner';
  p.elements.newUsername.value = 'operator'; p.elements.newPassword.value = 'new-secret';
  await p.submit('credentialsForm');
  const credentials = p.calls.find(c => c.url === '/api/settings/credentials').body;
  assert.equal(credentials.current_password, 'old-secret');
  assert.equal(credentials.username, 'operator');
  assert.equal(p.elements.currentPassword.value, '');
  assert.equal(p.elements.newPassword.value, '');
  assert.match(p.elements.credentialsResult.textContent, /вой[тд]и|аутентификац/i);
  p.elements.loginPassword.value = 'LOCAL-fixture-new'; p.setResponse(normal); await p.submit('loginForm');
  p.setResponse({ok:true});
  p.elements.settingsSsid.value = 'office'; p.elements.settingsWifiPassword.value = 'wifi-secret';
  await p.submit('wifiForm');
  assert.equal(p.calls.find(c => c.url === '/api/network/connect').body.ssid, 'office');
  assert.equal(p.calls.some(c => c.url === '/api/setup/complete'), false);
  assert.equal(p.elements.settingsWifiPassword.value, '');
});

test('Tailscale link and auth-key actions never submit Wi-Fi or open an async popup', async () => {
  const p = page({onboarding_complete: true, setup:verifiedSetup}); await p.settle();
  p.setResponse({url:'https://login.tailscale.com/a/test'});
  await p.elements.tailscaleLogin.click();
  const login = p.calls.find(c => c.url === '/api/tailscale/login');
  assert.deepEqual(login.body, {});
  assert.equal(p.elements.tailscaleUrl.href, 'https://login.tailscale.com/a/test');
  assert.equal(p.elements.tailscaleUrl.rel, 'noopener noreferrer');
  assert.equal(p.elements.tailscaleUrl.hidden, false);
  p.elements.tailscaleKey.value = 'tskey-auth-secret';
  p.setResponse({ok:true});
  await p.submit('tailscaleKeyForm');
  assert.deepEqual(p.calls.find(c => c.url === '/api/tailscale/key').body, {auth_key:'tskey-auth-secret'});
  assert.equal(p.elements.tailscaleKey.value, '');
});

test('Tailscale rejects an untrusted link and reports failure without disabling settings', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.setResponse({url:'javascript:alert(1)'});
  await p.elements.tailscaleLogin.click();
  assert.equal(p.elements.tailscaleUrl.hidden, true);
  assert.match(p.elements.tailscaleResult.textContent, /недопустим/i);
  p.setResponse({detail:'Tailscale unavailable'});
  p.elements.tailscaleKey.value = 'secret';
  await p.submit('tailscaleKeyForm');
  assert.equal(p.elements.tailscaleResult.textContent, 'Tailscale unavailable');
  assert.equal(p.elements.tailscaleKey.value, '');
  assert.equal(p.elements.deviceSettings.hidden, false);
});



test('settings report missing capture, independent services, revisions and rollback errors', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup, video:false, video_service:true, keyboard:true, mouse:false,
    hostname:'desk-kvm', network:{mode:'client', connection:'office', addresses:['192.168.0.5']},
    tailscale:{connected:false, state:'NeedsLogin', error:'daemon offline'},
    }, 'https:', {'/api/updates/status':{installed_sha:'a'.repeat(40), available_sha:'b'.repeat(40), last_check:'offline', error:'fetch failed', rollback_error:'restore failed'}});
  await p.settle();
  assert.ok(p.elements.captureNotice, 'Missing capture notice exists');
  assert.match(p.elements.captureNotice.textContent, /UVC|HDMI/);
  assert.equal(p.elements.video.src, undefined, 'Do not load unavailable/auth-blocked stream');
  assert.match(p.elements.updateStatus.textContent, /aaaaaaaa/);
  assert.match(p.elements.updateStatus.textContent, /bbbbbbbb/);
  assert.match(p.elements.updateStatus.textContent, /fetch failed/);
  assert.match(p.elements.updateStatus.textContent, /restore failed/);
  assert.match(p.elements.tailscaleStatus.textContent, /NeedsLogin/);
  assert.match(p.elements.tailscaleStatus.textContent, /daemon offline/);
  assert.equal(p.elements.settingsHostname.value, 'desk-kvm');
  p.elements.settingsHostname.value = 'editing';
  await p.intervals[0]();
  assert.equal(p.elements.settingsHostname.value, 'editing', 'Polling must not overwrite edits');
  assert.equal(p.elements.remoteSettings.hidden, false);
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  assert.match(html, /id="setupPanel"[\s\S]*id="videoForm"[\s\S]*id="statusPanel"/, 'Video settings belong to unified settings');
});

test('release button exits pointer lock and input is released on fullscreen exit, blur and tab switch', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.screen.click();
  p.document.onkeydown({code:'KeyA', repeat:false, preventDefault() {}});
  assert.equal(p.sockets[0].sent.at(-1).type, 'key');
  p.elements.release.click();
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.sockets[0].sent.at(-1).type, 'release');
  p.document.fullscreenElement = null; p.document.onfullscreenchange();
  assert.equal(p.sockets[0].sent.at(-1).type, 'release');
  p.window.onblur();
  assert.equal(p.sockets[0].sent.at(-1).type, 'release');
  p.elements.screen.click();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.document.pointerLockElement, null);
  assert.equal(p.sockets[0].sent.at(-1).type, 'release');
});

test('a hidden document releases input and pauses video without hidden polling reconnect', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,video:true,video_service:true}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  p.sockets[0].bufferedAmount = 1;
  p.document.onmousemove({movementX:3,movementY:2});
  const staleMotion=p.timeouts.at(-1);
  p.document.hidden=true; p.document.onvisibilitychange?.();
  assert.equal(p.elements.video.src,undefined,'An invisible document must release its video connection');
  assert.equal(p.document.pointerLockElement,null);
  assert.equal(p.sockets[0].readyState,3);
  assert.deepEqual(p.sockets[0].sent,[{type:'release'}]);
  await p.intervals[0]();
  assert.equal(p.elements.video.src,undefined);
  p.document.hidden=false; p.document.onvisibilitychange?.();
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  staleMotion();
  assert.deepEqual(p.sockets[0].sent,[{type:'release'}]);
  assert.equal(p.sockets.length,1,'Visible again must not reacquire input');
});

test('settings close the video connection until the screen is visible again', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,video:true,video_service:true}); await p.settle();
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.elements.video.src,undefined,'Hidden settings must not retain an active video viewer');
  await p.intervals[0]();
  assert.equal(p.elements.video.src,undefined,'Polling must not reconnect hidden video');
  p.document.querySelector('[data-panel="kvmPanel"]').click();
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  assert.equal(p.sockets.length,0,'Resuming video never reacquires HID');
});

test('status polling preserves the settings surface and hidden screen toolbar without reacquiring input', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,video:true,video_service:true}); await p.settle();
  const settingsTab=p.document.querySelector('[data-panel="setupPanel"]');
  const screenTab=p.document.querySelector('[data-panel="kvmPanel"]');
  assert.equal(p.elements.capture.hidden,false);
  assert.equal(p.elements.fullscreen.hidden,false);
  p.elements.capture.click();
  settingsTab.click();
  assert.equal(p.elements.capture.hidden,true);
  assert.equal(p.elements.fullscreen.hidden,true);
  assert.equal(settingsTab.hidden,true,'Settings entry hides while already in settings');
  assert.equal(p.elements.backToScreen.hidden,false);
  assert.equal(p.sockets[0].readyState,3);
  assert.equal(p.document.pointerLockElement,null);
  for (let poll=0;poll<2;poll++) {
    await p.intervals[0]();
    assert.equal(p.elements.capture.hidden,true,'A status poll must not restore screen actions in settings');
    assert.equal(p.elements.fullscreen.hidden,true);
    assert.equal(p.elements.settingsEntry.hidden,true);
    assert.equal(settingsTab.hidden,true);
    assert.equal(p.elements.backToScreen.hidden,false);
    assert.equal(p.elements.setupPanel.classList.contains('active'),true);
    assert.equal(p.elements.kvmPanel.classList.contains('active'),false);
    assert.equal(p.sockets.length,1);
    assert.equal(p.document.pointerLockElement,null);
  }
  screenTab.click();
  await p.intervals[0]();
  assert.equal(p.elements.setupPanel.classList.contains('active'),false);
  assert.equal(p.elements.kvmPanel.classList.contains('active'),true);
  assert.equal(p.elements.capture.hidden,false);
  assert.equal(p.elements.fullscreen.hidden,false);
  assert.equal(p.elements.settingsEntry.hidden,false);
  assert.equal(settingsTab.hidden,false);
  assert.equal(p.sockets.length,1,'Returning to the screen must not reacquire input');
  assert.equal(p.document.pointerLockElement,null);
});
test('opening settings never claims the exclusive KVM input socket', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  assert.equal(p.sockets.length, 0);
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.sockets.length, 0);
  p.elements.capture.click();
  assert.equal(p.sockets.length, 1, 'Only explicit capture opens a control session');
});

test('leaving control relinquishes the exclusive socket without background reconnect', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.sockets[0].readyState, 3);
  assert.equal(p.timeouts.length, 0);
  p.elements.capture.click();
  p.sockets.at(-1).onclose({code:4429});
  assert.equal(p.timeouts.length, 0, 'Another active controller must not cause reconnect churn');
  assert.match(p.elements.status.textContent, /друг|занят|сесси/i);
});


test('network handoff displays durable transaction and reconnect addresses, then refreshes after reconnect', async () => {
  const routes = {'/api/network/transaction':{id:'a'.repeat(32), state:'failed',
    error:'Previous Wi-Fi restored', addresses:['http://192.168.4.1/']}};
  const p = page({onboarding_complete:true, setup:verifiedSetup}, 'https:', routes); await p.settle();
  assert.ok(p.elements.networkTransaction, 'Durable handoff result is available after page reload');
  assert.match(p.elements.networkTransaction.textContent, /Previous Wi-Fi restored/);
  p.setResponse({id:'b'.repeat(32), state:'pending', addresses:['https://desk-kvm.local/']});
  p.elements.settingsSsid.value = 'office'; p.elements.settingsWifiPassword.value = 'secret';
  await p.submit('wifiForm');
  assert.match(p.elements.networkTransaction.textContent, /pending/);
  assert.match(p.elements.networkTransaction.textContent, /https:\/\/desk-kvm.local\//);
  routes['/api/network/transaction'] = {id:'b'.repeat(32), state:'succeeded', addresses:['https://192.168.0.5/']};
  await p.intervals[0]();
  assert.match(p.elements.networkTransaction.textContent, /succeeded/);
  assert.match(p.elements.networkTransaction.textContent, /192.168.0.5/);
});


test('losing transport during handoff reports unknown outcome rather than claiming failure or success', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.setResponse(new Error('Failed to fetch'));
  p.elements.settingsWifiPassword.value = 'secret';
  await p.submit('wifiForm');
  assert.match(p.elements.wifiResult.textContent, /неизвестен|переподключ/i);
  assert.equal(p.elements.settingsWifiPassword.value, '');
});

test('scan failures remain visible in normal settings with manual SSID fallback', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}, 'https:', {'/api/network/scan':{detail:'Radio unavailable'}});
  await p.settle();
  assert.match(p.elements.scanResult.textContent, /SSID.*вручную|введите.*SSID/i);
  assert.match(p.elements.scanResult.textContent, /Radio unavailable/);
  assert.equal(p.elements.scanWifi.disabled, false);
  assert.equal(p.elements.settingsSsid.disabled, false);
});

test('missing capture uses one actionable message and technical details stay in advanced settings', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup, video:false, tailscale:{state:'NeedsLogin', error:'daemon offline'}}); await p.settle();
  assert.match(p.elements.captureNotice.textContent, /Подключите.*HDMI/i);
  assert.doesNotMatch(p.elements.captureNotice.textContent, /Cedrus|UVC|dev\/video|HID/);
  assert.equal(p.elements.tailscaleSummary.textContent, 'Не подключён');
  assert.match(p.elements.tailscaleStatus.textContent, /NeedsLogin/);
});



test('CAD timeout, navigation and failed acknowledgement close its transient session without reconnect', async () => {
  for (const reason of ['timeout', 'navigation', 'error']) {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.cad.click(); const channel = p.sockets[0]; channel.onopen();
    if (reason === 'timeout') p.timeouts[0]();
    if (reason === 'navigation') p.document.querySelector('[data-panel="setupPanel"]').click();
    if (reason === 'error') channel.onmessage({data:JSON.stringify({ok:false,error:'HID unavailable'})});
    assert.equal(channel.readyState, 3, reason);
    assert.deepEqual(channel.sent.at(-1), {type:'release'});
    assert.equal(p.sockets.length, 1);
    assert.equal(p.elements.cad.disabled, false);
  }
});

for (const event of ['error', 'success message', 'failure message', 'malformed message']) {
  test(`canceled connecting CAD ${event} cannot affect its replacement`, async () => {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.cad.click();
    const old = p.sockets[0]; old.readyState = 0; old.deferClose = true;
    p.document.querySelector('[data-panel="setupPanel"]').click();
    assert.equal(old.readyState, 2, 'Cancellation has not delivered the close callback yet');
    p.document.querySelector('[data-panel="kvmPanel"]').click();
    p.elements.cad.click();
    const current = p.sockets[1]; current.readyState = 0;
    const pending = p.elements.cadResult.textContent;
    if (event === 'error') old.onerror();
    else old.onmessage({data:event === 'malformed message' ? '{' : JSON.stringify({ok:event === 'success message', error:'old failure'})});
    assert.equal(current.readyState, 0, 'Old event must not close the new connecting socket');
    assert.equal(p.elements.cadResult.textContent, pending);
    assert.equal(p.elements.cad.disabled, true);
    old.onopen(); old.finishClose();
    assert.deepEqual(old.sent, [], 'Canceled connection must never send CAD');
    assert.equal(p.elements.cadResult.textContent, pending);
    current.readyState = 1; current.onopen();
    assert.deepEqual(current.sent, [{type:'cad'}]);
    current.onmessage({data:JSON.stringify({ok:true})});
    assert.equal(p.elements.cadResult.textContent, 'Комбинация отправлена');
    assert.equal(current.readyState, 3);
    assert.deepEqual(current.sent.at(-1), {type:'release'});
    assert.equal(p.elements.cad.disabled, false);
    assert.equal(p.sockets.length, 2, 'Cleanup must not reconnect');
  });
}

test('a queued canceled CAD timeout cannot close its replacement or consume its timeout', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.cad.click();
  const old = p.sockets[0]; old.readyState = 0; old.deferClose = true;
  const queuedTimeout = p.timeouts[0];
  p.document.querySelector('[data-panel="setupPanel"]').click();
  p.document.querySelector('[data-panel="kvmPanel"]').click();
  p.elements.cad.click();
  const current = p.sockets[1]; current.onopen();
  const pending = p.elements.cadResult.textContent;
  queuedTimeout();
  assert.equal(current.readyState, 1);
  assert.equal(p.elements.cadResult.textContent, pending);
  assert.equal(p.elements.cad.disabled, true);
  old.finishClose();
  p.timeouts[1]();
  assert.equal(current.readyState, 3);
  assert.deepEqual(current.sent.at(-1), {type:'release'});
  assert.match(p.elements.cadResult.textContent, /Нет ответа/);
  assert.equal(p.elements.cad.disabled, false);
});

for (const event of ['open', 'failure message', 'malformed message', 'close']) {
  test(`canceled input ${event} cannot overwrite replacement connection UI`, async () => {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
    p.elements.capture.click();
    const old = p.sockets[0]; old.readyState = 0; old.deferClose = true;
    p.document.querySelector('[data-panel="setupPanel"]').click();
    p.document.querySelector('[data-panel="kvmPanel"]').click();
    p.elements.capture.click();
    const current = p.sockets[1]; current.readyState = 0;
    const before = [p.elements.status.textContent, p.elements.status.className, p.elements.technicalDetails.textContent];
    if (event === 'open') old.onopen();
    else if (event === 'close') old.finishClose();
    else old.onmessage({data:event === 'malformed message' ? '{' : JSON.stringify({ok:false,error:'obsolete failure'})});
    assert.deepEqual([p.elements.status.textContent, p.elements.status.className, p.elements.technicalDetails.textContent], before);
    assert.equal(current.readyState, 0);
    assert.equal(p.elements.capture.textContent, 'Отключиться');
    assert.equal(p.document.pointerLockElement, p.elements.screen);
    current.readyState = 1; current.onopen();
    assert.equal(p.elements.status.textContent, 'Управление подключено');
    p.elements.release.click();
    assert.equal(current.readyState, 3);
    assert.deepEqual(current.sent.at(-1), {type:'release'});
    assert.equal(p.elements.capture.textContent, 'Подключиться');
  });
}

test('channel and stream errors use concise messages with technical detail kept out of the screen', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup, video:true, video_service:true}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  p.sockets[0].onmessage({data:JSON.stringify({ok:false,error:'HIDUnavailable /dev/hidg0'})});
  assert.doesNotMatch(p.elements.status.textContent, /HIDUnavailable|\/dev\//);
  assert.match(p.elements.technicalDetails.textContent, /HIDUnavailable/);
  p.elements.video.onerror();
  assert.equal(p.elements.captureNotice.hidden, false);
  assert.match(p.elements.captureNotice.textContent, /изображение|HDMI/);
  await p.intervals[0]();
  assert.equal(p.elements.captureNotice.hidden, false, 'Polling must not hide a failed stream');
});

test('CAD reuses an active controller without changing focus or releasing its session', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  p.elements.cad.click();
  assert.equal(p.sockets.length, 1);
  assert.deepEqual(p.sockets[0].sent.at(-1), {type:'cad'});
  assert.equal(p.document.pointerLockElement, p.elements.screen);
  assert.equal(p.sockets[0].readyState, 1);
  assert.equal(p.elements.capture.textContent, 'Отключиться');
});

test('CAD is an explicit screen action: wait for open, send, then release and close after acknowledgement', async () => {
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  assert.match(html, /<details id="screenAdvanced" hidden>[\s\S]*id="cad"[\s\S]*<\/details>/);
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  assert.equal(p.sockets.length, 0);
  p.elements.cad.click();
  assert.equal(p.sockets.length, 1);
  const channel = p.sockets[0];
  assert.equal(channel.url, 'wss://kvm.local/ws/input');
  assert.equal(channel.sent.length, 0, 'No send before open');
  channel.onopen();
  assert.deepEqual(channel.sent, [{type:'cad'}]);
  channel.onmessage({data:JSON.stringify({ok:true})});
  assert.deepEqual(channel.sent.at(-1), {type:'release'});
  assert.equal(channel.readyState, 3);
  assert.equal(p.elements.capture.textContent, 'Подключиться');
  assert.equal(p.document.pointerLockElement, undefined, 'CAD never captures focus');
  const restrictedPage = page({}, 'https:', {'/api/auth/session':{authenticated:true,password_change_required:true,factory_login_available:true,username:'admin',csrf_token:'LOCAL-restricted'}});
  await restrictedPage.settle(); restrictedPage.elements.cad.click();
  assert.equal(restrictedPage.sockets.length, 0);
});

test('public shell is login only, empty password and conditional factory hint, without protected requests', async () => {
  const routes = {'/api/auth/session':{authenticated:false,password_change_required:false,factory_login_available:true}};
  const p = page({}, 'https:', routes); await p.settle();
  assert.deepEqual(p.calls.map(c=>c.url), ['/api/auth/session']);
  assert.equal(p.elements.loginView.hidden, false);
  assert.equal(p.elements.dashboard.hidden, true);
  assert.equal(p.elements.passwordView.hidden, true);
  assert.equal(p.elements.loginUsername.value, 'admin');
  assert.equal(p.elements.loginPassword.value, '');
  assert.equal(p.elements.factoryHint.hidden, false);
  p.elements.capture.click(); p.elements.cad.click();
  assert.equal(p.sockets.length, 0);
  assert.equal(p.elements.video.src, undefined);
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
  assert.doesNotMatch(html, /bootstrapToken|bootstrapForm|setupForm|Обновить страницу и войти/);
  assert.match(html, /id="dashboard" hidden/);
  assert.match(html, /id="loginPassword"[^>]*type="password"/);
  assert.match(html, /<details id="renameLogin">/);
  const configured = page(); await configured.settle();
  assert.equal(configured.elements.factoryHint.hidden, true);
});
const restricted = {authenticated:true,password_change_required:true,factory_login_available:true,username:'admin',csrf_token:'restricted-csrf'};
const normal = {authenticated:true,password_change_required:false,factory_login_available:false,username:'admin',csrf_token:'normal-csrf'};
async function firstLogin(p) {
  p.elements.loginUsername.value = 'admin'; p.elements.loginPassword.value = 'LOCAL-fixture-current';
  p.setResponse(restricted);
  const pending = p.submit('loginForm');
  assert.equal(p.elements.loginPassword.value, '', 'Clear DOM immediately, not after request');
  await pending;
}
test('login and mandatory save use cookie JSON, volatile proof and fresh CSRF then open dashboard without reload', async () => {
  const p = page(); await p.settle(); await firstLogin(p);
  assert.equal(p.elements.loginView.hidden, true);
  assert.equal(p.elements.passwordView.hidden, false);
  assert.equal(p.elements.dashboard.hidden, true);
  assert.equal(p.elements.replacementUsername.value, 'admin');
  assert.deepEqual(p.calls.map(c=>c.url), ['/api/auth/session','/api/auth/login']);
  const login = p.calls.at(-1);
  assert.deepEqual(login.body, {username:'admin',password:'LOCAL-fixture-current'});
  assert.equal(login.credentials, 'same-origin');
  assert.equal(login.headers['X-CSRF-Token'], undefined);
  p.elements.firstPassword.value = p.elements.passwordConfirmation.value = 'LOCAL-fixture-new';
  p.elements.replacementUsername.value = 'ignored-closed';
  p.setResponse(normal); await p.submit('passwordForm'); await p.settle();
  const save = p.calls.find(c=>c.url === '/api/auth/password');
  assert.deepEqual(save.body, {password:'LOCAL-fixture-new',password_confirmation:'LOCAL-fixture-new',current_password:'LOCAL-fixture-current'});
  assert.equal(save.headers['X-CSRF-Token'], 'restricted-csrf');
  assert.equal(p.elements.firstPassword.value, ''); assert.equal(p.elements.passwordConfirmation.value, '');
  assert.equal(p.elements.dashboard.hidden, false); assert.equal(p.elements.passwordView.hidden, true);
  assert.ok(p.calls.some(c=>c.url === '/api/status'));
  assert.equal(p.sockets.length, 0);
  p.setResponse({ok:true}); await p.submit('videoForm');
  assert.equal(p.calls.at(-1).headers['X-CSRF-Token'], 'normal-csrf');
});
test('optional rename is explicit; restricted reload loses proof and repeats login without protected work', async () => {
  const p = page(); await p.settle(); await firstLogin(p);
  p.elements.renameLogin.open = true; p.elements.replacementUsername.value = 'owner';
  p.elements.firstPassword.value = p.elements.passwordConfirmation.value = 'LOCAL-fixture-new';
  p.setResponse({...normal, username:'owner'}); await p.submit('passwordForm');
  assert.equal(p.calls.find(c=>c.url === '/api/auth/password').body.username, 'owner');
  const reload = page({}, 'https:', {'/api/auth/session':restricted}); await reload.settle();
  assert.equal(reload.elements.loginView.hidden, false);
  assert.equal(reload.elements.passwordView.hidden, true);
  assert.deepEqual(reload.calls.map(c=>c.url), ['/api/auth/session']);
});
test('password-save error clears volatile proof and secrets, and requires a fresh login', async () => {
  const p = page(); await p.settle(); await firstLogin(p);
  p.elements.firstPassword.value = 'mismatch'; p.elements.passwordConfirmation.value = 'different';
  p.setResponse({detail:'Passwords do not match'}); await p.submit('passwordForm');
  assert.equal(p.elements.loginView.hidden, false);
  assert.match(p.elements.loginResult.textContent, /Passwords do not match/);
  assert.equal(p.elements.firstPassword.value, ''); assert.equal(p.elements.passwordConfirmation.value, '');
  const n = p.calls.length; await p.submit('passwordForm'); assert.equal(p.calls.length, n);
});
test('401 expiry releases input, removes stream and prevents polling/reconnect/protected writes', async () => {
  const routes = {}; const p = page({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true}, 'https:', routes); await p.settle();
  p.elements.capture.click(); p.sockets[0].onopen();
  routes['/api/status'] = {detail:'Session expired', httpStatus:401};
  await p.intervals[0]();
  assert.equal(p.elements.loginView.hidden, false); assert.equal(p.elements.dashboard.hidden, true);
  assert.equal(p.sockets[0].readyState, 3); assert.deepEqual(p.sockets[0].sent.at(-1), {type:'release'});
  assert.equal(p.elements.video.src, undefined);
  const n = p.calls.length; await p.intervals[0](); await p.submit('wifiForm'); p.elements.capture.click(); p.elements.cad.click();
  assert.equal(p.calls.length, n); assert.equal(p.sockets.length, 1);
});
test('logout uses current CSRF and same-origin cookies, releases control and shows login even on transport failure', async () => {
  for (const result of [{ok:true},new Error('offline')]) {
    const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle(); p.elements.capture.click();
    p.setResponse(result); await p.elements.logout.click();
    const request = p.calls.find(c=>c.url === '/api/auth/logout');
    assert.equal(request.headers['X-CSRF-Token'],'csrf-fixture'); assert.equal(request.credentials,'same-origin');
    assert.equal(p.elements.dashboard.hidden,true); assert.equal(p.elements.loginView.hidden,false);
    assert.equal(p.sockets[0].readyState,3);
  }
});
test('credential settings success returns to in-page login, without Basic popup guidance', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.elements.currentPassword.value = 'LOCAL-current'; p.elements.newPassword.value = 'LOCAL-new';
  await p.submit('credentialsForm');
  assert.equal(p.elements.loginView.hidden,false); assert.equal(p.elements.dashboard.hidden,true);
  assert.match(p.elements.loginResult.textContent,/войдите/i);
  assert.equal(p.elements.currentPassword.value,''); assert.equal(p.elements.newPassword.value,'');
  const script = fs.readFileSync(path.join(root,'web/app.js'),'utf8');
  assert.doesNotMatch(script,/localStorage|Authorization|закройте окно браузера/);
});
test('login and password screens use a bounded single-column form at desktop and phone widths', () => {
  const css = fs.readFileSync(path.join(root,'web/style.css'),'utf8');
  assert.match(css, /\.auth-form\s*\{[^}]*max-width:\s*24rem/);
  assert.match(css, /\.auth-form\s*\{[^}]*display:\s*grid/);
  assert.match(css, /\.auth-form label\s*\{[^}]*display:\s*grid/);
});
test('reauthentication opens the screen rather than leaving old settings active', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  await p.elements.logout.click();
  p.elements.loginPassword.value = 'LOCAL-fixture-existing'; p.setResponse(normal); await p.submit('loginForm');
  assert.equal(p.elements.kvmPanel.classList.contains('active'),true);
  assert.equal(p.elements.setupPanel.classList.contains('active'),false);
  assert.equal(p.elements.capture.hidden,false);
  assert.equal(p.sockets.length,0);
});
test('all independent settings mutations carry the session CSRF proof', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  for (const id of ['hostnameForm','wifiForm','tailscaleKeyForm','videoForm']) await p.submit(id);
  p.setResponse({url:'https://login.tailscale.com/a/LOCAL-fixture'}); await p.elements.tailscaleLogin.click();
  await p.elements.restartService.click(); await p.elements.reboot.click();
  for (const request of p.calls.filter(c=>c.method==='POST')) {
    assert.equal(request.headers['X-CSRF-Token'],'csrf-fixture',request.url);
    assert.equal(request.credentials,'same-origin',request.url);
  }
});
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => {resolve = yes; reject = no;});
  return {promise, resolve, reject};
}
test('remote next step opens browser-first settings without claiming HID or changing Wi-Fi', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup, network:{state:'connected'}, tailscale:{connected:false}});
  await p.settle();
  assert.ok(p.elements.remoteNext, 'Contextual remote setup action');
  assert.equal(p.elements.remoteNext.hidden, false);
  const before = p.calls.length;
  p.elements.remoteNext.click();
  assert.equal(p.elements.setupPanel.classList.contains('active'), true);
  assert.equal(p.elements.remoteSettings.open, true);
  assert.equal(p.sockets.length, 0);
  assert.equal(p.calls.length, before);
  const html = fs.readFileSync(path.join(root,'web/index.html'),'utf8');
  assert.match(html, /id="tailscaleLogin"[^>]*>Подключить Tailscale</);
  assert.match(html, /<details id="tailscaleAdvanced">[\s\S]*id="tailscaleKeyForm"[\s\S]*<\/details>/);
  assert.match(html, /телефон|компьютер/i);
  assert.match(html, /сохранённ[\s\S]*логин[\s\S]*парол/i);
  assert.match(html, /сертификат/i);
  for (const status of [{onboarding_complete:true, setup:verifiedSetup,network:{mode:'setup'}}, {onboarding_complete:true, setup:verifiedSetup,network:{state:'connected'},tailscale:{connected:true}}, {}]) {
    const q = page(status); await q.settle(); assert.equal(q.elements.remoteNext.hidden,true);
  }
});
const remoteDomain = 'desk-kvm.example.ts.net';
const fixtureTLS = (domain = remoteDomain) => ({ready:true, domain,
  expires_at:Math.floor(Date.now()/1000)+3600, phase:'ready', error:null});
function remoteStatus(overrides = {}) {
  return {onboarding_complete:true, setup:verifiedSetup, network:{state:'connected'},
    tailscale:{available:true, connected:true, state:'Running', device_name:'desk-kvm',
      ips:['100.80.1.2'], dns_name:remoteDomain, dashboard_url:`https://${remoteDomain}/`,
      tls:fixtureTLS(), ...overrides}};
}
test('real backend Self-only IP fallback stays diagnostic rather than an uncertified link', async () => {
  const {spawnSync} = require('node:child_process');
  const result = spawnSync('python3', ['-B', '-c', `
import json, subprocess
from opikvm.tailscale import TailscaleClient
data = {"BackendState": "Running", "TailscaleIPs": [],
        "Self": {"TailscaleIPs": ["100.127.255.255"], "DNSName": "orange-pi.tail.ts.net."},
        "Peer": {"other": {"TailscaleIPs": ["100.64.0.3"]}}}
client = TailscaleClient(runner=lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=json.dumps(data)))
print(json.dumps(client.status()))
`], {encoding:'utf8', env:{...process.env, PYTHONPATH:path.join(root, 'src')}});
  assert.equal(result.status, 0, result.stderr);
  const tailscale = JSON.parse(result.stdout);
  const p = page({...remoteStatus(), tailscale}); await p.settle();
  assert.equal(tailscale.dashboard_url, 'https://100.127.255.255/');
  assert.deepEqual(tailscale.own_ips, ['100.127.255.255']);
  assert.equal(tailscale.tls.ready, false);
  assert.equal(p.elements.remoteDashboardLink.href, undefined);
  assert.equal(p.elements.copyRemoteAddress.disabled, true);
  assert.equal(p.sockets.length, 0);
  p.status.tailscale = {...tailscale, dashboard_url:'https://100.64.0.3/'};
  await p.intervals[0]();
  assert.equal(p.elements.remoteDashboardLink.href, undefined);
});
test('status polling serializes same-session refreshes and resumes after success or failure', async () => {
  const outcomes = [remoteStatus({state:'Stopped',connected:false,dashboard_url:null}),
    new Error('offline'), remoteStatus({ips:['100.80.1.4'],dns_name:'next-kvm.example.ts.net',
      dashboard_url:'https://next-kvm.example.ts.net/',tls:fixtureTLS('next-kvm.example.ts.net')})];
  for (const outcome of outcomes) {
    const routes = {}, p = page(remoteStatus(), 'https:', routes); await p.settle();
    const old = deferred(); routes['/api/status'] = old.promise;
    const pending = p.intervals[0](); await p.settle();
    const count = p.calls.filter(c => c.url === '/api/status').length;
    const overlap = p.intervals[0](); await p.settle();
    try {
      assert.equal(p.calls.filter(c => c.url === '/api/status').length, count,
        'An overlapping poll could resurrect a superseded remote URL');
    } finally {
      old.resolve(outcome); await Promise.all([pending, overlap]);
    }
    assert.equal(p.elements.remoteDashboardLink.href,
      outcome instanceof Error ? undefined : outcome.tailscale.dashboard_url || undefined);
    routes['/api/status'] = remoteStatus();
    await p.intervals[0]();
    assert.equal(p.elements.remoteDashboardLink.href, `https://${remoteDomain}/`);
  }
});
test('connected remote access links only to this appliance and never opens a popup or HID socket', async () => {
  const p = page(remoteStatus()); await p.settle();
  assert.ok(p.elements.remoteDashboardLink, 'Own appliance dashboard link');
  assert.equal(p.elements.remoteConnection.hidden, false);
  assert.equal(p.elements.remoteAddress.value, `https://${remoteDomain}/`);
  assert.equal(p.elements.remoteDevice.textContent, 'desk-kvm');
  assert.equal(p.elements.remoteDashboardLink.href, `https://${remoteDomain}/`);
  assert.equal(p.elements.remoteDashboardLink.target, '_blank');
  assert.equal(p.elements.remoteDashboardLink.rel, 'noopener noreferrer');
  assert.equal(p.sockets.length, 0);
  assert.equal(p.elements.remoteNext.hidden, true);
});
test('remote navigation removes previously valid links for malformed, foreign or non-own destinations', async () => {
  const p = page(remoteStatus()); await p.settle();
  const invalid = ['https://evil.example/', 'https://100.80.1.3/', 'https://10.1.2.3/',
    'https://100.63.1.2/', 'https://100.128.1.2/', 'https://100.80.1.2:443/',
    'https://100.80.1.2:8443/', 'https://user@100.80.1.2/', 'https://100.80.1.2/?secret=x',
    'https://100.80.1.2/#fragment', 'https://100.80.1.2/../', ' https://100.80.1.2/',
    'https://other.example.ts.net/', `https://${remoteDomain}:443/`,
    `https://${remoteDomain}:8443/`, `https://user@${remoteDomain}/`,
    `https://${remoteDomain}/?x=1`, `https://${remoteDomain}/#fragment`,
    `https://${remoteDomain}/../`, ` https://${remoteDomain}/`,
    'javascript:alert(1)', null, 42, {}];
  for (const dashboard_url of invalid) {
    p.status.tailscale = remoteStatus({dashboard_url}).tailscale;
    await p.intervals[0]();
    assert.equal(p.elements.remoteConnection.hidden, true, String(dashboard_url));
    assert.equal(p.elements.remoteDashboardLink.href, undefined, String(dashboard_url));
    assert.equal(p.elements.remoteAddress.value, '', String(dashboard_url));
    assert.equal(p.elements.copyRemoteAddress.disabled, true);
    p.status.tailscale = remoteStatus().tailscale; await p.intervals[0]();
    assert.equal(p.elements.remoteConnection.hidden, false);
  }
  for (const change of [{connected:false}, {connected:'true'}, {available:false}, {state:'NeedsLogin'}, {ips:[], dns_name:null}]) {
    p.status.tailscale = remoteStatus(change).tailscale; await p.intervals[0]();
    assert.equal(p.elements.remoteDashboardLink.href, undefined, JSON.stringify(change));
  }
  p.status.tailscale = remoteStatus({dashboard_url:'https://desk-kvm.example.ts.net/'}).tailscale;
  await p.intervals[0]();
  assert.equal(p.elements.remoteDashboardLink.href, 'https://desk-kvm.example.ts.net/');
  await p.elements.logout.click();
  assert.equal(p.elements.remoteDashboardLink.href, undefined);
  assert.equal(p.elements.remoteConnection.hidden, true);
});
test('remote copy uses the current address and provides manual fallback without clipboard permission', async () => {
  const p = page(remoteStatus()); await p.settle();
  const copied = [];
  p.window.navigator = {clipboard:{writeText:async text => copied.push(text)}};
  await p.elements.copyRemoteAddress.click();
  assert.deepEqual(copied, [`https://${remoteDomain}/`]);
  assert.match(p.elements.remoteCopyResult.textContent, /скопирован/i);
  delete p.window.navigator;
  await p.elements.copyRemoteAddress.click();
  assert.match(p.elements.remoteCopyResult.textContent, /вручную/i);
  assert.equal(p.elements.remoteAddress.value, `https://${remoteDomain}/`);
  p.window.navigator = {clipboard:{writeText:async () => {throw Error('Permission denied');}}};
  await p.elements.copyRemoteAddress.click();
  assert.match(p.elements.remoteCopyResult.textContent, /вручную/i);
  assert.equal(p.sockets.length, 0);
});
test('a late clipboard result cannot update a replacement session or changed appliance address', async () => {
  const p = page(remoteStatus()); await p.settle();
  const old = deferred(); p.window.navigator = {clipboard:{writeText:() => old.promise}};
  const pending = p.elements.copyRemoteAddress.click(); await p.settle();
  await p.elements.logout.click(); await loginAs(p); await p.settle();
  p.elements.remoteCopyResult.textContent = 'New session';
  old.resolve(); await pending;
  assert.equal(p.elements.remoteCopyResult.textContent, 'New session');
  const next = deferred(); p.window.navigator.clipboard.writeText = () => next.promise;
  const other = p.elements.copyRemoteAddress.click(); await p.settle();
  p.status.tailscale = remoteStatus({ips:['100.80.1.4'],dns_name:'next-kvm.example.ts.net',
    dashboard_url:'https://next-kvm.example.ts.net/',tls:fixtureTLS('next-kvm.example.ts.net')}).tailscale;
  await p.intervals.at(-1)(); p.elements.remoteCopyResult.textContent = 'New address';
  next.reject(Error('Old permission failure')); await other;
  assert.equal(p.elements.remoteCopyResult.textContent, 'New address');
});
async function loginAs(p, result = normal) {
  p.elements.loginPassword.value = 'LOCAL-fixture-existing'; p.setResponse(result);
  await p.submit('loginForm');
}
function authUI(p) {
  return ['loginView','passwordView','dashboard','video','status','technicalDetails','loginResult','factoryHint']
    .map(id => [p.elements[id].hidden, p.elements[id].src, p.elements[id].textContent]);
}
test('old status 401 after logout and successful login cannot reset dashboard or CSRF', async () => {
  const routes = {}, p = page({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true}, 'https:', routes);
  await p.settle();
  const old = deferred(); routes['/api/status'] = old.promise;
  const pending = p.intervals[0](); await p.settle();
  await p.elements.logout.click(); delete routes['/api/status']; await loginAs(p);
  const before = authUI(p), intervals = p.intervals.length;
  old.resolve({detail:'obsolete expiry',httpStatus:401}); await pending;
  assert.deepEqual(authUI(p), before);
  assert.equal(p.elements.dashboard.hidden,false);
  assert.equal(p.intervals.length,intervals); assert.equal(p.sockets.length,0);
  p.setResponse({ok:true}); await p.submit('videoForm');
  assert.equal(p.calls.at(-1).headers['X-CSRF-Token'],'normal-csrf');
});
test('initial unauthenticated session response after successful login cannot discard stream or CSRF', async () => {
  const old = deferred(), p = page({setup:verifiedSetup,video:true,video_service:true}, 'https:', {'/api/auth/session':old.promise});
  await loginAs(p);
  const before = authUI(p), intervals = p.intervals.length;
  old.resolve({authenticated:false,password_change_required:false,factory_login_available:true}); await p.settle();
  assert.deepEqual(authUI(p), before);
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  assert.equal(p.intervals.length,intervals);
  p.setResponse({ok:true}); await p.submit('videoForm');
  assert.equal(p.calls.at(-1).headers['X-CSRF-Token'],'normal-csrf');
});
for (const outcome of [normal, {detail:'obsolete save failure',httpStatus:401}, new Error('obsolete transport failure')]) {
  test(`superseded restricted save ${outcome.detail || outcome.message || 'success'} cannot clear replacement proof or UI`, async () => {
    const routes = {}, p = page({}, 'https:', routes); await p.settle(); await firstLogin(p);
    const old = deferred(); routes['/api/auth/password'] = old.promise;
    p.elements.firstPassword.value = p.elements.passwordConfirmation.value = 'LOCAL-old-new';
    const pending = p.submit('passwordForm');
    await p.elements.logout.click();
    await firstLogin(p);
    p.elements.firstPassword.value = p.elements.passwordConfirmation.value = 'LOCAL-replacement-new';
    const before = authUI(p), intervals = p.intervals.length;
    old.resolve(outcome); await pending;
    assert.deepEqual(authUI(p),before);
    assert.equal(p.elements.firstPassword.value,'LOCAL-replacement-new');
    assert.equal(p.intervals.length,intervals);
    delete routes['/api/auth/password']; p.setResponse(normal); await p.submit('passwordForm');
    assert.equal(p.calls.filter(c=>c.url==='/api/auth/password').length,2,'Old finally must not erase the new volatile proof');
    assert.equal(p.elements.dashboard.hidden,false);
    assert.equal(p.calls.filter(c=>c.url==='/api/auth/password').at(-1).headers['X-CSRF-Token'],'restricted-csrf');
  });
}
for (const stage of ['login','status']) {
  for (const outcome of [normal, {detail:'obsolete login failure',httpStatus:401}, new Error('obsolete login transport')]) {
    test(`superseded ${stage} during login ${outcome.detail || outcome.message || 'success'} cannot touch replacement login`, async () => {
      const routes = {}, p = page({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true}, 'https:', routes); await p.settle();
      const old = deferred(), endpoint = stage === 'login' ? '/api/auth/login' : '/api/status';
      routes[endpoint] = old.promise;
      p.elements.loginPassword.value = 'LOCAL-old-login'; p.setResponse(normal);
      const pending = p.submit('loginForm'); await p.settle();
      await p.elements.logout.click(); delete routes[endpoint];
      await firstLogin(p);
      assert.equal(p.elements.passwordView.hidden,false,'Logout must release the old login busy guard');
      const before = authUI(p), intervals = p.intervals.length, calls = p.calls.length;
      old.resolve(outcome); await pending;
      assert.deepEqual(authUI(p),before); assert.equal(p.intervals.length,intervals);
      assert.equal(p.calls.length,calls,'Old acceptSession must not start scan or polling');
      p.elements.firstPassword.value = p.elements.passwordConfirmation.value = 'LOCAL-new';
      p.setResponse(normal); await p.submit('passwordForm');
      assert.equal(p.calls.find(c=>c.url==='/api/auth/password').body.current_password,'LOCAL-fixture-current');
    });
  }
}
for (const outcome of [{ok:true}, {detail:'obsolete logout failure',httpStatus:401}, new Error('obsolete logout transport')]) {
  test(`superseded logout ${outcome.detail || outcome.message || 'success'} cannot touch replacement session`, async () => {
    const old = deferred(), routes = {'/api/auth/logout':old.promise};
    const p = page({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true}, 'https:', routes); await p.settle();
    const pending = p.elements.logout.click(); await loginAs(p);
    const before = authUI(p), intervals = p.intervals.length;
    old.resolve(outcome); await pending;
    assert.deepEqual(authUI(p),before); assert.equal(p.intervals.length,intervals);
    p.setResponse({ok:true}); await p.submit('videoForm');
    assert.equal(p.calls.at(-1).headers['X-CSRF-Token'],'normal-csrf');
  });
}
function protectedUI(p) {
  return Object.entries(p.elements).map(([id,e]) => [id, e.hidden,e.textContent,e.value,e.src,e.href,e.disabled,e.className,e.dataset.busy,
    e.children.map(child=>[child.value,child.label,child.textContent])]);
}
test('logout clears pending settings secrets immediately and an old finally cannot unlock a replacement save', async () => {
  const routes = {}, p = page({onboarding_complete:true, setup:verifiedSetup}, 'https:', routes); await p.settle();
  const old = deferred(); routes['/api/settings/hostname'] = old.promise;
  p.elements.hostnamePassword.value = 'LOCAL-old-proof';
  const pending = p.submit('hostnameForm');
  await p.elements.logout.click();
  assert.equal(p.elements.hostnamePassword.value,'','Cancellation must clean secrets without waiting for the old request');
  assert.equal(p.elements.hostnameForm.dataset.busy,undefined);
  delete routes['/api/settings/hostname']; await loginAs(p);
  await p.settle(); // Finish the replacement session's own scan before comparing stale effects.
  const replacement = deferred(); routes['/api/settings/hostname'] = replacement.promise;
  p.elements.hostnamePassword.value = 'LOCAL-new-proof';
  const current = p.submit('hostnameForm');
  const before = protectedUI(p);
  old.resolve({ok:true}); await pending;
  assert.deepEqual(protectedUI(p),before);
  assert.equal(p.elements.hostnameForm.dataset.busy,'true');
  assert.equal(p.elements.hostnamePassword.value,'LOCAL-new-proof');
  replacement.resolve({ok:true}); await current;
  assert.equal(p.elements.hostnameForm.dataset.busy,undefined);
  assert.equal(p.elements.hostnamePassword.value,'');
});
test('queued polling from an old session cannot run requests in its replacement session', async () => {
  const p = page({onboarding_complete:true, setup:verifiedSetup}); await p.settle();
  const oldTick = p.intervals[0];
  await p.elements.logout.click(); await loginAs(p); await p.settle();
  const before = protectedUI(p), calls = p.calls.length;
  await oldTick();
  assert.equal(p.calls.length,calls); assert.deepEqual(protectedUI(p),before);
  await p.intervals.at(-1)();
  assert.ok(p.calls.length > calls,'The current polling callback remains live');
});
const protectedActions = [
  ['/api/status', p=>p.intervals[0]()],
  ['/api/network/transaction', p=>p.intervals[0]()],
  ['/api/updates/status', p=>p.intervals[0]()],
  ['/api/network/scan', p=>p.elements.scanWifi.click()],
  ['/api/settings/hostname', p=>p.submit('hostnameForm')],
  ['/api/settings/credentials', p=>p.submit('credentialsForm')],
  ['/api/network/connect', p=>p.submit('wifiForm')],
  ['/api/tailscale/key', p=>p.submit('tailscaleKeyForm')],
  ['/api/tailscale/login', p=>p.elements.tailscaleLogin.click()],
  ['/api/video/settings', p=>p.submit('videoForm')],
  ['/api/system/restart', p=>p.elements.restartService.click()],
  ['/api/system/reboot', p=>p.elements.reboot.click()],
];
for (const [endpoint, action] of protectedActions) {
  for (const kind of ['success','http error','transport error']) {
    test(`stale protected ${endpoint} ${kind} has no UI, stream, polling or secret side effects`, async () => {
      const routes = {}, p = page({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true},'https:',routes); await p.settle();
      const old = deferred(); routes[endpoint] = old.promise;
      const pending = action(p); await p.settle();
      assert.equal(p.calls.at(-1).url,endpoint,'The target request must really be suspended');
      await p.elements.logout.click(); delete routes[endpoint]; await loginAs(p); await p.settle();
      for (const id of ['hostnamePassword','currentPassword','newPassword','settingsWifiPassword','tailscaleKey']) p.elements[id].value = 'LOCAL-new-edit';
      const before = protectedUI(p), intervals = p.intervals.length, calls = p.calls.length;
      old.resolve(kind==='http error' ? {detail:'obsolete protected failure',httpStatus:401} : kind==='transport error' ? new Error('obsolete transport') :
        {video:false,hostname:'obsolete',networks:[{ssid:'obsolete',signal:1}],url:'https://login.tailscale.com/a/obsolete',id:'obsolete',state:'obsolete',message:'obsolete'});
      await pending;
      assert.deepEqual(protectedUI(p),before);
      assert.equal(p.intervals.length,intervals); assert.equal(p.calls.length,calls);
      assert.equal(p.elements.video.src,'/stream.mjpeg');
      p.setResponse({ok:true}); await p.submit('videoForm');
      assert.equal(p.calls.at(-1).headers['X-CSRF-Token'],'normal-csrf');
    });
  }
}
test('a status response arriving after logout cannot restore video or protected polling', async () => {
  let finish; const routes = {}; const p = page({onboarding_complete:true, setup:verifiedSetup},'https:',routes); await p.settle();
  routes['/api/status'] = new Promise(resolve=>finish=resolve);
  const refresh = p.intervals[0](); await p.elements.logout.click();
  finish({onboarding_complete:true, setup:verifiedSetup,video:true,video_service:true}); await refresh;
  assert.equal(p.elements.video.src,undefined); assert.equal(p.elements.dashboard.hidden,true);
  const n = p.calls.length; await p.intervals[0](); assert.equal(p.calls.length,n);
});

const wifiSetup = {complete:false,step:'wifi',wifi_ready:false,tailscale_ready:false,update:{...resolvedUpdate,phase:'idle',job_id:null,resolved:false}};
test('Wi-Fi ready update idle enqueues once and poll/reload observes persisted work without input', async () => {
  const setup={...wifiSetup,step:'update',wifi_ready:true};
  const p=page({onboarding_complete:true,setup},'https:',{'/api/setup/update/check':{...resolvedUpdate,phase:'queued',resolved:false}}); await p.settle();
  assert.equal(p.calls.filter(c=>c.url==='/api/setup/update/check').length,1);
  assert.equal(p.elements.wizardUpdate.hidden,false);
  assert.equal(p.elements.updateContinue.hidden,true);
  await p.intervals[0](); await p.intervals[0]();
  assert.equal(p.calls.filter(c=>c.url==='/api/setup/update/check').length,1);
  assert.equal(p.calls.find(c=>c.url==='/api/setup/update/check').headers['X-CSRF-Token'],'csrf-fixture');
  const q=page({onboarding_complete:true,setup:{...setup,update:{...resolvedUpdate,phase:'activating',resolved:false}}}); await q.settle();
  assert.equal(q.calls.some(c=>c.url==='/api/setup/update/check'),false);
  assert.equal(q.sockets.length,0);
});
test('update outcomes expose only terminal continuation bound to a freshly observed job', async () => {
  for (const phase of ['queued','checking','preparing','activating','recovering','unchanged','updated','offline','rejected','failed','rolled_back','rollback_failed']) {
    const can_continue=['offline','rejected','failed','rolled_back'].includes(phase);
    const update={...resolvedUpdate,phase,resolved:['unchanged','updated'].includes(phase),can_continue};
    const routes={'/api/setup/update/status':update};
    const p=page({onboarding_complete:true,setup:{...wifiSetup,step:'update',wifi_ready:true,update}},'https:',routes); await p.settle();
    assert.equal(p.elements.updateContinue.hidden,!can_continue,phase);
    assert.ok(p.elements.setupUpdateStatus.textContent.length,phase);
    assert.doesNotMatch(p.elements.setupUpdateStatus.textContent,/\d+%/);
    if (can_continue) {
      p.setResponse({detail:'Old operation',httpStatus:409});
      await p.elements.updateContinue.click();
      const call=p.calls.find(c=>c.url==='/api/setup/update/continue');
      assert.deepEqual(call.body,{job_id:update.job_id});
      assert.equal(p.elements.wizardUpdate.hidden,false);
      assert.equal(p.elements.video.src,undefined);
      routes['/api/setup/update/status']={...update,job_id:'c'.repeat(32)};
      await p.elements.updateContinue.click();
      assert.equal(p.calls.filter(c=>c.url==='/api/setup/update/continue').length,1,'Cannot acknowledge a different freshly observed operation');
    }
  }
  const p=page({onboarding_complete:true,setup:{...verifiedSetup,update:undefined},video:true,video_service:true}); await p.settle();
  assert.equal(p.elements.kvmPanel.hidden,true,'Missing update contract fails closed');
});
test('final instructions expose own address, real discovery and explicit failed Tailscale retry only', async () => {
  const html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
  assert.match(html,/href="https:\/\/tailscale.com\/download"/);
  assert.match(html,/управляемый компьютер/i);
  assert.match(html,/доверен/i);
  const p=page({onboarding_complete:true,setup:verifySetup,network:{management_url:'https://actual.local/',mdns_name:'actual.local'},tailscale:remoteStatus({ips:['100.64.1.2'],own_ips:['100.64.1.2']}).tailscale}); await p.settle();
  assert.ok(p.elements.wizardVerify.children.includes(p.elements.clientInstructions));
  assert.ok(p.elements.clientInstructions.children.includes(p.elements.remoteConnection));
  assert.match(p.elements.wifiReconnect.textContent,/https:\/\/actual.local\//);
  assert.match(p.elements.wifiReconnect.textContent,/actual.local/);
  assert.equal(p.elements.remoteAddress.value,`https://${remoteDomain}/`);
  const q=page({onboarding_complete:true,setup:{...verifySetup,step:'tailscale',tailscale_ready:false},tailscale:{connected:false,state:'NeedsLogin',login_state:'expired'}}); await q.settle();
  assert.equal(q.elements.tailscaleRetry.hidden,false);
  q.setResponse({url:'https://login.tailscale.com/a/retry'}); await q.elements.tailscaleRetry.click();
  assert.deepEqual(q.calls.find(c=>c.url==='/api/tailscale/login').body,{retry:true});
  q.status.tailscale.login_state='pending'; await q.intervals[0]();
  assert.equal(q.elements.tailscaleRetry.hidden,true);
  assert.equal(q.sockets.length,0);
});
test('update reads are single-flight and stale cross-session completion cannot repaint; failed enqueue never loops', async () => {
  const setup={...wifiSetup,step:'update',wifi_ready:true};
  const routes={'/api/setup/update/check':new Error('offline')};
  const p=page({onboarding_complete:true,setup},'https:',routes); await p.settle();
  assert.equal(p.calls.filter(c=>c.url==='/api/setup/update/check').length,1);
  await p.intervals[0](); await p.intervals[0]();
  assert.equal(p.calls.filter(c=>c.url==='/api/setup/update/check').length,1);
  const old=deferred(); routes['/api/setup/update/status']=old.promise;
  const poll=p.intervals[0](); await p.settle();
  assert.equal(p.calls.at(-1).url,'/api/setup/update/status');
  const count=p.calls.length; const overlap=p.intervals[0](); await p.settle();
  assert.equal(p.calls.length,count);
  await p.elements.logout.click(); delete routes['/api/setup/update/status']; await loginAs(p); await p.settle();
  const before=protectedUI(p);
  old.resolve({...resolvedUpdate,phase:'failed',resolved:false,can_continue:true,error:'OBSOLETE'}); await poll; await overlap;
  assert.deepEqual(protectedUI(p),before);
});
test('Tailscale wizard never describes peer-only or unknown SSO success as connected', async () => {
  const p=page({onboarding_complete:true,setup:{...verifySetup,step:'tailscale'},tailscale:{connected:true,state:'Running',dashboard_url:'https://100.64.1.9/',own_ips:['100.64.1.2']}}); await p.settle();
  assert.doesNotMatch(p.elements.tailscaleSummary.textContent,/^Подключён$/);
  assert.equal(p.elements.remoteConnection.hidden,true);
  assert.equal(p.sockets.length,0);
});
test('unverified or malformed setup fails closed before video, input and ordinary settings', async () => {
  for (const setup of [wifiSetup, undefined, null, {}, {complete:'true'}, {complete:true}]) {
    const p = page({onboarding_complete:true, setup, video:true,video_service:true}); await p.settle();
    assert.equal(p.elements.capture.disabled,true);
    assert.equal(p.elements.kvmPanel.hidden,true);
    assert.equal(p.elements.setupPanel.hidden,true);
    assert.equal(p.elements.video.src,undefined);
    assert.equal(p.calls.some(c=>c.url==='/api/updates/status'),false);
    p.elements.capture.click(); p.elements.cad.click(); p.elements.fullscreen.click();
    assert.equal(p.sockets.length,0);
    assert.equal(p.document.fullscreenElement,undefined);
    assert.equal(p.elements.connectionWizard.hidden,false);
    assert.equal(p.elements.wizardWifi.hidden,false);
  }
});

test('AP wizard scans into a visible select and submits only an explicit chosen Wi-Fi password', async () => {
  const p = page({onboarding_complete:true,setup:wifiSetup,network:{mode:'setup'}}, 'https:', {
    '/api/network/scan':{networks:[{ssid:'Office <wifi>',signal:91,security:'WPA2'}]}});
  await p.settle();
  const html = fs.readFileSync(path.join(root,'web/index.html'),'utf8');
  assert.match(html, /<select id="wifiSelect"[^>]*size="[4-9]"/);
  assert.equal(p.elements.wifiSelect.children[0].value,'Office <wifi>');
  assert.match(p.elements.wifiSelect.children[0].textContent,/Office <wifi>/);
  assert.equal(p.elements.wifiSection.open,true);
  assert.equal(p.elements.wifiForm.hidden,false);
  assert.equal(p.calls.some(c=>c.method==='POST'),false);
  p.elements.wifiSelect.value='Office <wifi>';
  p.elements.settingsWifiPassword.value='LOCAL-wifi-password';
  await p.submit('wifiForm');
  const request = p.calls.find(c=>c.url==='/api/network/connect');
  assert.deepEqual(request.body,{ssid:'Office <wifi>',wifi_password:'LOCAL-wifi-password',hidden:false});
  assert.equal(request.headers['X-CSRF-Token'],'csrf-fixture');
  assert.equal(p.elements.settingsWifiPassword.value,'');
  assert.equal(p.elements.wizardWifi.hidden,false,'Only fresh server readiness advances the step');
  p.status.setup={complete:false,step:'tailscale',wifi_ready:true,tailscale_ready:false,update:resolvedUpdate};
  await p.intervals[0]();
  assert.equal(p.elements.wizardWifi.hidden,true);
  assert.equal(p.elements.wizardTailscale.hidden,false);
  assert.equal(p.sockets.length,0);
});

test('working Wi-Fi is retained and the Tailscale wizard reuses browser authorization without HID', async () => {
  const p = page({onboarding_complete:true,setup:{complete:false,step:'tailscale',wifi_ready:true,tailscale_ready:false,update:resolvedUpdate},
    network:{state:'connected',mode:'other',ssid:'Existing office',addresses:['192.168.0.162']},
    tailscale:{state:'NeedsLogin',connected:false}}); await p.settle();
  assert.equal(p.elements.wizardWifi.hidden,true);
  assert.equal(p.elements.wizardTailscale.hidden,false);
  assert.match(p.elements.wizardNetwork.textContent,/Existing office/);
  assert.equal(p.calls.some(c=>c.method==='POST'),false);
  p.setResponse({url:'https://login.tailscale.com/a/setup'});
  await p.elements.tailscaleLogin.click();
  assert.equal(p.calls.filter(c=>c.url==='/api/tailscale/login').length,1);
  assert.equal(p.elements.tailscaleUrl.href,'https://login.tailscale.com/a/setup');
  assert.equal(p.calls.some(c=>c.url==='/api/network/connect'),false);
  assert.equal(p.sockets.length,0);
  p.status.setup={complete:false,step:'verify',wifi_ready:true,tailscale_ready:true,update:resolvedUpdate};
  p.status.tailscale={connected:true,state:'Running'};
  await p.intervals[0]();
  assert.equal(p.elements.wizardTailscale.hidden,true);
  assert.equal(p.elements.wizardVerify.hidden,false);
  await p.elements.tailscaleLogin.click();
  assert.equal(p.calls.filter(c=>c.url==='/api/tailscale/login').length,1,'Retained enrollment must not be automatically repeated');
  assert.equal(p.elements.video.src,undefined);
});

const verifySetup = {complete:false,step:'verify',wifi_ready:true,tailscale_ready:true,update:resolvedUpdate};
test('explicit verification refreshes server status before unlocking the screen, never input', async () => {
  const p = page({onboarding_complete:true,setup:verifySetup,video:true,video_service:true}); await p.settle();
  assert.ok(p.elements.verifyConnection,'An explicit final verification button');
  assert.equal(p.elements.video.src,undefined);
  assert.equal(p.calls.some(c=>c.url==='/api/tailscale/login'),false,'Saved enrollment skips reauthorization');
  p.setResponse(verifiedSetup);
  await p.elements.verifyConnection.click();
  assert.equal(p.elements.video.src,undefined,'A POST result alone is not the refreshed server contract');
  const verify = p.calls.find(c=>c.url==='/api/setup/verify');
  assert.deepEqual(verify.body,{});
  assert.equal(verify.headers['X-CSRF-Token'],'csrf-fixture');
  p.status.setup=verifiedSetup;
  await p.elements.verifyConnection.click();
  assert.equal(p.elements.connectionWizard.hidden,true);
  assert.equal(p.elements.kvmPanel.hidden,false);
  assert.equal(p.elements.kvmPanel.classList.contains('active'),true);
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  assert.equal(p.sockets.length,0);
  const requests=p.calls.map(c=>c.url);
  assert.equal(requests[requests.lastIndexOf('/api/setup/verify')+1],'/api/status');
});
test('failed verification is retryable and never unlocks from client success or missing readiness', async () => {
  const p=page({onboarding_complete:true,setup:verifySetup,video:true,video_service:true}); await p.settle();
  assert.ok(p.elements.verifyConnection);
  p.setResponse({detail:'Connection not ready',httpStatus:409});
  await p.elements.verifyConnection.click();
  assert.match(p.elements.verifyResult.textContent,/Connection not ready/);
  assert.equal(p.elements.verifyConnection.disabled,false);
  assert.equal(p.elements.video.src,undefined);
  assert.equal(p.elements.wizardVerify.hidden,false);
});

for (const outcome of [verifiedSetup,{detail:'old verification rejected',httpStatus:409},new Error('old offline')]) {
  test(`stale verification ${outcome.detail || outcome.message || 'success'} cannot unlock or unblock its replacement`, async () => {
    const routes={}, p=page({onboarding_complete:true,setup:verifySetup},'https:',routes); await p.settle();
    const old=deferred(); routes['/api/setup/verify']=old.promise;
    const pending=p.elements.verifyConnection.click();
    await p.elements.logout.click(); delete routes['/api/setup/verify']; await loginAs(p); await p.settle();
    assert.equal(p.elements.verifyConnection.disabled,false,'Logout resets old verification ownership');
    const next=deferred(); routes['/api/setup/verify']=next.promise;
    const replacement=p.elements.verifyConnection.click();
    const before=protectedUI(p), count=p.calls.length;
    old.resolve(outcome); await pending;
    assert.deepEqual(protectedUI(p),before); assert.equal(p.calls.length,count);
    assert.equal(p.elements.verifyConnection.disabled,true);
    next.resolve({detail:'new not ready',httpStatus:409}); await replacement;
    assert.equal(p.elements.verifyConnection.disabled,false);
    assert.equal(p.elements.video.src,undefined);
  });
}
test('verification waits for an older poll then fetches fresh status rather than losing its completion refresh', async () => {
  const routes={}, p=page({onboarding_complete:true,setup:verifySetup,video:true,video_service:true},'https:',routes); await p.settle();
  const old=deferred(); routes['/api/status']=old.promise;
  const poll=p.intervals[0](); await p.settle();
  p.setResponse(verifiedSetup);
  const pending=p.elements.verifyConnection.click(); await p.settle();
  delete routes['/api/status']; p.status.setup=verifiedSetup;
  old.resolve({onboarding_complete:true,setup:verifySetup}); await poll; await pending;
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  assert.equal(p.elements.connectionWizard.hidden,true);
  assert.equal(p.sockets.length,0);
});

test('header reports actual bounded SSID and tailnet independently during wizard and normal settings', async () => {
  for (const setup of [verifySetup,verifiedSetup]) {
    const p=page({onboarding_complete:true,setup,
      network:{state:'connected',mode:'other',connection:'WRONG-profile',ssid:'<b>Office</b>',addresses:['192.168.0.162']},
      tailscale:{connected:true,state:'Running',tailnet_name:'<img src=x> team'}}); await p.settle();
    assert.ok(p.elements.headerNetworks);
    assert.equal(p.elements.headerNetworks.hidden,false);
    assert.match(p.elements.headerWifi.textContent,/<b>Office<\/b>/);
    assert.match(p.elements.headerWifi.textContent,/Подключён/);
    assert.match(p.elements.headerWifi.textContent,/192.168.0.162/);
    assert.doesNotMatch(p.elements.headerWifi.textContent,/WRONG-profile/);
    assert.match(p.elements.headerTailscale.textContent,/<img src=x> team/);
    assert.match(p.elements.headerTailscale.textContent,/Подключён/);
    p.document.querySelector('[data-panel="setupPanel"]').click();
    assert.equal(p.elements.headerNetworks.hidden,false);
    p.status.network.ssid='x'.repeat(10000); p.status.tailscale.tailnet_name='y'.repeat(10000);
    await p.intervals[0]();
    assert.ok(p.elements.headerWifi.textContent.length<512);
    assert.ok(p.elements.headerTailscale.textContent.length<512);
    assert.equal(p.sockets.length,0);
  }
  const css=fs.readFileSync(path.join(root,'web/style.css'),'utf8');
  assert.match(css, /\.network-indicator\s*\{[^}]*overflow-wrap:\s*anywhere/);
  assert.match(css, /#connectionWizard\s*\{[^}]*max-width:/);
});
test('setup AP header uses the observed bounded SSID and never invents a profile identity', async () => {
  const p=page({onboarding_complete:true,setup:verifySetup,
    network:{mode:'setup',wifi_mode:'ap',state:'connected',ssid:'<b>Custom recovery</b>',connection:'WRONG-profile'}}); await p.settle();
  assert.equal(p.elements.headerWifi.textContent,'Wi‑Fi: Резервная точка доступа · <b>Custom recovery</b>');
  assert.equal(p.elements.headerWifi.className.includes('ok'),false);
  for (const ssid of [undefined,null,{},42,'','   ']) {
    p.status.network={mode:'setup',wifi_mode:'ap',state:'connected',ssid,connection:'WRONG-profile'};
    await p.intervals[0]();
    assert.equal(p.elements.headerWifi.textContent,'Wi‑Fi: Резервная точка доступа · имя недоступно');
  }
  p.status.network.ssid='x'.repeat(10000); await p.intervals[0]();
  assert.equal(p.elements.headerWifi.textContent,'Wi‑Fi: Резервная точка доступа · '+'x'.repeat(128));
});
test('non-project AP header never reports infrastructure connectivity even for a client-named profile', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,
    network:{mode:'other',wifi_mode:'ap',state:'connected',ssid:'<img src=x> Other AP',connection:'WRONG-profile'}}); await p.settle();
  const assertAP = name => {
    assert.equal(p.elements.headerWifi.textContent,'Wi‑Fi: Точка доступа · '+name);
    assert.equal(p.elements.headerWifi.className.includes('ok'),false);
    assert.doesNotMatch(p.elements.headerWifi.textContent,/Подключён|WRONG-profile|OrangePi-KVM-Setup/);
  };
  assertAP('<img src=x> Other AP');
  for (const mode of ['client','other',null,{},42]) {
    for (const ssid of ['Other AP',undefined,null,{},42,'','   ']) {
      p.status.network={mode,wifi_mode:'ap',state:'connected',ssid,connection:'WRONG-profile'};
      await p.intervals[0]();
      assertAP(ssid === 'Other AP' ? ssid : 'имя недоступно');
    }
  }
  p.status.network.ssid='x'.repeat(10000); await p.intervals[0]();
  assertAP('x'.repeat(128));
});
test('header distinguishes AP, missing names, authorization, disconnection and unavailable observations', async () => {
  const p=page({onboarding_complete:true,setup:verifySetup,network:{mode:'setup',ssid:'OrangePi-KVM-Setup'},
    tailscale:{connected:false,state:'NeedsLogin',tailnet_name:'STALE'}}); await p.settle();
  assert.ok(p.elements.headerWifi);
  assert.match(p.elements.headerWifi.textContent,/Резервная точка/);
  assert.doesNotMatch(p.elements.headerWifi.textContent,/Подключён/);
  assert.match(p.elements.headerTailscale.textContent,/авторизац/);
  assert.doesNotMatch(p.elements.headerTailscale.textContent,/STALE/);
  p.status.network={state:'connected',mode:'client',connection:'Not-the-SSID'};
  p.status.tailscale={connected:true,state:'Running'}; await p.intervals[0]();
  assert.match(p.elements.headerWifi.textContent,/имя недоступно/);
  assert.match(p.elements.headerTailscale.textContent,/имя недоступно/);
  p.status.network={state:'connecting'}; p.status.tailscale={state:'Starting'}; await p.intervals[0]();
  assert.match(p.elements.headerWifi.textContent,/Подключение/);
  assert.match(p.elements.headerTailscale.textContent,/Подключение/);
  p.status.network={state:'disconnected',ssid:'OLD'}; p.status.tailscale={state:'Stopped',tailnet_name:'OLD'}; await p.intervals[0]();
  assert.match(p.elements.headerWifi.textContent,/Не подключён/);
  assert.match(p.elements.headerTailscale.textContent,/Не подключён/);
  assert.doesNotMatch(p.elements.headerWifi.textContent+p.elements.headerTailscale.textContent,/OLD/);
  p.status.network={available:false,state:'connected',ssid:'OLD'}; p.status.tailscale={available:false,connected:true,state:'Running',tailnet_name:'OLD'}; await p.intervals[0]();
  assert.match(p.elements.headerWifi.textContent,/недоступен/);
  assert.match(p.elements.headerTailscale.textContent,/недоступен/);
  assert.doesNotMatch(p.elements.headerWifi.textContent+p.elements.headerTailscale.textContent,/OLD/);
});
test('failed refresh invalidates header identity; logout or restricted login clears and hides protected status', async () => {
  const routes={}, p=page({onboarding_complete:true,setup:verifiedSetup,network:{state:'connected',ssid:'Office'},
    tailscale:{state:'Running',connected:true,tailnet_name:'Team'}},'https:',routes); await p.settle();
  assert.ok(p.elements.headerNetworks);
  routes['/api/status']=new Error('offline'); await p.intervals[0]();
  assert.match(p.elements.headerWifi.textContent,/недоступен/);
  assert.match(p.elements.headerTailscale.textContent,/недоступен/);
  assert.doesNotMatch(p.elements.headerWifi.textContent+p.elements.headerTailscale.textContent,/Office|Team/);
  await p.elements.logout.click();
  assert.equal(p.elements.headerNetworks.hidden,true);
  assert.equal(p.elements.headerWifi.textContent,''); assert.equal(p.elements.headerTailscale.textContent,'');
  await firstLogin(p);
  assert.equal(p.elements.headerNetworks.hidden,true);
  assert.equal(p.elements.headerWifi.textContent,'');
});

test('the initial authenticated shell is fail-closed while status is pending and ordinary handlers cannot issue requests', async () => {
  const html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
  assert.match(html, /id="kvmPanel"[^>]*hidden/);
  assert.match(html, /id="setupPanel"[^>]*hidden/);
  const wait=deferred(), p=page({onboarding_complete:true,setup:wifiSetup},'https:',{'/api/status':wait.promise}); await p.settle();
  assert.equal(p.elements.connectionWizard.hidden,false);
  assert.equal(p.elements.kvmPanel.hidden,true);
  assert.equal(p.elements.capture.hidden,true);
  const count=p.calls.length;
  for (const id of ['hostnameForm','credentialsForm','videoForm']) await p.submit(id);
  await p.elements.restartService.click(); await p.elements.reboot.click();
  assert.equal(p.calls.length,count,'Ordinary actions cannot make requests before verified status');
  wait.resolve({onboarding_complete:true,setup:wifiSetup}); await p.settle();
});
test('missing setup after verified status closes operational controls but temporary Tailscale loss with verified setup does not', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,video:true,video_service:true}); await p.settle();
  p.status.tailscale={connected:false,state:'Stopped'}; await p.intervals[0]();
  assert.equal(p.elements.kvmPanel.hidden,false);
  assert.equal(p.elements.video.src,'/stream.mjpeg');
  p.elements.capture.click();
  delete p.status.setup; await p.intervals[0]();
  assert.equal(p.elements.video.src,undefined);
  assert.equal(p.sockets[0].readyState,3);
  assert.equal(p.elements.connectionWizard.hidden,false);
});
test('explicit disconnected Wi-Fi state overrides a remembered client-mode profile', async () => {
  const p=page({onboarding_complete:true,setup:verifiedSetup,network:{mode:'client',state:'disconnected',ssid:'STALE'}}); await p.settle();
  assert.match(p.elements.headerWifi.textContent,/Не подключён/);
  assert.doesNotMatch(p.elements.headerWifi.textContent,/STALE/);
});

test('a null status response cannot preserve earlier operational admission', async () => {
  const routes={},p=page({onboarding_complete:true,setup:verifiedSetup,video:true,video_service:true},'https:',routes); await p.settle();
  p.elements.capture.click();
  routes['/api/status']=Promise.resolve(null); await p.intervals[0]();
  assert.equal(p.elements.video.src,undefined);
  assert.equal(p.elements.capture.disabled,true);
  assert.equal(p.sockets[0].readyState,3);
});
test('choosing a visible Wi-Fi entry does not reuse a hidden-network flag or stale manual SSID', async () => {
  const p=page({onboarding_complete:true,setup:wifiSetup}); await p.settle();
  p.elements.manualWifi.open=true; p.elements.settingsWifiHidden.checked=true;
  p.elements.settingsSsid.value='Hidden office'; p.setResponse({ok:true}); await p.submit('wifiForm');
  assert.deepEqual(p.calls.filter(c=>c.url==='/api/network/connect').at(-1).body,{ssid:'Hidden office',wifi_password:'',hidden:true});
  p.elements.manualWifi.open=false; p.elements.wifiSelect.value='Visible cafe'; await p.submit('wifiForm');
  assert.deepEqual(p.calls.filter(c=>c.url==='/api/network/connect').at(-1).body,{ssid:'Visible cafe',wifi_password:'',hidden:false});
});
