const {chromium}=require('playwright');
// Réglages is a link of the page (the end of a tab's title line), which the shell opens itself
const openSettings=async p=>{await p.waitForFunction(()=>window.followLink);await p.evaluate(()=>{followLink('paceforge://devices');});};
// The Coaching tab left on its « Liste » (/activities, a reading page like Santé), then Santé: the tab goes back to it in place
const listSeen=async p=>{await p.evaluate(()=>fullNavigate('https://paceforge.fr/activities'));await p.evaluate(()=>fullNavigate('https://paceforge.fr/sante'));};
const assert=require('node:assert/strict'),fs=require('node:fs');
// NATIVE_SENDER=origin: the same screens with Android's messages, which name the site and never its page (mocks.tsx)
const bundle=fs.readFileSync(process.env.NATIVE_PREVIEW_BUNDLE||'/tmp/paceforge-native-preview.js','utf8');
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  async function page(unpaired=false,os=''){const p=await browser.newPage({viewport:{width:393,height:852}});await p.route('http://native.test/**',r=>r.fulfill({contentType:'text/html',body:'<html><body style="margin:0"><div id="app" style="height:100dvh;display:flex"></div><script src="/bundle.js"></script></body></html>'}));await p.route('**/bundle.js',r=>r.fulfill({contentType:'text/javascript',body:bundle}));await p.goto('http://native.test/?'+(unpaired?'unpaired=1&':'')+(process.env.NATIVE_SENDER==='origin'||os?'android=1&':'')+(os?'os='+os:''));await p.waitForFunction(()=>window.actual);return p;}
  const p=await page();await p.waitForFunction(()=>window.nonce);
  assert.equal(await p.evaluate(()=>collects),0,'health read before identity verified');
  assert.equal(await p.locator('[data-testid="mock-webview"]').count(),1);
  assert.equal(await p.evaluate(()=>actual),'https://paceforge.fr/sante');
  await p.evaluate(()=>reply());await p.waitForFunction(()=>collects===1&&refreshes.length===1);
  assert.deepEqual(await p.evaluate(()=>navigations),['https://paceforge.fr/sante'],'cold sync navigated to bridge');
  assert.equal(await p.evaluate(()=>actual),'https://paceforge.fr/sante');
  await p.evaluate(()=>foreground());assert.equal(await p.evaluate(()=>collects),1,'immediate foreground repeated full sync');
  const nonce=await p.evaluate(()=>window.nonce);
  assert.equal(await p.evaluate(()=>pull()),false,'native reload should become data refresh');
  await p.waitForFunction(n=>window.nonce!==n,nonce);await p.evaluate(()=>reply());
  await p.waitForFunction(()=>collects===2&&refreshes.length===2);
  assert.deepEqual(await p.evaluate(()=>refreshes),[false,true]);
  assert.equal(await p.getByRole('button',{name:'Actualiser les données',exact:true}).count(),0,'only the pull gesture should remain');
  await p.waitForFunction(()=>pullEnabled);await p.evaluate(()=>pull());await p.evaluate(()=>reply());
  await p.waitForFunction(()=>collects===3&&refreshes.length===3);
  await p.evaluate(()=>terminate());assert.equal(await p.evaluate(()=>reloads),1);
  assert.equal(await p.evaluate(()=>pull()),true,'content process recovery must be allowed to reload');
  await p.close();
  const reading=await page();await reading.waitForFunction(()=>window.nonce);
  await reading.evaluate(()=>{window.holdHealth=true;void reply();});await reading.waitForFunction(()=>window.releaseHealth);
  await reading.getByRole('tab',{name:'Coaching',exact:true}).click();await reading.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  await reading.evaluate(()=>releaseHealth());await reading.waitForFunction(()=>writes.some(u=>u.endsWith('/api/mobile/daily')));await reading.waitForTimeout(300);
  assert.ok(await reading.evaluate(()=>new URL(actual).pathname==='/coaching'),'sync completion restored an obsolete tab');await reading.close();
  // an event: its link shared through the system's sheet, its invitation opened by the app's own address (docs/evenements.md)
  const invited=await page();await invited.waitForFunction(()=>window.nonce);await invited.evaluate(()=>reply());await invited.waitForFunction(()=>collects===1);
  const invitation='https://paceforge.fr/coaching/evenements/invitation/ld3B8jrhBvPUWb4a1NBJ8UtA';
  await invited.evaluate(url=>{webMessage({type:'share',text:'Tu viens ?',url:'https://evil.test/'});webMessage({type:'share',text:'Tu viens ?',url});},invitation);
  assert.deepEqual(await invited.evaluate(()=>shared),[{message:'Tu viens ?\n'+invitation}]);
  await invited.evaluate(()=>appLink('paceforge://evenement/ld3B8jrhBvPUWb4a1NBJ8UtA'));
  await invited.waitForFunction(url=>actual.split('?')[0]===url,invitation);
  await invited.close();
  const cancelled=await page();await cancelled.waitForFunction(()=>window.nonce);
  await cancelled.evaluate(()=>{window.holdHealth=true;void reply();});await cancelled.waitForFunction(()=>window.releaseHealth);
  await cancelled.evaluate(()=>{followLink('https://paceforge.fr/auth/logout');navigate('https://paceforge.fr/auth/login');releaseHealth();});
  await cancelled.waitForTimeout(300);
  assert.deepEqual(await cancelled.evaluate(()=>writes),[],'logout during a foreground read must prevent uploads and token rotation');
  assert.deepEqual(await cancelled.evaluate(()=>refreshes),[]);
  assert.equal(await cancelled.evaluate(()=>actual),'https://paceforge.fr/auth/login','cancelled sync must not restore an old destination');
  await cancelled.close();
  const checking=await page();await checking.waitForFunction(()=>window.nonce);
  await checking.evaluate(()=>{followLink('https://paceforge.fr/auth/logout');void reply();});
  await checking.waitForTimeout(300);
  assert.equal(await checking.evaluate(()=>collects),0,'a session reply queued before logout must not authorize a new upload');
  assert.deepEqual(await checking.evaluate(()=>writes),[]);
  assert.equal(JSON.parse(await checking.evaluate(()=>JSON.parse(sessionStorage.getItem('secure'))['paceforge.phone.v1.bg'])).blocked,'logout');
  await checking.close();
  // Réglages tapped while the first sync runs: it opens by itself once the sync is over; another tab forgets it
  const asked=await page();await asked.waitForFunction(()=>window.nonce);
  await asked.evaluate(()=>{window.holdHealth=true;void reply();});await asked.waitForFunction(()=>window.releaseHealth);
  await openSettings(asked);await asked.waitForTimeout(100);
  assert.equal(await asked.evaluate(()=>window.connectionNonce),undefined,'Réglages waits for the sync');
  await asked.evaluate(()=>releaseHealth());await asked.waitForFunction(()=>window.connectionNonce);
  await asked.close();
  // Réglages tapped while the page refreshes behind: it waits for the end, and never shows a bare « Réessayer »
  const behind=await page();await behind.waitForFunction(()=>window.nonce);await behind.evaluate(()=>reply());
  await behind.waitForFunction(()=>window.webMessage);
  await behind.evaluate(()=>{window.connectionNonce=undefined;webMessage({type:'refresh-state',active:true});});
  await openSettings(behind);await behind.waitForTimeout(150);
  assert.equal(await behind.getByRole('button',{name:'Réessayer',exact:true}).count(),0,'Réglages during a refresh behind: no bare retry');
  assert.equal(await behind.evaluate(()=>window.connectionNonce),undefined,'Réglages waits for the refresh behind');
  await behind.evaluate(()=>webMessage({type:'refresh-state',active:false}));await behind.waitForFunction(()=>window.connectionNonce);
  await behind.close();
  const superseded=await page();await superseded.waitForFunction(()=>window.nonce);
  await superseded.evaluate(()=>{window.holdHealth=true;void reply();});await superseded.waitForFunction(()=>window.releaseHealth);
  await superseded.evaluate(()=>followLink('https://paceforge.fr/auth/logout'));
  await openSettings(superseded);
  await superseded.waitForFunction(()=>window.connectionNonce);
  await superseded.evaluate(()=>releaseHealth());await superseded.waitForTimeout(100);
  await superseded.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await superseded.waitForFunction(()=>['/settings','/sante'].includes(new URL(actual).pathname));  // the reply handled (the old account's page replaced)
  assert.deepEqual(await superseded.evaluate(()=>writes),[],'an old completion must neither upload nor cancel the new account bridge');
  await superseded.close();
  const course=await page();await course.waitForFunction(()=>window.nonce);
  await course.evaluate(()=>{window.holdHealth=true;void reply();});await course.waitForFunction(()=>window.releaseHealth);
  await course.getByRole('tab',{name:'Courses',exact:true}).click();await course.waitForFunction(()=>actual.includes('/simulator'));
  await course.evaluate(()=>releaseHealth());await course.waitForTimeout(100);
  assert.deepEqual(await course.evaluate(()=>refreshes),[],'unsaved course was refreshed');await course.close();
  const wrong=await page();await wrong.waitForFunction(()=>window.nonce);await wrong.evaluate(()=>reply({user_id:99}));
  assert.equal(await wrong.evaluate(()=>collects),0);assert.ok(await wrong.getByRole('button',{name:/compte affiché a changé/}).isVisible());
  await wrong.evaluate(()=>pull());await wrong.waitForFunction(()=>refreshes.length===1);
  assert.equal(await wrong.evaluate(()=>collects),0);
  assert.ok(await wrong.getByRole('button',{name:/Reconnecte le téléphone/}).isVisible(),'refreshing services must not hide the broken phone association');
  assert.equal(await wrong.evaluate(()=>actual),'https://paceforge.fr/sante');await wrong.close();
  const login=await page();await login.waitForFunction(()=>window.nonce);await login.evaluate(()=>reply({type:'session-login'}));
  await login.waitForFunction(()=>actual.includes('/mobile/session'));
  await login.evaluate(()=>navigate('https://paceforge.fr/auth/login'));
  assert.ok(await login.getByText('Connexion au compte',{exact:true}).isVisible());
  await login.evaluate(()=>navigate(source));await login.evaluate(()=>reply());await login.waitForFunction(()=>collects===1&&new URL(actual).pathname==='/sante');await login.close();
  const offline=await page();await offline.waitForFunction(()=>window.nonce);await offline.evaluate(()=>reply({type:'session-unavailable'}));
  assert.equal(await offline.evaluate(()=>collects),0);assert.ok(await offline.getByRole('button',{name:/Impossible de vérifier/}).isVisible());
  assert.equal(await offline.evaluate(()=>actual),'https://paceforge.fr/sante');await offline.close();
  const empty=await page(true);await empty.waitForTimeout(100);assert.equal(await empty.evaluate(()=>pull()),false);
  assert.equal(await empty.evaluate(()=>collects),0);assert.deepEqual(await empty.evaluate(()=>refreshes),[true]);
  await empty.close();
  const partial=await page();await partial.waitForFunction(()=>window.nonce);
  await partial.evaluate(()=>{window.partialHealth=true;return reply();});
  await partial.waitForFunction(()=>refreshes.length===1);
  assert.equal(await partial.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).count(),1);
  await partial.evaluate(()=>{window.holdCloud=true;pull();});await partial.evaluate(()=>reply());
  await partial.waitForFunction(()=>refreshes.length===2);
  assert.equal(await partial.getByText('Actualisation…',{exact:true}).count(),1,'one shared progress message for phone and services');
  assert.equal(await partial.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).count(),0,'no stale error while retrying');
  await partial.evaluate(()=>{webMessage({type:'refresh-notice',message:'COROS indisponible. Réessaie dans les connexions.'});finishRefresh();});
  const notice=partial.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/});
  assert.equal(await notice.count(),1);await notice.click();
  await partial.waitForFunction(()=>window.connectionNonce);
  await partial.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'attention',garmin:'disconnected',strava:'disconnected'}}));
  // Réglages is the site's page (owner, 2026-12-20: one look, no list of the app's own); the notice stays over it
  await partial.waitForFunction(()=>new URL(actual).pathname==='/settings');
  assert.equal(await partial.getByRole('button',{name:/COROS indisponible/}).count(),1,'failure detail must remain available');
  await partial.evaluate(()=>followLink('https://paceforge.fr/mobile/devices'));
  assert.match(await partial.locator('body').innerText(),/Lecture du sommeil interrompue/,'phone receipt must retain the separate cause');
  await partial.getByRole('tab',{name:'Santé',exact:true}).click();
  await partial.waitForFunction(()=>actual.includes('/sante'));
  await partial.evaluate(()=>webMessage({type:'refresh-notice',message:''}));
  await partial.getByRole('button',{name:/COROS indisponible/}).waitFor({state:'detached'});
  assert.equal(await partial.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).count(),1,'cloud success cannot clear a failed phone read');
  await partial.evaluate(()=>{window.partialHealth=false;window.holdCloud=false;pull();});
  await partial.evaluate(()=>reply());await partial.waitForFunction(()=>refreshes.length===3);
  assert.equal(await partial.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).count(),0,'successful phone retry clears its warning');
  await partial.evaluate(()=>webMessage({type:'appearance',dark:true}));
  assert.equal(await partial.getByRole('tab',{name:'Santé',exact:true}).locator('..').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(14, 14, 16)');
  await partial.close();
  // A refresh that did not reach the server leaves « Connexion interrompue »: once the server answers about the
  // connections, that notice is stale and goes (a provider's error, above, stays for « Détails › »).
  const stale=await page();await stale.waitForFunction(()=>window.nonce);await stale.evaluate(()=>reply());
  await stale.waitForFunction(()=>refreshes.length===1);
  await stale.evaluate(()=>webMessage({type:'refresh-notice',message:'Connexion interrompue. Les dernières données restent affichées.',reach:true}));
  const cut=stale.getByRole('button',{name:/Connexion interrompue/});await cut.waitFor();await cut.click();
  await stale.waitForFunction(()=>window.connectionNonce);
  await stale.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'disconnected',garmin:'disconnected',strava:'connected'}}));
  await stale.getByText(/Connexion interrompue/).first().waitFor({state:'detached'});
  assert.equal(await stale.getByRole('alert').count(),0,'a reached server must not leave the unreached notice in red');
  await stale.close();
  const delayed=await page();await delayed.waitForFunction(()=>window.nonce);
  await delayed.evaluate(()=>{window.partialHealth=true;return reply();});
  await delayed.waitForFunction(()=>refreshes.length===1);
  // A late bridge commit must recover even though source still points to Santé.
  await delayed.evaluate(()=>navigate('https://paceforge.fr/mobile/session?nonce='+'b'.repeat(64)));
  await delayed.waitForFunction(()=>new URL(actual).pathname==='/sante',null,{timeout:1500});
  assert.equal(await delayed.evaluate(()=>collects),1,'orphan bridge must not repeat a health import');
  const routesBeforeDetails=await delayed.evaluate(()=>navigations.length);
  await delayed.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).click();
  assert.ok(await delayed.getByRole('heading',{name:'Apple Santé',exact:true}).isVisible());
  assert.equal(await delayed.evaluate(()=>navigations.length),routesBeforeDetails,'local phone receipt must not navigate through the connection bridge');
  await delayed.evaluate(()=>{window.holdHealth=true;window.partialHealth=false;});
  await delayed.getByRole('button',{name:'Synchroniser',exact:true}).click();
  await delayed.waitForFunction(()=>actual.includes('/mobile/session'));
  await delayed.evaluate(()=>{void reply();});await delayed.waitForFunction(()=>window.releaseHealth);
  await delayed.evaluate(()=>{window.holdNavigation=true;releaseHealth();});
  await delayed.waitForFunction(()=>new URL(source).pathname==='/sante');
  await delayed.getByRole('tab',{name:'Santé',exact:true}).click();
  assert.equal(await delayed.locator('[data-testid="mock-webview"]').locator('..').evaluate(el=>getComputedStyle(el).opacity),'0','bridge must stay hidden while the dashboard is loading');
  await delayed.evaluate(()=>{window.holdNavigation=false;finishNavigation();});
  await delayed.waitForFunction(()=>new URL(actual).pathname==='/sante');
  // the bridge shows once the dashboard has loaded: React paints it a moment after the navigation ends (read at once, a
  // slow runner saw '0'); an app that stayed hidden still fails here, on the wait
  await delayed.waitForFunction(()=>getComputedStyle(document.querySelector('[data-testid="mock-webview"]').parentElement).opacity==='1');
  assert.equal(await delayed.evaluate(()=>collects),2);
  await delayed.close();
  const pairing=await page(true);
  await openSettings(pairing);
  await pairing.waitForFunction(()=>window.connectionNonce);
  await pairing.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'disconnected',garmin:'disconnected',strava:'disconnected'}}));
  await pairing.waitForFunction(()=>new URL(actual).pathname==='/settings');
  await pairing.evaluate(()=>followLink('https://paceforge.fr/mobile/devices'));  // its Apple Santé row
  await pairing.waitForFunction(()=>actual.includes('/mobile/connect?'));
  assert.equal(await pairing.locator('[data-testid="mock-webview"]').locator('..').evaluate(el=>getComputedStyle(el).opacity),'1','account confirmation must remain visible');
  await pairing.evaluate(()=>reply({type:'pair',challenge:new URL(actual).searchParams.get('challenge'),code:'c'.repeat(43)}));
  // the paired phone's first sync; the page underneath is Réglages' own, which the pairing started from
  await pairing.waitForFunction(()=>collects===1&&new URL(actual).pathname==='/settings');
  await pairing.getByRole('heading',{name:'Apple Santé',exact:true}).waitFor();
  await pairing.getByRole('tab',{name:'Santé',exact:true}).click();
  await pairing.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await pairing.close();
  const noData=await page();await noData.waitForFunction(()=>window.nonce);
  await noData.evaluate(()=>{window.emptyHealth=true;window.partialHealth=true;window.holdHealth=true;void reply();});
  await noData.waitForFunction(()=>window.releaseHealth);
  await noData.evaluate(()=>navigate('https://paceforge.fr/mobile/session?nonce='+'c'.repeat(64)));
  await noData.evaluate(()=>releaseHealth());
  await noData.waitForFunction(()=>new URL(actual).pathname==='/sante',null,{timeout:1500});
  assert.equal(await noData.evaluate(()=>collects),1);
  assert.ok(await noData.getByRole('button',{name:/Apple Santé.*Lecture du sommeil/}).isVisible(),'empty interrupted reads must retain their warning after returning');
  await noData.close();
  const soft=await page(true);
  await listSeen(soft);
  await soft.evaluate(()=>{window.softTabs=true;window.staleFrame=true;window.holdSoft=true;});
  const softLoads=await soft.evaluate(()=>navigations.length);
  await soft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await soft.waitForFunction(()=>window.softTasks?.length===1);
  await soft.evaluate(()=>webMessage({type:'tab-navigation',nonce:'wrong',url:softTasks[0].target,status:'fallback'}));
  assert.equal(await soft.evaluate(()=>navigations.length),softLoads,'an unrelated soft-navigation nonce must not trigger fallback');
  await soft.evaluate(()=>finishSoft());
  await soft.waitForFunction(()=>new URL(actual).pathname==='/activities');
  assert.equal(await soft.evaluate(()=>navigations.length),softLoads,'a supported tab must keep the same WebView document');
  await soft.evaluate(()=>{window.holdSoft=false;});
  await soft.getByRole('tab',{name:'Santé',exact:true}).click();
  await soft.waitForFunction(()=>new URL(actual).pathname==='/sante');
  assert.equal(await soft.evaluate(()=>navigations.length),softLoads,'returning to a main tab must not use source navigation');
  await soft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await soft.waitForFunction(()=>new URL(actual).pathname==='/activities');
  await openSettings(soft);
  await soft.waitForFunction(()=>window.connectionNonce);
  // while the account is checked, a loader: never the app's own list, then the site's page over it (owner, 2026-12-20)
  assert.equal(await soft.getByRole('heading',{name:'Réglages',exact:true}).count(),0,'no native list before Réglages\' page');
  // the check is asked in the tap itself, before React draws the screen: wait for the loader, which stays until the reply
  await soft.getByLabel('Chargement des réglages',{exact:true}).waitFor({timeout:5000});
  assert.equal(await soft.getByRole('heading',{name:'Réglages',exact:true}).count(),0,'no native list beside the loader');
  await soft.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  // the account check ran inline, in the original WK frame (no navigation); then Réglages is the site's own page
  await soft.waitForFunction(()=>new URL(actual).pathname==='/settings');
  assert.equal(await soft.evaluate(()=>navigations.length),softLoads,'Réglages: its page in the same document');
  assert.equal(await soft.getByLabel('Chargement de PaceForge',{exact:true}).count(),0,'Réglages shown once there');
  await soft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await soft.waitForFunction(()=>new URL(actual).pathname==='/activities');
  await soft.getByRole('tab',{name:'Courses',exact:true}).click();
  await soft.waitForFunction(()=>new URL(actual).pathname==='/simulator');
  assert.equal(await soft.evaluate(()=>navigations.length),softLoads,'every tab changes in the same document');
  // the page changes by itself (a link): its tab lights; Android tells it as a load begun and over, never hidden
  await soft.evaluate(()=>{androidPush('https://paceforge.fr/activity/7');});
  await soft.waitForFunction(()=>[...document.querySelectorAll('[role=tab]')].some(t=>t.innerText.includes('Coaching')&&getComputedStyle(t.lastElementChild).fontWeight==='700'));
  assert.equal(await soft.getByLabel('Chargement de PaceForge',{exact:true}).count(),0,'a page changed in place must stay shown');
  // Coaching pulled down: read again in place, never a new document
  await soft.evaluate(()=>{androidPush('https://paceforge.fr/coaching');});
  assert.equal(await soft.evaluate(()=>pull()),false,'the pull on Coaching reads the page again in place');
  assert.equal(await soft.evaluate(()=>scripts.at(-1).includes('paceforgeTabs.reload()')),true);
  await soft.close();
  // Android tells a page changed in place as a load begun, « loading » while anything is, and never its end: Réglages
  // and the tabs are shown all the same (25 Dec 2026: Réglages stayed on its loader after paceforge://devices)
  const pushed=await page(true,'android');
  await listSeen(pushed);
  await pushed.evaluate(()=>{window.softTabs=true;window.pushLoading=true;});
  const pushedLoads=await pushed.evaluate(()=>navigations.length);
  await openSettings(pushed);
  await pushed.waitForFunction(()=>window.connectionNonce);
  await pushed.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await pushed.waitForFunction(()=>new URL(actual).pathname==='/settings');
  await pushed.getByLabel(/^Chargement/).first().waitFor({state:'detached',timeout:5000});
  assert.equal(await pushed.getByTestId('mock-webview').isVisible(),true,'Réglages shown');
  await pushed.getByRole('tab',{name:'Courses',exact:true}).click();
  await pushed.waitForFunction(()=>new URL(actual).pathname==='/simulator');
  await pushed.getByLabel(/^Chargement/).first().waitFor({state:'detached',timeout:5000});
  assert.equal(await pushed.evaluate(()=>navigations.length),pushedLoads,'in the same document');
  // a link of the page itself; an answer that is not this start's changes nothing
  await pushed.evaluate(()=>{window.holdShown=true;androidPush('https://paceforge.fr/activity/7',true);});
  await pushed.getByLabel('Chargement de PaceForge',{exact:true}).waitFor({timeout:5000});
  await pushed.evaluate(()=>webMessage({type:'page-shown',nonce:'wrong'}));
  await pushed.waitForTimeout(80);
  assert.equal(await pushed.getByLabel('Chargement de PaceForge',{exact:true}).count(),1);
  await pushed.evaluate(()=>pageShown());
  await pushed.getByLabel('Chargement de PaceForge',{exact:true}).waitFor({state:'detached',timeout:5000});
  await pushed.close();
  const interruptedSoft=await page(true);
  await listSeen(interruptedSoft);
  await interruptedSoft.evaluate(()=>{window.softTabs=true;window.staleFrame=true;window.holdSoft=true;});
  await interruptedSoft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await interruptedSoft.waitForFunction(()=>window.softTasks?.length===1);
  await interruptedSoft.evaluate(()=>{window.obsoleteSoft=finishSoft;window.obsoleteSoftTask=softTasks[0];});
  await openSettings(interruptedSoft);
  await interruptedSoft.waitForFunction(()=>new URL(actual).pathname==='/mobile/connections');
  await interruptedSoft.evaluate(()=>obsoleteSoft());
  await interruptedSoft.waitForTimeout(80);
  assert.equal(await interruptedSoft.getByLabel('Chargement des réglages',{exact:true}).count(),1,'an obsolete reading navigation must not reopen Activities over Settings');
  assert.equal(await interruptedSoft.evaluate(()=>new URL(actual).pathname),'/mobile/connections','leaving a delayed reading tab must cancel its document change');
  await interruptedSoft.evaluate(()=>webMessage({type:'tab-navigation',nonce:obsoleteSoftTask.nonce,url:obsoleteSoftTask.target,page_url:obsoleteSoftTask.target,status:'ready'}));
  await interruptedSoft.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await interruptedSoft.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  assert.equal(await interruptedSoft.evaluate(()=>new URL(actual).pathname),'/settings','a queued old ready cannot supersede the selected native screen');
  await interruptedSoft.close();
  const savingSoft=await page(true);
  await listSeen(savingSoft);
  await savingSoft.evaluate(()=>{window.softTabs=true;window.holdSoft=true;});
  await savingSoft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await savingSoft.waitForFunction(()=>window.softTasks?.length===1);
  await savingSoft.evaluate(()=>{window.holdLeave=true;});
  await openSettings(savingSoft);
  await savingSoft.waitForFunction(()=>window.finishLeave);
  assert.equal(await savingSoft.evaluate(()=>new URL(actual).pathname),'/sante','a pending reading save must complete before routed Settings leaves the document');
  assert.equal(await savingSoft.evaluate(()=>scripts.some(s=>s.includes('window.paceforgeTabs?.beforeLeave?.()'))),true,'cancelled reading navigation must still run the save barrier');
  await savingSoft.evaluate(()=>{window.holdLeave=false;finishLeave();});
  await savingSoft.waitForFunction(()=>new URL(actual).pathname==='/mobile/connections');
  await savingSoft.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await savingSoft.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  await savingSoft.close();
  const retrySoft=await page(true);
  await listSeen(retrySoft);
  await retrySoft.evaluate(()=>{window.softTabs=true;window.holdSoft=true;});
  await retrySoft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await retrySoft.waitForFunction(()=>window.softTasks?.length===1);
  await retrySoft.evaluate(()=>{
   window.holdLeave=true;
   const original=window.setTimeout;
   window.setTimeout=(callback,ms,...args)=>{
    if(ms===20000){window.expireLeave=()=>callback(...args);return original(()=>{},60000);}
    return original(callback,ms,...args);
   };
  });
  await openSettings(retrySoft);
  await retrySoft.waitForFunction(()=>window.expireLeave&&window.finishLeave);
  const firstRetryNonce=await retrySoft.evaluate(()=>JSON.parse(scripts.filter(s=>s.includes("type:'navigation-ready'")).at(-1).match(/nonce:("[^\"]+")/)[1]));
  await retrySoft.evaluate(()=>expireLeave());
  await retrySoft.getByRole('button',{name:/La sauvegarde prend trop de temps/}).click();
  await retrySoft.waitForFunction(n=>{
   const script=scripts.filter(s=>s.includes("type:'navigation-ready'")).at(-1);
   return JSON.parse(script.match(/nonce:("[^\"]+")/)[1])!==n;
  },firstRetryNonce);
  assert.equal(await retrySoft.evaluate(()=>new URL(actual).pathname),'/sante','retrying a timed-out save must await a fresh reading save barrier');
  await retrySoft.evaluate(n=>webMessage({type:'navigation-ready',nonce:n,ok:true}),firstRetryNonce);
  assert.equal(await retrySoft.evaluate(()=>new URL(actual).pathname),'/sante','the expired save nonce cannot approve a retry');
  await retrySoft.evaluate(()=>{window.holdLeave=false;finishLeave();});
  await retrySoft.waitForFunction(()=>new URL(actual).pathname==='/mobile/connections');
  await retrySoft.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await retrySoft.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  await retrySoft.close();
  const committedSoft=await page(true);
  await listSeen(committedSoft);
  await committedSoft.evaluate(()=>{window.softTabs=true;window.staleFrame=true;window.holdSoft=true;window.commitSoftBeforeReady=true;});
  await committedSoft.getByRole('tab',{name:'Coaching',exact:true}).click();
  await committedSoft.waitForFunction(()=>window.oldHistory);
  await openSettings(committedSoft);
  await committedSoft.waitForFunction(()=>new URL(actual).pathname==='/mobile/connections');
  await committedSoft.evaluate(()=>{oldHistory();finishSoft();});
  await committedSoft.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await committedSoft.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  // Réglages replaced the document: its old history can no longer commit
  assert.equal(await committedSoft.evaluate(()=>new URL(actual).pathname),'/settings','a delayed history commit must not leave Settings after its account response');
  await committedSoft.getByRole('tab',{name:'Santé',exact:true}).click();
  await committedSoft.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await committedSoft.close();
  const activitiesFrame=await page(true);
  await activitiesFrame.evaluate(()=>fullNavigate('https://paceforge.fr/activities'));
  await activitiesFrame.evaluate(()=>{window.softTabs=true;window.staleFrame=true;});
  await activitiesFrame.getByRole('tab',{name:'Santé',exact:true}).click();
  await activitiesFrame.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await activitiesFrame.evaluate(()=>{window.holdSoft=true;window.commitSoftBeforeReady=true;});
  await activitiesFrame.getByRole('tab',{name:'Coaching',exact:true}).click();
  await activitiesFrame.waitForFunction(()=>window.oldHistory);
  await openSettings(activitiesFrame);
  await activitiesFrame.waitForFunction(()=>new URL(actual).pathname==='/mobile/connections');
  await activitiesFrame.evaluate(()=>{oldHistory();finishSoft();});
  await activitiesFrame.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await activitiesFrame.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  await activitiesFrame.close();
  const webLink=await page(true);
  await webLink.evaluate(()=>fullNavigate('https://paceforge.fr/activities'));
  await webLink.evaluate(()=>{window.softTabs=true;window.staleFrame=true;});
  await webLink.getByRole('tab',{name:'Santé',exact:true}).click();
  await webLink.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await webLink.evaluate(()=>softWebNavigate('https://paceforge.fr/activities?sport=bike'));
  await openSettings(webLink);
  await webLink.waitForFunction(()=>window.connectionNonce);
  await webLink.evaluate(()=>oldHistory());
  await webLink.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await webLink.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  // Réglages replaced the document: its old history can no longer commit
  assert.equal(await webLink.evaluate(()=>new URL(actual).pathname),'/settings','a web link without a native task must preserve Settings and its inline account binding');
  await webLink.close();
  const softSync=await page(); await softSync.waitForFunction(()=>window.nonce);
  await softSync.evaluate(()=>reply()); await softSync.waitForFunction(()=>refreshes.length===1);
  await listSeen(softSync);
  await softSync.evaluate(()=>{window.softTabs=true;window.staleFrame=true;});
  const syncLoads=await softSync.evaluate(()=>navigations.length);
  await softSync.getByRole('tab',{name:'Coaching',exact:true}).click();
  await softSync.waitForFunction(()=>new URL(actual).pathname==='/activities');
  const softSyncNonce=await softSync.evaluate(()=>window.nonce);
  await softSync.evaluate(()=>pull()); await softSync.waitForFunction(n=>window.nonce!==n,softSyncNonce);
  await softSync.evaluate(()=>reply()); await softSync.waitForFunction(()=>collects===2&&refreshes.length===2);
  assert.equal(await softSync.evaluate(()=>navigations.length),syncLoads,'nonce/account verification after soft navigation uses the same trusted reading frame');
  await softSync.close();
  const navigation=await page(true);
  await navigation.getByRole('tab',{name:'Courses',exact:true}).click();
  await navigation.waitForFunction(()=>actual.includes('/simulator'));
  await navigation.evaluate(()=>navigate('https://paceforge.fr/simulator/routes/42?view=plan'));
  const before=await navigation.evaluate(()=>navigations.length);
  await navigation.getByRole('tab',{name:'Courses',exact:true}).click();
  assert.equal(await navigation.evaluate(()=>navigations.length),before,'the active tab again: the page answers, the shell loads nothing');
  assert.ok(await navigation.evaluate(()=>scripts.at(-1).includes('paceforgeTabAgain("/simulator")')),'the active tab again: asked of the page (static/js/back.js)');
  // a page that shows its own way back: the shell adds no « Retour aux réglages »
  await navigation.evaluate(()=>webMessage({type:'page-back',link:true}));
  await navigation.evaluate(()=>{window.holdLeave=true;});
  await navigation.getByRole('tab',{name:'Coaching',exact:true}).click();
  await navigation.waitForFunction(()=>window.finishLeave);
  assert.ok(await navigation.evaluate(()=>actual.includes('/simulator/routes/42')),'must wait for save before switching');
  await navigation.evaluate(()=>webMessage({type:'navigation-ready',nonce:'wrong',ok:true}));
  assert.ok(await navigation.evaluate(()=>actual.includes('/simulator/routes/42')),'unrelated messages cannot approve navigation');
  await navigation.evaluate(()=>{window.failLeave=true;finishLeave();});
  await navigation.getByRole('button',{name:/Ton plan n’a pas été enregistré/}).waitFor();
  assert.ok(await navigation.evaluate(()=>actual.includes('/simulator/routes/42')),'save failure must keep the edited plan');
  await navigation.evaluate(()=>{window.holdLeave=false;window.failLeave=false;});
  await navigation.getByRole('button',{name:/Ton plan n’a pas été enregistré/}).click();
  await navigation.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  await navigation.evaluate(()=>navigate('https://paceforge.fr/activity/7'));
  await navigation.getByRole('tab',{name:'Courses',exact:true}).click();
  await navigation.waitForFunction(()=>actual.includes('/simulator/routes/42?view=plan'));
  await navigation.getByRole('tab',{name:'Coaching',exact:true}).click();
  await navigation.waitForFunction(()=>actual.includes('/activity/7'));
  await navigation.evaluate(()=>webMessage({type:'appearance',dark:true}));
  const beforeSettings=await navigation.evaluate(()=>navigations.length);
  await openSettings(navigation);
  await navigation.waitForFunction(()=>window.connectionNonce);
  await navigation.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'disconnected',garmin:'disconnected',strava:'disconnected'}}));
  // Réglages: the site's page (its theme is the site's), one load; Coaching takes back the detail it showed
  await navigation.waitForFunction(()=>new URL(actual).pathname==='/settings');
  assert.equal(await navigation.evaluate(()=>navigations.length),beforeSettings+1,'Réglages: one load of /settings');
  await navigation.getByRole('tab',{name:'Coaching',exact:true}).click();
  await navigation.waitForFunction(()=>actual.includes('/activity/7'));
  const afterSettings=await navigation.evaluate(()=>navigations.length);
  const oldConnectionNonce=await navigation.evaluate(()=>window.connectionNonce);
  await openSettings(navigation);
  await navigation.waitForFunction(n=>window.connectionNonce!==n,oldConnectionNonce);
  const cancelledNonce=await navigation.evaluate(()=>window.connectionNonce);
  await navigation.getByRole('tab',{name:'Coaching',exact:true}).click();
  await navigation.evaluate(n=>webMessage({type:'connections',nonce:n,transport:'inline',user_id:1,name:'Late reply',providers:{coros:'disconnected',garmin:'disconnected',strava:'disconnected'}}),cancelledNonce);
  assert.equal(await navigation.getByText('Coaching',{exact:true}).evaluate(el=>getComputedStyle(el).color),'rgb(92, 195, 209)','a late Settings reply must not take back navigation');
  assert.equal(await navigation.evaluate(()=>navigations.length),afterSettings,'leaving a slow Settings check must be immediate');
  await navigation.close();
  const settingsLogin=await page(true);
  await openSettings(settingsLogin);
  await settingsLogin.waitForFunction(()=>window.connectionNonce);
  await settingsLogin.evaluate(()=>reply({type:'connections-login'}));
  await settingsLogin.waitForFunction(()=>actual.includes('/mobile/connections'));
  await settingsLogin.evaluate(()=>navigate('https://paceforge.fr/auth/login'));
  assert.ok(await settingsLogin.getByText('Connexion au compte',{exact:true}).isVisible());
  await settingsLogin.evaluate(()=>fullNavigate('https://paceforge.fr/sante'));
  await settingsLogin.waitForFunction(()=>actual.includes('/mobile/connections'));
  await settingsLogin.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'connected',garmin:'disconnected',strava:'disconnected'}}));
  await settingsLogin.waitForFunction(()=>new URL(actual).pathname==='/settings');  // Réglages: the site's page
  await settingsLogin.close();
  const changedAccount=await page(true);
  await changedAccount.evaluate(()=>navigate('https://paceforge.fr/activity/7'));
  await openSettings(changedAccount);
  await changedAccount.waitForFunction(()=>window.connectionNonce);
  await changedAccount.evaluate(()=>{window.accountId=2;return reply({type:'connections',user_id:2,name:'Second athlete',providers:{coros:'disconnected',garmin:'disconnected',strava:'disconnected'}});});
  // the old account's page is replaced: Réglages, the site's page, of the account now signed in
  await changedAccount.waitForFunction(()=>new URL(actual).pathname==='/settings');
  await changedAccount.getByRole('tab',{name:'Coaching',exact:true}).click();
  await changedAccount.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  assert.equal(await changedAccount.evaluate(()=>collects),0,'account status check must not collect health');
  await changedAccount.close();
  // The app's screens of COROS, Garmin and Strava (owner, 2026-10-17): the Apple Santé screen's two actions,
  // a sign-in sheet in the app, no « Autres marques » nor « Actualiser ».
  const screens=await page();await screens.waitForFunction(()=>window.nonce);await screens.evaluate(()=>reply());
  await screens.waitForFunction(()=>collects===1);
  await openSettings(screens);
  await screens.waitForFunction(()=>window.connectionNonce);
  const linked={coros:'connected',garmin:'disconnected',strava:'disconnected'};
  await screens.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,details:{coros:{last_sync:'2026-10-17T05:58:43+00:00',notice:null}}}),linked);
  // Réglages is the site's page (owner, 2026-12-16: « tout sur la même page »); its rows open the app's screens
  await screens.waitForFunction(()=>new URL(actual).pathname==='/settings');
  assert.equal(await screens.getByRole('button',{name:'Retour aux réglages',exact:true}).count(),0,'Réglages is the page: no way « back » to it');
  await screens.evaluate(()=>followLink('https://paceforge.fr/connect/coros'));
  await screens.getByRole('heading',{name:'COROS',exact:true}).waitFor();
  assert.ok(await screens.getByText(/Dernière synchronisation/).isVisible());
  assert.ok(await screens.getByRole('button',{name:'Déconnecter COROS',exact:true}).isVisible());
  await screens.getByRole('button',{name:'Synchroniser',exact:true}).click();
  await screens.waitForFunction(()=>scripts.at(-1).includes('provider=coros&action=sync')&&scripts.at(-1).includes('"POST"'));
  await screens.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,result:'Synchronisation lancée.'}),linked);
  await screens.getByText('Synchronisation lancée.',{exact:true}).waitFor();
  await screens.getByRole('button',{name:'‹ Réglages',exact:true}).click();
  await screens.waitForFunction(()=>window.connectionNonce&&scripts.at(-1).includes('connections-unavailable')&&!scripts.at(-1).includes('action='));
  // the check ran inline over /settings, already the document: the reply's own load of /settings is waited for,
  // else the link below could reach the app before the reply (no state yet, another check instead of the sheet)
  const beforeReply=await screens.evaluate(()=>navigations.length);
  await screens.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p}),linked);
  await screens.waitForFunction(n=>navigations.length>n&&new URL(actual).pathname==='/settings',beforeReply);
  // a row's « Connecter » of a connection not linked: its screen and its sign-in sheet at once
  await screens.evaluate(()=>followLink('https://paceforge.fr/auth/strava'));
  await screens.getByRole('heading',{name:'Strava',exact:true}).waitFor();
  await screens.waitForFunction(()=>scripts.at(-1).includes('provider=strava&action=link'));
  await screens.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,link:'https://paceforge.fr/mobile/oauth/strava#ticket'}),linked);
  await screens.waitForFunction(()=>(window.authSessions||[]).length===1);
  assert.equal(await screens.evaluate(()=>authSessions[0]),'https://paceforge.fr/mobile/oauth/strava#ticket','the sheet opens PaceForge’s ticket page');
  await screens.waitForFunction(()=>window.connectionNonce&&scripts.at(-1).includes('connections-unavailable')&&!scripts.at(-1).includes('action='));
  // Garmin closed (its former login, 4 Dec. 2026): its screen says the server's one sentence, no button
  const closedNotice='L’ancienne connexion Garmin est fermée : tes données déjà reçues restent. La connexion officielle la remplacera.';
  await screens.evaluate(([p,n])=>reply({type:'connections',name:'Athlete',providers:p,closed:{garmin:true},details:{garmin:{last_sync:null,notice:n}}}),[linked,closedNotice]);
  await screens.getByRole('heading',{name:'Strava',exact:true}).waitFor();  // the screen stays, the sheet's outcome said there
  await screens.evaluate(()=>followLink('https://paceforge.fr/connect/garmin'));
  await screens.getByText(closedNotice,{exact:true}).waitFor();
  assert.equal(await screens.getByRole('button',{name:/Connecter Garmin/}).count(),0,'no button while it is closed');
  assert.equal(await screens.evaluate(()=>authSessions.length),1,'nothing opens for a closed connection');
  await screens.close();
  // /settings reached by a web link before Réglages' own check: a row's « Connecter » reads the state, then opens the sheet
  const early=await page();await early.waitForFunction(()=>window.nonce);await early.evaluate(()=>reply());
  await early.waitForFunction(()=>collects===1);
  await early.evaluate(()=>navigate('https://paceforge.fr/settings'));
  await early.evaluate(()=>followLink('https://paceforge.fr/auth/strava'));
  await early.getByRole('heading',{name:'Strava',exact:true}).waitFor();
  await early.waitForFunction(()=>window.connectionNonce&&scripts.at(-1).includes('connections-unavailable')&&!scripts.at(-1).includes('action='));
  await early.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p}),linked);
  await early.waitForFunction(()=>scripts.at(-1).includes('provider=strava&action=link'));
  await early.close();
  // Garmin through its official connection (its brand guidelines, « Authenticating applications »): « Garmin Connect »
  // in full on its screen, its buttons and its message; its tile, unaltered, at 88 pt above its card
  const gc=await page();await gc.waitForFunction(()=>window.nonce);await gc.evaluate(()=>reply());
  await gc.waitForFunction(()=>collects===1);
  await openSettings(gc);
  await gc.waitForFunction(()=>window.connectionNonce);
  await gc.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,official:{garmin:true}}),linked);
  await gc.waitForFunction(()=>new URL(actual).pathname==='/settings');
  await gc.evaluate(()=>{window.authResult={type:'success',url:'paceforge://devices?connection=garmin&result=ok'};});
  await gc.evaluate(()=>followLink('https://paceforge.fr/connect/garmin'));
  await gc.getByRole('heading',{name:'Garmin Connect',exact:true}).waitFor();
  assert.equal(await gc.getByRole('heading',{name:'Garmin',exact:true}).count(),0,'never « Garmin » alone');
  await gc.waitForFunction(()=>scripts.at(-1).includes('provider=garmin&action=link'));
  await gc.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,official:{garmin:true},link:'https://paceforge.fr/mobile/oauth/garmin#ticket'}),linked);
  await gc.waitForFunction(()=>(window.authSessions||[]).length===1);
  assert.equal(await gc.evaluate(()=>authSessions[0]),'https://paceforge.fr/mobile/oauth/garmin#ticket');
  await gc.waitForFunction(()=>window.connectionNonce&&scripts.at(-1).includes('connections-unavailable')&&!scripts.at(-1).includes('action='));
  await gc.evaluate(()=>{delete window.authResult;});
  await gc.evaluate(p=>reply({type:'connections',name:'Athlete',providers:p,official:{garmin:true}}),linked);
  await gc.getByText('Garmin Connect connecté. Tes données arrivent.',{exact:true}).waitFor();
  const tile=gc.getByRole('img',{name:'Garmin Connect',exact:true});
  const box=await tile.evaluate(el=>{const r=el.parentElement.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};});
  assert.ok(box&&box.width===88&&box.height===88,`the tile at 88 × 88 pt: ${JSON.stringify(box)}`);
  assert.equal(await gc.getByText('Retrouve les mesures et activités de Garmin Connect.',{exact:true}).count(),0,'no intro under the title (owner, 8 Dec 2026)');
  const card=await gc.getByRole('button',{name:'Connecter Garmin Connect',exact:true}).boundingBox();
  assert.ok(card&&card.y>=box.y+box.height,'the tile above its card');
  // react-native-web: the Image's view (its size, its style) holds the picture as a background; the <img> is its label
  assert.deepEqual(await tile.evaluate(el=>[el.parentElement,...el.parentElement.children].map(n=>{const s=getComputedStyle(n);return [s.borderRadius,s.filter,s.opacity!=='0'||n===el];})),
    [['0px','none',true],['0px','none',true],['0px','none',true]],'nothing alters it: no radius, no filter, no tint');
  assert.ok(await gc.getByRole('button',{name:'Connecter Garmin Connect',exact:true}).isVisible());
  if(process.env.PF_NATIVE_SCREENSHOTS) await gc.screenshot({path:require('path').join(process.env.PF_NATIVE_SCREENSHOTS,'native-garmin-connect.png'),fullPage:true});
  await gc.close();
  // A push refused without the consent to health data (403 health_consent_required): Santé asks for it itself (its
  // card); elsewhere the server's sentence alone, with « Ouvrir Santé »; the consent page, then Santé, sends at once.
  const sentence='Accepte le suivi de tes données de santé dans PaceForge pour envoyer tes mesures.';
  const consent=await page();await consent.waitForFunction(()=>window.nonce);
  await consent.evaluate(s=>{window.failStatus=403;window.failBody={detail:s,code:'health_consent_required'};return reply();},sentence);
  await consent.waitForFunction(()=>collects===1&&writes.some(u=>u.endsWith('/api/mobile/daily')));
  await consent.waitForTimeout(150);
  assert.equal(await consent.getByRole('button',{name:/Accepte le suivi/}).count(),0,'Santé asks for the consent itself');
  await consent.getByRole('tab',{name:'Coaching',exact:true}).click();await consent.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  const consentNotice=consent.getByRole('button',{name:sentence+' Ouvrir Santé.',exact:true});
  await consentNotice.waitFor();
  assert.match(await consentNotice.innerText(),/^Accepte le suivi de tes données de santé dans PaceForge pour envoyer tes mesures\.\s*Ouvrir Santé$/,'the sentence once, no step or code');
  assert.equal(await consent.evaluate(()=>collects),1,'a refusal is not retried at once');
  assert.equal(await consent.evaluate(()=>JSON.parse(JSON.parse(sessionStorage.getItem('secure'))['paceforge.phone.v1']).token),'fixture','still paired');
  await consentNotice.click();await consent.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await openSettings(consent);
  await consent.waitForFunction(()=>window.connectionNonce);
  await consent.evaluate(()=>reply({type:'connections',name:'Athlete',providers:{coros:'disconnected',garmin:'disconnected',strava:'disconnected'}}));
  await consent.waitForFunction(()=>new URL(actual).pathname==='/settings');
  await consent.evaluate(()=>followLink('https://paceforge.fr/mobile/devices'));  // its Apple Santé row
  await consent.getByText('Accord à donner',{exact:true}).waitFor();
  assert.equal((await consent.locator('body').innerText()).split(sentence).length,2,'said once in the phone receipt');
  await consent.getByRole('button',{name:'Ouvrir Santé',exact:true}).click();await consent.waitForFunction(()=>new URL(actual).pathname==='/sante');
  assert.equal(await consent.evaluate(()=>collects),1);
  const refusedNonce=await consent.evaluate(()=>window.nonce);
  await consent.evaluate(()=>{navigate('https://paceforge.fr/sante/consentement?next=%2Fsante');window.failStatus=0;window.failBody=undefined;navigate('https://paceforge.fr/sante');});
  await consent.waitForFunction(n=>window.nonce!==n,refusedNonce);await consent.evaluate(()=>reply());
  await consent.waitForFunction(()=>collects===2&&refreshes.length===1);
  await consent.getByRole('tab',{name:'Coaching',exact:true}).click();await consent.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  await consent.waitForTimeout(100);
  assert.equal(await consent.getByRole('button',{name:/Accepte le suivi/}).count(),0,'cleared once a push is accepted');
  await consent.close();
  // The native Coaching tab: second like on the site, after Santé, a full load like Courses (never the two reading tabs' soft
  // navigation), a pull that reloads the page itself, its last screen kept, its calendar link handed to the system.
  // react-native-web renders no aria-selected from accessibilityState: the selected tab is the one in bold
  const selectedTab=async p=>(await p.getByRole('tab').evaluateAll(all=>all.filter(t=>getComputedStyle(t.lastElementChild).fontWeight==='700').map(t=>t.innerText))).join('+');
  const coaching=await page();await coaching.waitForFunction(()=>window.nonce);
  await coaching.evaluate(()=>reply());await coaching.waitForFunction(()=>collects===1&&refreshes.length===1);
  assert.deepEqual(await coaching.getByRole('tab').allInnerTexts(),['Santé','Coaching','Courses'],'three tabs, in the site order');
  // the first screen at a cold start: Santé, its tab selected
  assert.equal(await selectedTab(coaching),'Santé');assert.equal(await coaching.evaluate(()=>new URL(actual).pathname),'/sante');
  for(const width of [320,393]){
   await coaching.setViewportSize({width,height:852});
   const labels=await coaching.getByRole('tab').evaluateAll(all=>all.map(tab=>{const text=tab.firstElementChild,box=tab.getBoundingClientRect(),range=document.createRange();range.selectNodeContents(text);const r=range.getBoundingClientRect();return{label:tab.innerText,inside:r.left>=box.left-0.5&&r.right<=box.right+0.5,lines:Math.round(r.height/parseFloat(getComputedStyle(text).lineHeight||'16'))||1,target:box.height>=44};}));
   assert.deepEqual(labels.filter(l=>!l.inside||l.lines>1||!l.target),[],`tab labels on one line inside 44 pt targets at ${width}`);
  }
  await coaching.screenshot({path:(process.env.PF_PREVIEW_OUTPUT||'/tmp')+'/native-tabs-393.png'});
  await coaching.getByRole('tab',{name:'Coaching',exact:true}).click();
  await coaching.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  assert.equal(await selectedTab(coaching),'Coaching');
  assert.equal(await coaching.evaluate(()=>navigations.filter(u=>new URL(u).pathname==='/coaching').length),1,'Coaching must load as a document');
  assert.equal(await coaching.evaluate(()=>(window.softTasks||[]).length),1,'Coaching is asked in place first; a page that cannot falls back to a document');
  await coaching.waitForFunction(()=>pullEnabled===true);
  assert.equal(await coaching.evaluate(()=>pull()),false,'a pull on Coaching reads its page again in place');
  assert.equal(await coaching.evaluate(()=>scripts.at(-1).includes('paceforgeTabs.reload()')),true);
  await coaching.waitForTimeout(100);
  assert.deepEqual(await coaching.evaluate(()=>[collects,refreshes.length]),[1,1],'a pull on Coaching starts no phone or provider sync');
  const coachingLoads=await coaching.evaluate(()=>navigations.length);
  await coaching.getByRole('tab',{name:'Coaching',exact:true}).click();await coaching.waitForTimeout(50);
  assert.equal(await coaching.evaluate(()=>navigations.length),coachingLoads,'the current tab tapped again must not reload');
  // the calendar feed, and nothing else, goes to the system
  const feed='webcal://paceforge.fr/coaching/cal/Kikqo8SpCo7sO8Rb_X1p5RlGL5HtHVQXf-lMJmevX_A.ics';
  assert.equal(await coaching.evaluate(url=>followLink(url),feed),false,'webcal never loads in the WebView');
  assert.deepEqual(await coaching.evaluate(()=>[opened,window.unlisted||[]]),[[feed],[]],'the calendar feed is handed to the system by the app');
  for(const url of ['webcal://paceforge.fr.evil.test/coaching/cal/Kikqo8SpCo7sO8Rb_X1p5RlGL5HtHVQXf-lMJmevX_A.ics','webcal://paceforge.fr/settings','webcal://evil.test/coaching/cal/Kikqo8SpCo7sO8Rb_X1p5RlGL5HtHVQXf-lMJmevX_A.ics','tel:+33123456789','webcal://paceforge.fr/coaching/cal/Kikqo8SpCo7sO8Rb_X1p5RlGL5HtHVQXf-lMJmevX_A.ics?next=1'])
   assert.equal(await coaching.evaluate(u=>followLink(u),url),false,url);
  assert.deepEqual(await coaching.evaluate(()=>opened),[feed],'no other scheme, host or path is opened by the app');
  assert.equal(await coaching.evaluate(()=>new URL(actual).pathname),'/coaching');
  // « Calendrier de l’iPhone »: Google Agenda and Outlook's « add by URL » pages go to the system's browser
  const google='https://calendar.google.com/calendar/render?cid=webcal%3A%2F%2Fpaceforge.fr%2Fcoaching%2Fcal%2Fx.ics';
  // the page asks; the system prompt, then ONLY intervals handed back to the page (never a title, a place, a calendar)
  await coaching.evaluate(()=>{const day=Date.now()+86400000;window.phoneEvents=[
    {calendarId:'home',title:'Entretien confidentiel',location:'Salle Opéra',startDate:new Date(day),endDate:new Date(day+3600000),allDay:false,availability:'busy',status:'confirmed'},
    {calendarId:'home',title:'Déjeuner avec Léa',startDate:new Date(day+7200000),endDate:new Date(day+9000000),allDay:false,availability:'free',status:'confirmed'},
    {calendarId:'home',title:'Refusé',organizer:{name:'Paul'},attendees:[{isCurrentUser:true,status:'declined'}],startDate:new Date(day+10800000),endDate:new Date(day+14400000),allDay:false,availability:'busy',status:'confirmed'},
    {calendarId:'feed',title:'Footing 45 min',startDate:new Date(day+18000000),endDate:new Date(day+20700000),allDay:false,availability:'busy'}];
   window.scripts.length=0;});
  await coaching.evaluate(()=>webMessage({type:'phone-calendar',action:'connect',state:'none'}));
  await coaching.waitForFunction(()=>scripts.some(s=>s.includes('paceforgePhoneCalendar')));
  const sent=await coaching.evaluate(()=>scripts.filter(s=>s.includes('paceforgePhoneCalendar')));
  assert.equal(sent.length,1);
  assert.equal(await coaching.evaluate(()=>calendarAsks),1,'the system prompt, once');
  const body=JSON.parse(/send\((\{.*\}), true\)/.exec(sent[0])[1]);
  assert.equal(body.intervals.length,1,'free, declined and the feed\'s own sessions are not busy');
  assert.deepEqual(Object.keys(body.intervals[0]),['start','end']);
  for(const secret of ['Entretien','Salle','Léa','Paul','Domicile','Footing','PaceForge · Coaching'])assert.ok(!sent[0].includes(secret),secret);
  assert.ok(sent[0].includes('["/settings","/coaching"].includes(location.pathname)'),'only on Réglages or Coaching');
  // a page that is not Coaching, or a refresh with nothing to read, gets nothing
  await coaching.evaluate(()=>{window.scripts.length=0;webMessage({type:'phone-calendar',action:'refresh',state:'fresh'});});
  await coaching.waitForTimeout(50);
  assert.equal(await coaching.evaluate(()=>scripts.filter(s=>s.includes('paceforgePhoneCalendar')).length),0);
  // the button lives in Réglages › « Éviter mes rendez-vous »
  await coaching.evaluate(()=>{loadDocument('https://paceforge.fr/settings?outil=agenda#agenda');window.scripts.length=0;webMessage({type:'phone-calendar',action:'connect',state:'none'});});
  await coaching.waitForFunction(()=>scripts.some(s=>s.includes('"intervals"')&&s.includes('paceforgePhoneCalendar')));
  await coaching.evaluate(()=>loadDocument('https://paceforge.fr/coaching'));
  // refused: said once, with the way to the settings; never asked again by a refresh
  await coaching.evaluate(()=>{window.calendarAccess='denied';window.scripts.length=0;webMessage({type:'phone-calendar',action:'refresh',state:'stale'});});
  await coaching.waitForFunction(()=>scripts.some(s=>s.includes('"refused":true')));
  await coaching.evaluate(()=>{window.scripts.length=0;webMessage({type:'phone-calendar',action:'refresh',state:'refused'});});
  await coaching.waitForTimeout(50);
  assert.equal(await coaching.evaluate(()=>[scripts.filter(s=>s.includes('paceforgePhoneCalendar')).length,calendarAsks]).then(String),'0,1');
  await coaching.evaluate(()=>webMessage({type:'phone-calendar',action:'settings',state:'refused'}));
  await coaching.waitForFunction(()=>opened.includes('app-settings:'));
  await coaching.evaluate(()=>{const i=opened.indexOf('app-settings:');opened.splice(i,1);});
  assert.equal(await coaching.evaluate(u=>followLink(u),google),false,'Google Agenda never loads in the WebView');
  await coaching.evaluate(()=>{const i=opened.length-1;if(opened[i]&&opened[i].startsWith('https://calendar.google.com/'))opened.splice(i,1);else window.googleNotOpened=true;});
  assert.notEqual(await coaching.evaluate(()=>window.googleNotOpened),true,'handed to the system browser');
  // a coach's page, an activity opened from a session, then back: each tab returns to its last screen
  await coaching.evaluate(()=>loadDocument('https://paceforge.fr/coaching/athletes/12'));
  assert.equal(await selectedTab(coaching),'Coaching');
  await coaching.waitForFunction(()=>pullEnabled===true);
  await coaching.evaluate(()=>loadDocument('https://paceforge.fr/coaching?refaire=1'));
  await coaching.waitForFunction(()=>pullEnabled===false);  // « Refaire le plan » is a form: no pull there
  assert.equal(await selectedTab(coaching),'Coaching');
  await coaching.evaluate(()=>loadDocument('https://paceforge.fr/coaching/athletes/12'));
  await coaching.evaluate(()=>fullNavigate('https://paceforge.fr/activity/42'));
  assert.equal(await selectedTab(coaching),'Coaching','an activity is in Coaching');
  await coaching.evaluate(()=>loadDocument('https://paceforge.fr/coaching/athletes/12'));
  assert.equal(await selectedTab(coaching),'Coaching');
  await coaching.getByRole('tab',{name:'Santé',exact:true}).click();await coaching.waitForFunction(()=>new URL(actual).pathname==='/sante');
  await coaching.getByRole('tab',{name:'Courses',exact:true}).click();await coaching.waitForFunction(()=>new URL(actual).pathname==='/simulator');
  await coaching.getByRole('tab',{name:'Coaching',exact:true}).click();
  await coaching.waitForFunction(()=>new URL(actual).pathname==='/coaching/athletes/12');
  await coaching.close();
  const noCalendar=await browser.newPage({viewport:{width:393,height:852}});
  await noCalendar.route('http://native.test/**',r=>r.fulfill({contentType:'text/html',body:'<html><body style="margin:0"><div id="app" style="height:100dvh;display:flex"></div><script src="/bundle.js"></script></body></html>'}));
  await noCalendar.route('**/bundle.js',r=>r.fulfill({contentType:'text/javascript',body:bundle}));
  await noCalendar.goto('http://native.test/?unpaired=1&nocalendar=1');await noCalendar.waitForFunction(()=>window.actual);
  await noCalendar.getByRole('tab',{name:'Coaching',exact:true}).click();await noCalendar.waitForFunction(()=>new URL(actual).pathname==='/coaching');
  assert.equal(await noCalendar.evaluate(url=>followLink(url),feed),false);
  await noCalendar.getByRole('button',{name:/Aucune app de calendrier/}).waitFor();
  await noCalendar.close();
  const unavailable=await page(true);
  await unavailable.evaluate(()=>pageFail());
  await unavailable.getByRole('heading',{name:'Écran indisponible'}).waitFor();
  await unavailable.getByRole('button',{name:'Réessayer',exact:true}).click();
  assert.equal(await unavailable.evaluate(()=>reloads),1);
  assert.equal(await unavailable.evaluate(()=>pull()),true,'offline retry must reload the document, not refresh an unavailable page');
  await unavailable.evaluate(()=>pageFail());
  await unavailable.getByRole('heading',{name:'Écran indisponible'}).waitFor();
  await unavailable.getByRole('tab',{name:'Santé',exact:true}).click();
  await unavailable.getByRole('heading',{name:'Écran indisponible'}).waitFor({state:'detached'});
  assert.equal(await unavailable.evaluate(()=>new URL(actual).pathname),'/sante','the active tab again leaves the error');
  await unavailable.close();
  console.log('Actual App: cold start, pull-only UI, error details, account safety, inline Settings/reentry/cancellation/login/account change, offline, process recovery, late bridge recovery, delayed dashboard loading, connection screens, the consent refusal and the Coaching tab (order, full load, pull, saved screen, calendar link, the iPhone calendar: intervals only, refusal, settings) passed (native APIs mocked).');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
