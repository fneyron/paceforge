// The account check Santé runs by itself is asked inside the page shown: a page left, or an app put away, before the
// answer never answers. Neither is a failure to say (owner's capture, 2026-12-22: « La connexion au compte prend trop
// de temps » over Coaching, the site up): the check is dropped and asked again on the next reading screen.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const bundle=fs.readFileSync(process.env.NATIVE_PREVIEW_BUNDLE||'/tmp/paceforge-native-preview.js','utf8');
const notice=/prend trop de temps|Impossible de vérifier|interrompue/;
(async()=>{
 const browser=await chromium.launch({headless:true});
 async function checking(){
  const p=await browser.newPage({viewport:{width:393,height:852}});await p.clock.install();
  await p.route('http://native.test/**',r=>r.fulfill({contentType:'text/html',body:'<html><body style="margin:0"><div id="app" style="height:100dvh;display:flex"></div><script src="/bundle.js"></script></body></html>'}));
  await p.route('**/bundle.js',r=>r.fulfill({contentType:'text/javascript',body:bundle}));
  p.setDefaultTimeout(8000);  await p.goto('http://native.test/');await p.waitForFunction(()=>window.nonce);return p;
 }
 const cases={
  // What Adrien saw on 25 Dec 2026 and nobody else knew: an error shown is told, with where it was
  async 'a slow account check is told'(){
   const p=await checking();
   await p.clock.runFor(61000);
   await p.getByText(notice).first().waitFor();
   const told=await p.evaluate(()=>problems.filter(x=>x.kind==='ecran'));
   assert.equal(told.length,1);assert.match(told[0].message,/prend trop de temps/);
   assert.equal(told[0].version,'1.1.0 (99)');assert.ok(told[0].screen);
  },
  // A link of the page (« Séance du jour ») opens Coaching: a full document, the asking script goes with the page
  async 'page left'(){
   const p=await checking(),first=await p.evaluate(()=>window.nonce);
   await p.evaluate(()=>{void loadDocument('https://paceforge.fr/coaching');});await p.clock.runFor(50);
   await p.waitForFunction(()=>actual.includes('/coaching'));
   // react-native-web does not write accessibilityState: the line over the tab says which one is on
   assert.equal(await p.getByRole('tab',{name:'Coaching',exact:true}).evaluate(e=>getComputedStyle(e).borderTopColor),'rgb(11, 95, 110)','the tab follows the page');
   await p.clock.runFor(61000);
   assert.equal(await p.getByText(notice).count(),0,'a check left with its page must not be reported as a slow connection');
   await p.getByRole('tab',{name:'Santé',exact:true}).click();
   await p.waitForFunction(n=>window.nonce!==n,first);await p.evaluate(()=>reply());
   await p.waitForFunction(()=>collects===1);
  },
  // The phone put away: on return the overdue timer runs before the app is said active again
  async 'app put away, timer first'(){
   const p=await checking(),first=await p.evaluate(()=>window.nonce);
   await p.evaluate(()=>background());await p.clock.runFor(61000);
   assert.equal(await p.getByText(notice).count(),0);
   await p.evaluate(()=>foreground());await p.waitForFunction(n=>window.nonce!==n,first);
   assert.equal(await p.getByText(notice).count(),0,'time spent away is not a slow connection');
   await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
  },
  // Back before the delay: the request cut by the pause answers « unavailable », the new check decides
  async 'app put away, cut request'(){
   const p=await checking(),first=await p.evaluate(()=>window.nonce);
   await p.evaluate(()=>{background();foreground();});
   await p.waitForFunction(n=>window.nonce!==n,first);
   await p.evaluate(n=>reply({type:'session-unavailable',nonce:n}),first);
   assert.equal(await p.getByText(notice).count(),0,'the cut request is not a failure');
   await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
  },
  async 'app put away, cut request answered first'(){
   const p=await checking(),first=await p.evaluate(()=>window.nonce);
   await p.evaluate(()=>{background();reply({type:'session-unavailable'});});
   assert.equal(await p.getByText(notice).count(),0);
   await p.evaluate(()=>foreground());await p.waitForFunction(n=>window.nonce!==n,first);
   await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
  },
  // iOS ends the page of an app put away: it is loaded again, not left blank under a notice
  async 'page ended by iOS'(){
   const p=await checking();await p.evaluate(()=>{background();terminate();});
   assert.equal(await p.evaluate(()=>window.reloads),1,'the page must come back');
   assert.equal(await p.getByText(notice).count(),0);
  },
  // In use and on the page, no answer: still said, and sooner than a minute (the tabs wait for it)
  async 'real silence'(){
   const p=await checking();await p.clock.runFor(31000);
   await p.getByRole('button',{name:/prend trop de temps/}).waitFor({timeout:3000});
   assert.equal(await p.getByRole('tab',{name:'Coaching',exact:true}).isDisabled(),false);
  },
  // Android 11 without Health Connect (25 Dec 2026): « Service not available » on its screen, and no way out
  async 'phone without Health Connect'(){
   const p=await checking(),sentence='Health Connect n’est pas installé ou pas à jour sur ce téléphone.';
   await p.evaluate(s=>{window.healthMissing=s;return reply();},sentence);
   await p.getByRole('button',{name:sentence+' Ouvrir les connexions.',exact:true}).click();
   await p.getByRole('button',{name:'Installer Health Connect',exact:true}).click();
   assert.deepEqual(await p.evaluate(()=>window.opened),['https://play.google.com/store/apps/details?id=com.google.android.apps.healthdata']);
   assert.deepEqual(await p.evaluate(()=>problems.map(x=>x.kind+' '+x.message)),[],'a state of the phone, not a problem of the app');
   assert.ok(!await p.evaluate(()=>writes.some(u=>/\/api\/mobile\/(daily|nights)/.test(u))),'nothing sent');
  },
 };
 let failed=0;
 await Promise.all(Object.entries(cases).map(async([name,run])=>{
  try{await run();console.log('ok   '+name);}catch(e){failed++;console.log('FAIL '+name+': '+String(e.message).split('\n')[0]);}
 }));
 await browser.close();
 if(failed)process.exit(1);
 console.log('interrupted account checks: ok');
})().catch(e=>{console.error(e);process.exit(1);});
