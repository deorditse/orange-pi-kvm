const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const repo = '/Users/dmitrijdeordice/.hermes/profiles/my-projects/worktrees/orange-pi-kvm-latency';
const original = fs.readFileSync(path.join(repo,'tests/frontend.test.cjs'),'utf8');
// Import the retained fixture verbatim without importing its registered tests.
const fixture = original.slice(0, original.indexOf("test('wizard")) + original.slice(original.indexOf('function page('), original.indexOf("test('layout"));
const exportsBox = {exports:{}};
vm.runInNewContext(fixture+'\nmodule.exports={page,verifiedSetup};', {require, __dirname:path.join(repo,'tests'), module:exportsBox, console, Buffer, URL, setImmediate});
const {page,verifiedSetup}=exportsBox.exports;
const plain = value => JSON.parse(JSON.stringify(value));

test('an obsolete heartbeat watchdog and deferred close cannot affect a replacement', async()=>{
  const p=page({onboarding_complete:true,setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const old=p.sockets[0]; old.onopen(); old.autoBuffer=true; old.deferClose=true;
  const staleHeartbeat=p.intervals.at(-1); staleHeartbeat();
  const staleWatch=p.timeouts.at(-1);
  assert.deepEqual(plain(old.sent),[{type:'ping'}]);
  p.elements.release.click();
  p.elements.capture.click(); const next=p.sockets[1]; next.onopen();
  p.elapse(100); staleWatch(); staleHeartbeat(); old.finishClose();
  assert.equal(next.readyState,1);
  assert.deepEqual(plain(next.sent),[]);
  p.intervals.at(-1)(); assert.deepEqual(plain(next.sent),[{type:'ping'}]);
});

test('heartbeat followed by key release preserves FIFO and does not synthesize HID events',async()=>{
  const p=page({onboarding_complete:true,setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const channel=p.sockets[0]; channel.onopen(); channel.autoBuffer=true;
  p.document.onkeydown({code:'KeyA',repeat:false,preventDefault(){}});
  const keyWatch=p.timeouts.at(-1);
  p.intervals.at(-1)();
  p.document.onkeyup({code:'KeyA',preventDefault(){}});
  assert.deepEqual(plain(channel.sent),[{type:'key',code:'KeyA',down:true},{type:'ping'},{type:'key',code:'KeyA',down:false}]);
  assert.equal(channel.readyState,1);
  p.elapse(100); keyWatch(); assert.equal(channel.readyState,3);
  assert.match(p.elements.status.textContent,/не подтверждено/);
});

test('logout invalidates heartbeat and motion retry callbacks across authentication',async()=>{
  const p=page({onboarding_complete:true,setup:verifiedSetup}); await p.settle();
  p.elements.capture.click(); const old=p.sockets[0]; old.onopen();
  const staleHeartbeat=p.intervals.at(-1); old.bufferedAmount=1;
  p.document.onmousemove({movementX:8,movementY:3});
  const staleMotion=p.timeouts.at(-1);
  await p.elements.logout.click(); const departedCount=old.sent.length;
  p.setResponse({authenticated:true,password_change_required:false,csrf_token:'next'});
  p.elements.loginPassword.value='fixture'; await p.submit('loginForm');
  p.elements.capture.click(); const next=p.sockets[1]; next.onopen();
  p.elapse(101); staleHeartbeat(); staleMotion();
  assert.equal(old.sent.length,departedCount);
  assert.deepEqual(plain(next.sent),[]); assert.equal(next.readyState,1);
});
