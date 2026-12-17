const { chromium } = require('playwright');
const { coachingTab } = require('../../tests/browser/app-shell.cjs');
const base='http://127.0.0.1:8891'; const dpr=+process.env.DPR||1;
const paths=(process.env.PATHS||'/sante,/activities,/coaching,/simulator/routes/1').split(',');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:440,height:956},deviceScaleFactor:dpr,isMobile:true,hasTouch:true,colorScheme:process.env.SCHEME||'light'});
await p.addInitScript(()=>{window.ReactNativeWebView={postMessage(){}};window.paceforgeNativeRefresh=2;});await p.addInitScript(coachingTab);
for(const [i,u] of paths.entries()){await p.goto(base+u,{waitUntil:'networkidle'});await p.waitForTimeout(800);await p.evaluate(()=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode())n.nodeValue=n.nodeValue.replace(/Course test UX/g,'Trail du Semnoz');});await p.screenshot({path:`/tmp/shots/${process.env.PFX||'s'}${i}.${dpr>1?'png':'jpg'}`});console.log(u,p.url());}
await b.close();})();
