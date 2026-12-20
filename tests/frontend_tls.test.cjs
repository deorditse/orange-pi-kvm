const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');
// Existing operational fixtures explicitly model a server-verified generation.
const resolvedUpdate = {job_id:'a'.repeat(32),phase:'unchanged',installed_sha:'b'.repeat(40),available_sha:'b'.repeat(40),resolved:true,can_continue:false,acknowledged:false,error:null};
const verifiedSetup = {complete:true,step:'ready',wifi_ready:true,tailscale_ready:true,update:resolvedUpdate};
// Standalone copy of the existing deterministic DOM boundary; shipped script executes.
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
    setTimeout: fn => {timeouts.push(fn); return timeouts.length;}, clearTimeout() {}, setInterval: fn => intervals.push(fn), clearInterval() {},
    fetch: async (url, options = {}) => {
      calls.push({url, ...options, body: options.body ? JSON.parse(options.body) : undefined});
      const data = await (routes[url] ?? (url === '/api/auth/session' ? {authenticated:Boolean(status.onboarding_complete), password_change_required:false, factory_login_available:false, username:'admin', csrf_token:'csrf-fixture'} : url === '/api/status' ? status : url === '/api/setup/update/status' ? status.setup?.update : url === '/api/network/scan' ? {networks: []} : response));
      if (data instanceof Error) throw data;
      return {ok: !data?.detail, status: data?.httpStatus || (data?.detail ? 400 : 200), json: async () => data};
    }};
  vm.runInNewContext(fs.readFileSync(path.join(root, 'web/app.js'), 'utf8'), context);
  return {elements, calls, document, window, sockets, intervals, timeouts, status,
    setResponse(v) {response = v;},
    async settle() {await new Promise(setImmediate);},
    async submit(id) {await elements[id].onsubmit({preventDefault() {}});}};
}
const domain='orangepizero2w.taila06ad9.ts.net';
const readyTLS=()=>({ready:true,domain,expires_at:Math.floor(Date.now()/1000)+3600,phase:'ready',error:null});
const running=()=>({connected:true,state:'Running',dns_name:domain,own_ips:['100.99.0.40'],ips:['100.99.0.40'],dashboard_url:'https://'+domain+'/',tls:readyTLS()});
const statusFor=ts=>({onboarding_complete:true,setup:verifiedSetup,tailscale:ts});

test('only activated own FQDN is a trusted remote link; pending/error/expiry/IP remain non-links',async()=>{
  const p=page(statusFor(running())); await p.settle();
  assert.equal(p.elements.remoteAddress.value,'https://'+domain+'/');
  assert.ok(p.elements.tlsStatus,'Public TLS preparation/readiness indicator');
  assert.match(p.elements.tlsStatus.textContent,/HTTPS.*готов/);
  assert.equal(p.elements.remoteDashboardLink.target,'_blank');
  for(const tls of [undefined,{}, {...readyTLS(),ready:false,phase:'waiting'},
      {...readyTLS(),ready:false,phase:'failed',error:'issuance_failed'},
      {...readyTLS(),ready:'true'}, {...readyTLS(),phase:'renewing'},
      {...readyTLS(),expires_at:1},{...readyTLS(),expires_at:'9999999999'},
      {...readyTLS(),domain:'peer.tail.ts.net'}]){
    p.status.tailscale={...running(),tls}; await p.intervals[0]();
    assert.equal(p.elements.remoteConnection.hidden,true);
    assert.equal(p.elements.remoteDashboardLink.href,undefined);
    assert.equal(p.elements.remoteAddress.value,'');
    assert.equal(p.elements.copyRemoteAddress.disabled,true);
    assert.ok(p.elements.tlsStatus.textContent.length>0);
  }
  for(const dashboard_url of ['https://100.99.0.40/','https://peer.tail.ts.net/',
      'https://'+domain+'/?x=1','https://'+domain+':444/','http://'+domain+'/']){
    p.status.tailscale={...running(),dashboard_url}; await p.intervals[0]();
    assert.equal(p.elements.remoteConnection.hidden,true,dashboard_url);
  }
  assert.equal(p.sockets.length,0);
});

function deferred(){let resolve;const promise=new Promise(yes=>resolve=yes);return {resolve,promise};}
const normal={authenticated:true,password_change_required:false,csrf_token:'new-csrf',username:'owner'};
async function loginAs(p){p.elements.loginPassword.value='LOCAL-fixture-existing';p.setResponse(normal);await p.submit('loginForm');await p.settle();}
const remoteUI=p=>['tlsStatus','remoteAddress','remoteDashboardLink','remoteConnection','copyRemoteAddress','remoteCopyResult']
  .map(id=>[p.elements[id].textContent,p.elements[id].value,p.elements[id].href,p.elements[id].hidden,p.elements[id].disabled]);

