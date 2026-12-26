// The account check Santé runs by itself is asked inside the page shown: a page left, or an app put away, before the
// answer never answers. Neither is a failure to say (owner's capture, 2026-12-22: « La connexion au compte prend trop
// de temps » over Coaching, the site up): the check is dropped and asked again on the next reading screen.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const bundle=fs.readFileSync(process.env.NATIVE_PREVIEW_BUNDLE||'/tmp/paceforge-native-preview.js','utf8');
const notice=/prend trop de temps|Impossible de vérifier|interrompue/;
(async()=>{
 const browser=await chromium.launch({headless:true});
 async function checking(query=''){
  const p=await browser.newPage({viewport:{width:393,height:852}});await p.clock.install();
  await p.route('http://native.test/**',r=>r.fulfill({contentType:'text/html',body:'<html><body style="margin:0"><div id="app" style="height:100dvh;display:flex"></div><script src="/bundle.js"></script></body></html>'}));
  await p.route('**/bundle.js',r=>r.fulfill({contentType:'text/javascript',body:bundle}));
  p.setDefaultTimeout(8000);  await p.goto('http://native.test/'+query);if(!query)await p.waitForFunction(()=>window.nonce);return p;
 }
 const none={coros:'disconnected',garmin:'disconnected',strava:'disconnected'};
 // the state of the connections read, then the sheet asked for
 async function linkAsked(p){
  await p.waitForFunction(()=>window.connectionNonce);
  await p.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p}),none);
  await p.waitForFunction(()=>scripts.at(-1).includes('provider=strava&action=link'));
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
  // Each new version of the site cuts it for some 20 s (OnePlus 8 Pro, 25 Dec 2026: « Écran indisponible » over the chat):
  // the page is asked again by itself, under its loader, and nothing is told
  async 'site being replaced'(){
   const p=await checking(),chat='https://paceforge.fr/coaching/discussion';await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
   for(let n=1;n<=10;n++){
    await p.evaluate(u=>answered(u,502),chat);
    await p.getByLabel('Chargement de PaceForge').waitFor({timeout:3000});
    assert.equal(await p.getByText('Écran indisponible').count(),0);
    await p.clock.runFor(2100);assert.equal(await p.evaluate(()=>window.reloads),n,'asked again by itself');
   }
   await p.evaluate(u=>answered(u),chat);await p.clock.runFor(5000);
   assert.equal(await p.getByLabel('Chargement de PaceForge').count(),0,'the page is there');
   assert.equal(await p.evaluate(()=>window.reloads),10);
   assert.deepEqual(await p.evaluate(()=>problems),[]);
  },
  // Down for more than a minute: said, told once, and « Réessayer » starts over
  async 'site down'(){
   const p=await checking(),chat='https://paceforge.fr/coaching/discussion';await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
   for(let n=0;n<30;n++){await p.evaluate(u=>answered(u,502),chat);await p.clock.runFor(2100);}
   await p.getByText('Écran indisponible').waitFor({timeout:3000});
   const before=await p.evaluate(()=>window.reloads);await p.clock.runFor(10000);
   assert.equal(await p.evaluate(()=>window.reloads),before,'no more by itself');
   await p.getByRole('button',{name:'Réessayer'}).click();
   assert.equal(await p.evaluate(()=>window.reloads),before+1);
   await p.evaluate(u=>answered(u),chat);
   assert.equal(await p.getByText('Écran indisponible').count(),0);
   assert.deepEqual(await p.evaluate(()=>problems.map(x=>x.kind)),['reseau']);
  },
  // Another tab asked meanwhile: that page alone, not the one before
  async 'another page while the site is replaced'(){
   const p=await checking();await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
   await p.evaluate(()=>answered('https://paceforge.fr/coaching/discussion',502));
   await p.evaluate(()=>answered('https://paceforge.fr/courses'));await p.clock.runFor(5000);
   assert.equal(await p.evaluate(()=>window.reloads||0),0);
   assert.equal(await p.getByLabel('Chargement de PaceForge').count(),0);
  },
  // In use and on the page, no answer: still said, and sooner than a minute (the tabs wait for it)
  async 'real silence'(){
   const p=await checking();await p.clock.runFor(31000);
   await p.getByRole('button',{name:/prend trop de temps/}).waitFor({timeout:3000});
   assert.equal(await p.getByRole('tab',{name:'Coaching',exact:true}).isDisabled(),false);
  },
  // Réglages asked again after a form of its own (« Déconnecter »: /settings#official-wahoo): the page is drawn again where
  // it is, and the app kept its loader over it for ever, on both phones (Android walk of 25 Dec 2026)
  async 'Réglages again after a disconnection'(){
   const p=await checking();await p.evaluate(()=>reply());await p.waitForFunction(()=>refreshes.length===1);
   await p.evaluate(()=>{navigate('https://paceforge.fr/settings#official-wahoo');window.softTabs=true;window.keepAnchor=true;followLink('paceforge://devices');});
   await p.waitForFunction(()=>window.connectionNonce);
   await p.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p}),none);
   await p.waitForFunction(()=>(window.softTasks||[]).length===1);await p.clock.runFor(1000);
   assert.equal(await p.getByLabel('Chargement de PaceForge').count(),0,'Réglages is there: no loader over it');
  },
  // Réglages slow to come in place (over 20 s): the page loads it whole by itself. On the iPhone that load was taken for
  // a change in place, the first one stayed waited for, and « Connecter » said « PaceForge se charge encore »
  async 'Connecter after a slow Réglages (iPhone)'(){
   const p=await checking();await p.evaluate(()=>reply());await p.waitForFunction(()=>refreshes.length===1);
   await p.evaluate(()=>{window.softTabs=true;window.holdSoft=true;followLink('paceforge://devices');});
   await p.waitForFunction(()=>window.connectionNonce);
   await p.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p}),none);
   await p.waitForFunction(()=>(window.softTasks||[]).length===1);
   await p.evaluate(()=>{window.connectionNonce=null;iphoneDocument(softTasks[0].target);});await p.clock.runFor(100);
   await p.evaluate(()=>followLink('https://paceforge.fr/auth/strava'));
   await p.waitForFunction(()=>scripts.at(-1).includes('provider=strava&action=link'));
   assert.equal(await p.getByText('PaceForge se charge encore').count(),0);
  },
  // « Connecter » while the page still reads its services (COROS: up to two minutes): the sheet opens at once
  async 'Connecter during a refresh'(){
   const p=await checking();await p.evaluate(()=>{window.holdCloud=true;return reply();});await p.waitForFunction(()=>refreshes.length===1);
   await p.evaluate(()=>followLink('https://paceforge.fr/auth/strava'));
   await linkAsked(p);
  },
  // « Connecter » while the account is checked: kept, opened by itself once that is over; and a sheet closed is told,
  // else the server reports a connection « jamais terminée »
  async 'Connecter during a check, sheet closed'(){
   const p=await checking();await p.evaluate(()=>followLink('https://paceforge.fr/auth/strava'));
   await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1);
   await linkAsked(p);
   await p.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,link:'https://paceforge.fr/mobile/oauth/strava#ticket'}),none);
   await p.waitForFunction(()=>(window.authSessions||[]).length===1);
   await p.waitForFunction(()=>problems.some(x=>x.kind==='annule'));
   assert.deepEqual(await p.evaluate(()=>problems.filter(x=>x.kind==='annule')),[{kind:'annule',brand:'strava'}]);
  },
  // The account to confirm and the consent are read at one's own pace (« prend trop de temps », Android, 25 Dec 2026)
  async 'account confirmed slowly'(){
   const p=await checking('?unpaired=1');await p.waitForFunction(()=>window.followLink);await p.clock.runFor(200);
   await p.evaluate(()=>{window.holdNavigation=true;followLink('https://paceforge.fr/mobile/devices');});
   await p.waitForFunction(()=>source.includes('/mobile/connect?'));
   await p.evaluate(()=>finishNavigation());await p.clock.runFor(180000);
   assert.equal(await p.getByText(notice).count(),0,'reading the page is not a slow connection');
   assert.ok(await p.evaluate(()=>actual.includes('/mobile/connect?')));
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
