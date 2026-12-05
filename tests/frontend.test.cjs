const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');

// Small deterministic DOM boundary: execute the shipped script, not a copy of it.
function page(status = {onboarding_complete: false}, protocol = 'https:', routes = {}) {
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
    constructor(url) {this.url = url; this.readyState = 1; this.sent = []; sockets.push(this);}
    send(data) {this.sent.push(JSON.parse(data));}
    close() {
      this.readyState = 2;
      if (!this.deferClose) this.finishClose();
    }
    finishClose() {this.readyState = 3; this.onclose?.({code:1000});}
  }
  let response = {ok: true, message: 'saved'};
  const window = {open() {throw Error('Use an explicit safe link, not an async popup');}};
  const context = {document, window, location: {protocol, host: 'kvm.local'}, WebSocket,
    URL, console, confirm: () => true,
    setTimeout: fn => {timeouts.push(fn); return timeouts.length;}, clearTimeout() {}, setInterval: fn => intervals.push(fn),
    fetch: async (url, options = {}) => {
      calls.push({url, ...options, body: options.body ? JSON.parse(options.body) : undefined});
      const data = routes[url] ?? (url === '/api/status' ? status : url === '/api/network/scan' ? {networks: []} : response);
      if (data instanceof Error) throw data;
      return {ok: !data?.detail, status: data?.detail ? 400 : 200, json: async () => data};
    }};
  vm.runInNewContext(fs.readFileSync(path.join(root, 'web/app.js'), 'utf8'), context);
  return {elements, calls, document, window, sockets, intervals, timeouts, status,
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
  const p = page({onboarding_complete:true}); await p.settle();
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

test('manually connected LAN is displayed ready without a project profile name', async () => {
  const p = page({onboarding_complete:true, network:{mode:'other',state:'connected',connection:'resume-wifi'}});
  await p.settle();
  assert.equal(p.elements.networkState.className, 'ok');
});

test('local first-run setup never submits or waits for Tailscale', async () => {
  const p = page(); await p.settle();
  Object.entries({wifiSsid:'office', wifiPassword:'wifi-secret', panelUsername:'owner',
    panelPassword:'panel-secret', hostname:'desk-kvm'}).forEach(([id,value]) => p.elements[id].value = value);
  await p.submit('setupForm');
  const request = p.calls.find(c => c.url === '/api/setup/complete');
  assert.equal(request.body.username, 'owner');
  assert.equal('tailscale_auth_key' in request.body, false);
  assert.equal(p.elements.remoteSettings.hidden, true);
  assert.equal(p.sockets.length, 0, 'No KVM socket before enrollment');
  assert.equal(p.elements.wifiPassword.value, '');
  assert.equal(p.elements.panelPassword.value, '');
});

test('configured settings change hostname, credentials and Wi-Fi independently', async () => {
  const p = page({onboarding_complete: true, hostname:'old-kvm'}); await p.settle();
  assert.equal(p.elements.setupForm.hidden, true);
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
  assert.match(p.elements.credentialsResult.textContent, /войти|аутентификац/i);
  p.elements.settingsSsid.value = 'office'; p.elements.settingsWifiPassword.value = 'wifi-secret';
  await p.submit('wifiForm');
  assert.equal(p.calls.find(c => c.url === '/api/network/connect').body.ssid, 'office');
  assert.equal(p.calls.some(c => c.url === '/api/setup/complete'), false);
  assert.equal(p.elements.settingsWifiPassword.value, '');
});

test('Tailscale link and auth-key actions never submit Wi-Fi or open an async popup', async () => {
  const p = page({onboarding_complete: true}); await p.settle();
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
  const p = page({onboarding_complete:true}); await p.settle();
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

test('LAN bootstrap uses a password field and HTTPS POST only, retaining the active Wi-Fi', async () => {
  const p = page(); await p.settle();
  Object.entries({bootstrapToken:'one-use-secret', bootstrapUsername:'owner',
    bootstrapPassword:'new-secret', bootstrapHostname:'desk-kvm'}).forEach(([id,value]) => {
    assert.ok(p.elements[id], `Bootstrap field ${id} is available`); p.elements[id].value = value;
  });
  await p.submit('bootstrapForm');
  const request = p.calls.find(c => c.url === '/api/bootstrap/complete');
  assert.equal(request.method, 'POST');
  assert.equal(request.credentials, 'omit');
  assert.equal(request.body.token, 'one-use-secret');
  assert.equal('ssid' in request.body, false);
  assert.equal(p.calls.some(c => c.url.includes('one-use-secret')), false);
  assert.equal(p.elements.bootstrapToken.value, '');
  assert.equal(p.elements.bootstrapPassword.value, '');
  assert.match(p.elements.bootstrapNote.textContent, /10/);
});

test('LAN bootstrap refuses HTTP and clears secrets on rejected or expired tokens', async () => {
  const http = page({}, 'http:'); await http.settle();
  assert.ok(http.elements.bootstrapToken, 'Bootstrap token entry exists');
  http.elements.bootstrapToken.value = 'secret';
  await http.submit('bootstrapForm');
  assert.equal(http.calls.some(c => c.url === '/api/bootstrap/complete'), false);
  assert.match(http.elements.bootstrapResult.textContent, /HTTPS/);
  const p = page(); await p.settle();
  p.setResponse({detail:'Token expired or already used'});
  p.elements.bootstrapToken.value = 'secret'; p.elements.bootstrapPassword.value = 'secret';
  await p.submit('bootstrapForm');
  assert.equal(p.elements.bootstrapToken.value, '');
  assert.equal(p.elements.bootstrapPassword.value, '');
  assert.equal(p.elements.bootstrapResult.textContent, 'Token expired or already used');
});

test('settings report missing capture, independent services, revisions and rollback errors', async () => {
  const p = page({onboarding_complete:true, video:false, video_service:true, keyboard:true, mouse:false,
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
  const p = page({onboarding_complete:true}); await p.settle();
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

test('opening settings never claims the exclusive KVM input socket', async () => {
  const p = page({onboarding_complete:true}); await p.settle();
  assert.equal(p.sockets.length, 0);
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.sockets.length, 0);
  p.elements.capture.click();
  assert.equal(p.sockets.length, 1, 'Only explicit capture opens a control session');
});

test('leaving control relinquishes the exclusive socket without background reconnect', async () => {
  const p = page({onboarding_complete:true}); await p.settle();
  p.elements.capture.click();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  assert.equal(p.sockets[0].readyState, 3);
  assert.equal(p.timeouts.length, 0);
  p.elements.capture.click();
  p.sockets.at(-1).onclose({code:4429});
  assert.equal(p.timeouts.length, 0, 'Another active controller must not cause reconnect churn');
  assert.match(p.elements.status.textContent, /друг|занят|сесси/i);
});

test('public LAN bootstrap does not request protected API, scan, stream or input', async () => {
  const p = page({}, 'https:', {'/api/bootstrap/status':{complete:false, bootstrap_available:true}});
  await p.settle();
  assert.deepEqual(p.calls.map(c=>c.url), ['/api/bootstrap/status']);
  assert.equal(p.elements.bootstrapForm.hidden, false);
  assert.equal(p.elements.setupForm.hidden, true);
  assert.equal(p.sockets.length, 0);
  assert.equal(p.elements.video.src, undefined);
  const css = fs.readFileSync(path.join(root, 'web/style.css'), 'utf8');
  assert.match(css, /\[hidden\]\s*\{[^}]*display:\s*none\s*!important/, 'Hidden forms override grid styling');
});

test('network handoff displays durable transaction and reconnect addresses, then refreshes after reconnect', async () => {
  const routes = {'/api/network/transaction':{id:'a'.repeat(32), state:'failed',
    error:'Previous Wi-Fi restored', addresses:['http://192.168.4.1/']}};
  const p = page({onboarding_complete:true}, 'https:', routes); await p.settle();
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

test('first-run empty SSID preserves LAN and failed requests never retain submitted secrets', async () => {
  const p = page(); await p.settle();
  p.elements.panelPassword.value = 'secret'; p.elements.wifiPassword.value = 'wifi-secret';
  p.setResponse({detail:'Invalid hostname'});
  await p.submit('setupForm');
  assert.equal('ssid' in p.calls.find(c=>c.url === '/api/setup/complete').body, false);
  assert.equal(p.elements.panelPassword.value, '');
  assert.equal(p.elements.wifiPassword.value, '');
  assert.equal(p.elements.setupResult.textContent, 'Invalid hostname');
});

test('losing transport during handoff reports unknown outcome rather than claiming failure or success', async () => {
  const p = page({onboarding_complete:true}); await p.settle();
  p.setResponse(new Error('Failed to fetch'));
  p.elements.settingsWifiPassword.value = 'secret';
  await p.submit('wifiForm');
  assert.match(p.elements.wifiResult.textContent, /неизвестен|переподключ/i);
  assert.equal(p.elements.settingsWifiPassword.value, '');
});

test('scan failures remain visible in normal settings with manual SSID fallback', async () => {
  const p = page({onboarding_complete:true}, 'https:', {'/api/network/scan':{detail:'Radio unavailable'}});
  await p.settle();
  assert.match(p.elements.scanResult.textContent, /SSID.*вручную|введите.*SSID/i);
  assert.match(p.elements.scanResult.textContent, /Radio unavailable/);
  assert.equal(p.elements.scanWifi.disabled, false);
  assert.equal(p.elements.settingsSsid.disabled, false);
});

test('missing capture uses one actionable message and technical details stay in advanced settings', async () => {
  const p = page({onboarding_complete:true, video:false, tailscale:{state:'NeedsLogin', error:'daemon offline'}}); await p.settle();
  assert.match(p.elements.captureNotice.textContent, /Подключите.*HDMI/i);
  assert.doesNotMatch(p.elements.captureNotice.textContent, /Cedrus|UVC|dev\/video|HID/);
  assert.equal(p.elements.tailscaleSummary.textContent, 'Не подключён');
  assert.match(p.elements.tailscaleStatus.textContent, /NeedsLogin/);
});

test('bootstrap hides irrelevant setup and control disclosures', async () => {
  const p = page({}, 'https:', {'/api/bootstrap/status':{complete:false, bootstrap_available:true}}); await p.settle();
  for (const id of ['setupNote', 'wifiSection', 'advancedSettings', 'screenAdvanced', 'capture', 'fullscreen', 'backToScreen']) assert.equal(p.elements[id].hidden, true, id);
  assert.equal(p.elements.bootstrapForm.hidden, false);
});

test('unfinished setup has no everyday controls even after returning to screen', async () => {
  const p = page(); await p.settle();
  for (const id of ['capture', 'fullscreen', 'advancedSettings', 'screenAdvanced', 'wifiForm']) assert.equal(p.elements[id].hidden, true, id);
  p.document.querySelector('[data-panel="kvmPanel"]').click();
  assert.equal(p.elements.capture.hidden, true);
  p.elements.screen.click();
  assert.equal(p.sockets.length, 0);
});

test('CAD timeout, navigation and failed acknowledgement close its transient session without reconnect', async () => {
  for (const reason of ['timeout', 'navigation', 'error']) {
    const p = page({onboarding_complete:true}); await p.settle();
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
    const p = page({onboarding_complete:true}); await p.settle();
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
  const p = page({onboarding_complete:true}); await p.settle();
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
    const p = page({onboarding_complete:true}); await p.settle();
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
  const p = page({onboarding_complete:true, video:true, video_service:true}); await p.settle();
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
  const p = page({onboarding_complete:true}); await p.settle();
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
  const p = page({onboarding_complete:true}); await p.settle();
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
  const bootstrap = page({}, 'https:', {'/api/bootstrap/status':{complete:false, bootstrap_available:true}});
  await bootstrap.settle(); bootstrap.elements.cad.click();
  assert.equal(bootstrap.sockets.length, 0);
});