test('completed scheduled TLS refresh preserves settings toolbar and never claims input',async()=>{
  const p=page(statusFor(running()));await p.settle();
  p.document.querySelector('[data-panel="setupPanel"]').click();
  await p.intervals[0]();
  assert.equal(p.elements.capture.hidden,true);assert.equal(p.elements.fullscreen.hidden,true);
  assert.equal(p.elements.settingsEntry.hidden,true);assert.equal(p.sockets.length,0);
  p.status.tailscale={...running(),tls:{...readyTLS(),ready:false,error:'expired'}};
  await p.intervals[0]();
  assert.equal(p.elements.kvmPanel.hidden,false,'Verified LAN is retained on remote expiry');
  assert.equal(p.elements.capture.hidden,true);assert.equal(p.elements.remoteConnection.hidden,true);
});

test('TLS readiness polling remains single-flight and expired next response cannot resurrect a link',async()=>{
  const routes={},p=page(statusFor(running()),'https:',routes);await p.settle();
  const old=deferred();routes['/api/status']=old.promise;
  const pending=p.intervals[0]();await p.settle();const count=p.calls.length;
  const overlap=p.intervals[0]();await p.settle();assert.equal(p.calls.length,count);
  delete routes['/api/status'];p.status.tailscale={...running(),tls:{...readyTLS(),ready:false,error:'expired'}};
  old.resolve(statusFor(running()));await pending;await overlap;await p.intervals[0]();
  assert.equal(p.elements.remoteConnection.hidden,true);assert.equal(p.sockets.length,0);
});
for(const outcome of [statusFor(running()),new Error('obsolete TLS status')]){
  test('old-session TLS completion cannot repaint a replacement session: '+(outcome.message||'ready'),async()=>{
    const routes={},p=page(statusFor(running()),'https:',routes);await p.settle();
    const old=deferred();routes['/api/status']=old.promise;
    const pending=p.intervals[0]();await p.settle();
    await p.elements.logout.click();delete routes['/api/status'];
    p.status.tailscale={...running(),tls:{...readyTLS(),ready:false,phase:'waiting'}};
    await loginAs(p);const before=remoteUI(p);
    old.resolve(outcome);await pending;
    assert.deepEqual(remoteUI(p),before);assert.equal(p.sockets.length,0);
    await p.intervals.at(-1)();assert.equal(p.elements.remoteConnection.hidden,true);
  });
}

test('browser consumes actual serialized native Tailscale projection, not a fabricated ready URL',async()=>{
  const {execFileSync}=require('node:child_process');
  const code=`import json,subprocess,datetime
from test_tls_status import TLSStatusTests,DOMAIN
from opikvm.tailscale import TailscaleClient
case=TLSStatusTests(); case.setUp()
try:
    case.value['not_after']=int(datetime.datetime.now().timestamp())+3600
    case.write()
    data={'BackendState':'Running','TailscaleIPs':['100.99.0.40'],'Self':{'DNSName':DOMAIN+'.'}}
    def runner(*args,**kwargs): return subprocess.CompletedProcess(args,0,json.dumps(data),'')
    print(json.dumps(TailscaleClient(runner).status()))
finally: case.doCleanups()
`;
  const ts=JSON.parse(execFileSync(path.join(root,'.venv/bin/python'),['-c',code],
    {cwd:root,env:{...process.env,PYTHONPATH:path.join(root,'src')+':'+path.join(root,'tests')},encoding:'utf8'}));
  assert.equal(ts.tls.ready,true);assert.equal(ts.dashboard_url,'https://'+domain+'/');
  const p=page(statusFor(ts));await p.settle();
  assert.equal(p.elements.remoteAddress.value,ts.dashboard_url);assert.equal(p.sockets.length,0);
});

test('copying trusted FQDN is explicit and late clipboard completion cannot restore expired readiness',async()=>{
  const p=page(statusFor(running()));await p.settle();
  const pending=deferred(),writes=[];
  p.window.navigator={clipboard:{writeText:address=>{writes.push(address);return pending.promise;}}};
  const copying=p.elements.copyRemoteAddress.click();await p.settle();
  assert.deepEqual(writes,['https://'+domain+'/']);
  p.status.tailscale={...running(),tls:{...readyTLS(),ready:false,error:'expired'}};
  await p.intervals[0]();const before=remoteUI(p);
  pending.resolve();await copying;assert.deepEqual(remoteUI(p),before);
  assert.equal(p.elements.copyRemoteAddress.disabled,true);assert.equal(p.sockets.length,0);
});
