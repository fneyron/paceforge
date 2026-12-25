// A correction received over the air (src/updates.ts), in the actual App: found on screen, used on a return after ten
// minutes away, never over a tapped notification, and never told as « the app closed while on screen ».
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const bundle=fs.readFileSync(process.env.NATIVE_PREVIEW_BUNDLE||'/tmp/paceforge-native-preview.js','utf8');
(async()=>{
 const browser=await chromium.launch({headless:true});
 async function open(query=''){
  const p=await browser.newPage({viewport:{width:393,height:852}});await p.clock.install();
  await p.route('http://native.test/**',r=>r.fulfill({contentType:'text/html',body:'<html><body style="margin:0"><div id="app" style="height:100dvh;display:flex"></div><script>window.update=true;</script><script src="/bundle.js"></script></body></html>'}));
  await p.route('**/bundle.js',r=>r.fulfill({contentType:'text/javascript',body:bundle}));
  p.setDefaultTimeout(8000);await p.goto('http://native.test/'+query);await p.waitForFunction(()=>window.nonce);
  await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);await p.clock.runFor(1000);return p;
 }
 const away=async(p,ms,after=()=>{})=>{await p.evaluate(()=>background());await p.clock.runFor(ms);await p.evaluate(()=>foreground());await p.evaluate(after);await p.clock.runFor(1000);};
 const restarts=p=>p.evaluate(()=>window.restarts||0);
 let p=await open();
 assert.equal(await restarts(p),0,'never under the fingers');
 await away(p,60000);assert.equal(await restarts(p),0,'a short absence keeps the page');
 await away(p,11*60000,()=>tapReminder({url:'https://paceforge.fr/coaching?day=2026-12-25'}));
 assert.equal(await restarts(p),0,'a tapped notification wins');
 p=await open();await away(p,11*60000);assert.equal(await restarts(p),1);
 const told=await p.evaluate(()=>[sessionStorage.getItem('file:///documents/paceforge-run'),problems.length]);
 assert.deepEqual(told,[null,0],'a restart on purpose is not a crash');
 p=await open('?refused=1');
 assert.match(JSON.stringify(await p.evaluate(()=>problems)),/n’a pas démarré/,'a correction that does not start is told');
 await browser.close();console.log('over-the-air corrections: ok');
})().catch(e=>{console.error(e);process.exit(1);});
