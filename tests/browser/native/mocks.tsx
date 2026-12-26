// Exercise the actual App component; WebView and HealthKit themselves are mocks.
import React,{forwardRef,useEffect,useImperativeHandle,useRef,useState} from 'react';
import {View} from './native-web';
import {HealthUnavailable} from '../../../mobile/src/health-read';
const w=window as any;
w.writes=[];w.scripts=[];w.collects=0;w.navigations=[];w.refreshes=[];w.registered=[];w.tasks={};w.healthWatchers=[];
// ?locked=1: the keychain is unreadable (iOS background launch on a locked phone) until unlock().
w.lockedSecure=location.search.includes('locked');w.unlock=()=>{w.lockedSecure=false;};
const data:Record<string,string>=sessionStorage.getItem('secure')?JSON.parse(sessionStorage.getItem('secure')!):location.search.includes('unpaired')?{}:{'paceforge.phone.v1':JSON.stringify({token:'fixture',user_id:1,name:'Athlete'}),'paceforge.phone.v1.auto':'true'};
const locked=()=>{if(w.lockedSecure)throw Error("Calling the 'getValueWithKeyAsync' function has failed\n→ Caused by: User interaction is not allowed.");};
export const AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY=1;
export const getItem=(k:string)=>{locked();return data[k]||null;};
export const getItemAsync=async(k:string)=>{locked();return data[k]||null;};
export const setItemAsync=async(k:string,v:string)=>{locked();if(w.failSecure)throw Error('secure failure');data[k]=v;sessionStorage.setItem('secure',JSON.stringify(data))};
export const deleteItemAsync=async(k:string)=>{locked();delete data[k];sessionStorage.setItem('secure',JSON.stringify(data))};
export const Paths={document:'file:///documents'};
export class File {
 uri:string;
 constructor(...parts:any[]){this.uri=parts.map(p=>typeof p==='string'?p:p.uri).join('/');}
 get exists(){return sessionStorage.getItem(this.uri)!==null;}
 get size(){return (sessionStorage.getItem(this.uri)||'').length;}
 async text(){return sessionStorage.getItem(this.uri)||'';}
 textSync(){return sessionStorage.getItem(this.uri)||'';}
 write(value:string){if(w.failDisk)throw Error('disk full');sessionStorage.setItem(this.uri,value);}
 delete(){sessionStorage.removeItem(this.uri);}
}
export const nativeApplicationVersion="1.1.0",nativeBuildVersion="99";
export const getRandomBytes=(n:number)=>crypto.getRandomValues(new Uint8Array(n));
export const CryptoDigestAlgorithm={SHA256:'SHA256'};
export const digestStringAsync=async()=> 'a'.repeat(64);
export const openAuthSessionAsync=async(url:string)=>{w.authSessions=[...(w.authSessions||[]),url];return w.authResult||{type:'cancel'};};export const authorize=async()=>{};export const authorizationNeeded=async()=>false;
// Android without Health Connect (w.healthMissing, the app's sentence)
export const missing=async()=>w.healthMissing||'';
// Background sync: task registration and HealthKit change subscriptions are recorded.
export const BackgroundTaskStatus={Restricted:1,Available:2};export const BackgroundTaskResult={Success:1,Failed:2};
export const defineTask=(name:string,run:any)=>{w.tasks[name]=run;};
export const getStatusAsync=async()=>BackgroundTaskStatus.Available;
export const registerTaskAsync=async(name:string,options:any)=>{w.registered.push(['register',name,options.minimumInterval]);};
export const unregisterTaskAsync=async(name:string)=>{w.registered.push(['unregister',name]);};
export const backgroundTypes=['HKQuantityTypeIdentifierBodyMass'];
export const protectedDataAvailable=async()=>!w.lockedSecure;
export const hasBackgroundAccess=async()=>true;
export const enableHealthBackground=async()=>{w.registered.push(['healthkit']);};
export const disableHealthBackground=async()=>{w.registered.push(['healthkit off']);};
export const watchHealthChanges=(change:()=>void)=>{w.healthWatchers.push(change);w.healthChange=()=>w.healthWatchers.at(-1)();return()=>{};};
export const changedMetrics=async(tokens:any)=>({daysBack:3,tokens});
export const collect=async()=>{w.collects++;if(w.healthMissing)throw new HealthUnavailable(w.healthMissing);if(w.holdHealth)await new Promise(resolve=>{w.releaseHealth=resolve});// a weighing of yesterday: the engine keeps its digests 60 days back (background-engine HASH_DAYS), a fixed date
// would fall out of that window as the calendar moves on
const day=new Date(Date.now()-86400000).toISOString().slice(0,10);
return{days:w.emptyHealth?[]:[{date:day,metric:'weight',value:64,unit:'kg',sources:['Fixture'],measured_at:`${day}T08:00:00Z`}],complete:true,notices:[]}};
export const collectSleep=async()=>({nights:[],notices:w.partialHealth?['Lecture du sommeil interrompue.']:[],complete:!w.partialHealth});
w.problems=[];
w.fetch=async(url:string,options?:any)=>{if(url.endsWith('/api/problems')){w.problems.push(JSON.parse(options.body));return{ok:true,status:204};}w.writes.push(url);if(w.failUpload)throw Error('Envoi de test interrompu');if(w.failStatus)return{ok:false,status:w.failStatus,headers:{get:()=>null},json:async()=>(w.failBody||{})};return{ok:true,json:async()=>url.endsWith('/exchange')?{token:'fixture',user_id:1,name:'Athlete'}:url.endsWith('/token')?{token:'r'.repeat(64),user_id:1}:{received:w.emptyHealth?0:1,checked_at:new Date().toISOString(),latest:{weight:{value:64,measured_at:'2026-10-12T08:00:00Z'}}}}};
// expo-calendar (« Mon agenda » › « Calendrier de l’iPhone »): w.calendarAccess 'granted' | 'denied' | 'undetermined'
// (asked: w.calendarAnswer), w.phoneEvents the phone's events — with titles and places the app must never send.
w.calendarAccess='undetermined';w.calendarAnswer='granted';w.calendarAsks=0;w.phoneEvents=[];
const permission=()=>({status:w.calendarAccess,granted:w.calendarAccess==='granted',canAskAgain:w.calendarAccess==='undetermined',expires:'never'});
export const getCalendarPermissions=async()=>permission();
export const requestCalendarPermissions=async()=>{w.calendarAsks++;w.calendarAccess=w.calendarAnswer;return permission();};
export const EntityTypes={EVENT:'event',REMINDER:'reminder'};
export const AttendeeStatus={DECLINED:'declined',ACCEPTED:'accepted'};
export const getCalendars=async()=>[{id:'home',title:'Domicile'},{id:'feed',title:'PaceForge · Coaching'}];
export const listEvents=async(calendars:any[])=>w.phoneEvents.filter((e:any)=>calendars.some(c=>c.id===e.calendarId)).map((e:any)=>({...e,getAttendees:async()=>e.attendees||[]}));
// expo-notifications (the Coaching reminders, src/reminders-native.ts): what was scheduled, in w.reminders
export const SchedulableTriggerInputTypes={DATE:'date'};
export const setNotificationHandler=()=>{};
export const AndroidImportance={HIGH:6};
export const setNotificationChannelAsync=async()=>null;
export const getPermissionsAsync=async()=>({granted:true,canAskAgain:true,status:'granted'});
export const requestPermissionsAsync=getPermissionsAsync;
export const getAllScheduledNotificationsAsync=async()=>(w.reminders||[]).map((r:any)=>({identifier:r.identifier}));
export const cancelScheduledNotificationAsync=async(id:string)=>{w.reminders=(w.reminders||[]).filter((r:any)=>r.identifier!==id);};
export const scheduleNotificationAsync=async(r:any)=>{w.reminders=[...(w.reminders||[]),r];return r.identifier;};
export const getLastNotificationResponseAsync=async()=>null;
export const clearLastNotificationResponseAsync=async()=>{};
export const addNotificationResponseReceivedListener=(f:any)=>{w.tapReminder=(data:any)=>f({notification:{request:{content:{data}}}});return{remove(){}};};
export const getExpoPushTokenAsync=async()=>({type:'expo',data:'ExponentPushToken[harness0000token]'});
// @bacons/apple-targets (the widget, src/widget-native.ts): what was written, in w.widget
export class ExtensionStorage{constructor(public group:string){} set(k:string,v:string){w.widget={...(w.widget||{}),[k]:v};} get(k:string){return (w.widget||{})[k]??null;} remove(k:string){if(w.widget)delete w.widget[k];} static reloadWidget(){w.widgetReloads=(w.widgetReloads||0)+1;} static reloadControls(){}}
// expo-updates (src/updates-native.ts): w.update = a correction waits on the server; w.restarts, the app started again
export const isEnabled=true,isEmergencyLaunch=location.search.includes('refused'),emergencyLaunchReason='fixture',isEmbeddedLaunch=true,createdAt=null;
export const checkForUpdateAsync=async()=>({isAvailable:!!w.update});
export const fetchUpdateAsync=async()=>({isNew:!!w.update});
export const reloadAsync=async()=>{w.restarts=(w.restarts||0)+1;};
export const SafeAreaProvider=({children}:any)=><View style={{flex:1}}>{children}</View>;
export const SafeAreaView=({children,style}:any)=><View style={[style,{flex:1}]}>{children}</View>;
export const StatusBar=()=>null;
export const WebView=forwardRef((props:any,ref:any)=>{
 const current=useRef(props);current.current=props;
 const [actual,setActual]=useState(props.source.uri);
 useImperativeHandle(ref,()=>({injectJavaScript:(s:string)=>{const told=/fetch\('\/api\/problems'.*body: (".*") \}\)/.exec(s);if(told){w.problems.push(JSON.parse(JSON.parse(told[1])));return;}

  w.scripts.push(s);
  if(s.includes("type:'page-account'")) {
   const nonce=JSON.parse(s.match(/nonce:("[^"]+")/)[1]);
   queueMicrotask(()=>w.webMessage({type:'page-account',nonce,user_id:w.actual.includes('/auth/')?null:(w.accountId||1)}));
  }
  if(s.includes("type:'page-shown'")) {
   const nonce=JSON.parse(s.match(/nonce:("[^"]+")/)[1]);
   w.pageShown=()=>w.webMessage({type:'page-shown',nonce});
   if(!w.holdShown)queueMicrotask(()=>w.pageShown());
  }
  if(s.includes('window.paceforgeTabs?.cancel?.()')) w.softEpoch=(w.softEpoch||0)+1;
  if(s.includes("type:'tab-navigation'")) {
   const nonce=JSON.parse(s.match(/nonce:("[^\"]+")/)[1]);
   const target=JSON.parse(s.match(/url:("[^\"]+")/)[1]);
   const epoch=w.softEpoch||0;
   w.finishSoft=()=>{
    if(epoch!==(w.softEpoch||0))return;
    if(!w.softTabs)w.webMessage({type:'tab-navigation',nonce,url:target,status:'fallback'});
    // w.keepAnchor: the same page drawn again where it is, its address keeping the anchor of its last form
    else {if(w.keepAnchor){/* the address stays */}else if(w.pushLoading!==undefined)w.androidPush(target,w.pushLoading);else{w.actual=target;setActual(target);}w.webMessage({type:'tab-navigation',nonce,url:target,status:'ready'});}
   };
   w.softTasks=(w.softTasks||[]).concat([{nonce,target}]);
   if(w.commitSoftBeforeReady&&w.softTabs){
    w.actual=target;setActual(target);
    w.oldHistory=()=>{current.current.onLoadEnd({nativeEvent:{url:target,navigationType:'other'}});current.current.onNavigationStateChange({url:target,loading:false});};
   }
   if(!w.holdSoft)queueMicrotask(()=>w.finishSoft());
  }
  if(s.includes("type:'navigation-ready'")) {
   const nonce=JSON.parse(s.match(/nonce:("[^"]+")/)[1]);
   w.finishLeave=()=>w.webMessage({type:'navigation-ready',nonce,ok:!w.failLeave});
   if(!w.holdLeave)queueMicrotask(()=>w.finishLeave());
  }
  if(s.includes('session-unavailable')) w.nonce=JSON.parse(s.match(/nonce:("[^"]+")/)[1]);
  if(s.includes('connections-unavailable')) { w.nonce=JSON.parse(s.match(/nonce:("[^"]+")/)[1]); w.connectionNonce=w.nonce; }
  if(s.includes('window.paceforgeRefresh')){
   w.refreshes.push(s.includes('refresh(true)'));
   w.webMessage({type:'refresh-state',active:true});
   w.finishRefresh=()=>w.webMessage({type:'refresh-state',active:false});
   if(!w.holdCloud)queueMicrotask(()=>w.finishRefresh());
  }
 },stopLoading(){},reload(){w.reloads=(w.reloads||0)+1}}),[]);
 function commit(url:string){w.frameURL=url;w.actual=url;setActual(url);current.current.onNavigationStateChange({url,loading:false});current.current.onLoadEnd({nativeEvent:{url}});}
 useEffect(()=>{
  const url=props.source.uri;w.navigations.push(url);
  current.current.onLoadStart?.({nativeEvent:{url}});
  current.current.onNavigationStateChange({url,loading:true});
  w.finishNavigation=()=>commit(url);
  if(!w.holdNavigation)commit(url);
 },[props.source.uri]);
 w.actual=actual;w.source=props.source.uri;w.pullEnabled=props.pullToRefreshEnabled;
 // ?android=1: the sender of a message is the site alone (RNCWebView.java, onPostMessage's sourceOrigin), never its page.
 const sender=(url:string)=>location.search.includes('android')?new URL(url).origin:url;
 w.webMessage=(data:any)=>current.current.onMessage({nativeEvent:{url:sender(w.staleFrame?w.frameURL:w.actual),data:JSON.stringify({page_url:w.actual,...data})}});
 // The document that answers is the one committed (w.actual, set with the navigation events), not this render's
 // state: a reply sent between a commit and the next render was read against the previous document and ignored.
 w.reply=(overrides:any={})=>{const actual=w.actual,url=new URL(actual),inline=!url.pathname.startsWith('/mobile/');return current.current.onMessage({nativeEvent:{url:sender(w.staleFrame?w.frameURL:actual),data:JSON.stringify({type:'session',...(inline?{page_url:actual}:{}),nonce:inline?w.nonce:url.searchParams.get('nonce'),transport:inline?'inline':undefined,user_id:1,...overrides})}})};
 w.navigate=(url:string)=>commit(url);
 w.softWebNavigate=(url:string)=>{w.actual=url;setActual(url);w.oldHistory=()=>{current.current.onLoadEnd({nativeEvent:{url,navigationType:'other'}});current.current.onNavigationStateChange({url,loading:false});};};
 // A page that took another's place in the document, as react-native-webview tells it on Android (doUpdateVisitedHistory)
 // (loading: the WebView's progress is not at 100, whatever began it; no end follows)
 w.androidPush=(url:string,loading=false)=>{w.actual=url;setActual(url);current.current.onLoadStart?.({nativeEvent:{url,loading}});current.current.onNavigationStateChange({url,loading});};
 w.fullNavigate=(url:string)=>{if(current.current.onShouldStartLoadWithRequest({url,navigationType:'other',isTopFrame:true})===false)return;current.current.onLoadStart?.({nativeEvent:{url}});commit(url);};
 // As react-native-webview 13.16.1 (WebViewShared.tsx): a URL whose origin is outside originWhitelist never reaches
 // the app's handler and is not loaded (the library asks the system about it itself; recorded in `unlisted`).
 const listed=(url:string)=>{const origin=(/^[A-Za-z][A-Za-z0-9+\-.]+:(\/\/)?[^/]*/.exec(url)||[''])[0];
  return ['about:blank',...(current.current.originWhitelist||[])].some((x:string)=>new RegExp('^'+x.replace(/[|\\{}()[\]^$+*?.]/g,'\\$&').replace(/-/g,'\\x2d').replace(/\\\*/g,'.*')).test(origin));};
 // A document load as the WebView reports it: its start and its end are two events, each followed by a render.
 w.loadDocument=(url:string)=>new Promise<void>(resolve=>{if(current.current.onShouldStartLoadWithRequest({url,navigationType:'click',isTopFrame:true})===false)return resolve();current.current.onLoadStart?.({nativeEvent:{url}});setTimeout(()=>{commit(url);resolve();},30);});
 // the iPhone says a document's load begun with « loading » false (the page itself went there: a slow change in place)
 w.iphoneDocument=(url:string)=>{if(current.current.onShouldStartLoadWithRequest({url,navigationType:'other',isTopFrame:true})===false)return;current.current.onLoadStart?.({nativeEvent:{url,loading:false}});current.current.onNavigationStateChange({url,loading:true});commit(url);};
 w.followLink=(url:string)=>{if(!listed(url)){w.unlisted=[...(w.unlisted||[]),url];return false;}return current.current.onShouldStartLoadWithRequest({url,navigationType:'click',isTopFrame:true});};
 w.pull=()=>current.current.onShouldStartLoadWithRequest({url:w.actual,navigationType:'reload',isTopFrame:true});
 // A document asked from the site (or asked again), and what the proxy answers in its place (code), as both phones say it
 w.answered=(url:string,code=200)=>{current.current.onLoadStart?.({nativeEvent:{url}});current.current.onNavigationStateChange({url,loading:true});if(code>=400)current.current.onHttpError({nativeEvent:{url,statusCode:code}});commit(url);};
 w.terminate=()=>current.current.onContentProcessDidTerminate();
 w.pageFail=()=>{current.current.onError({nativeEvent:{url:actual,code:-1009,description:'Offline'}});current.current.onLoadEnd({nativeEvent:{url:actual}});};
 return <View testID="mock-webview" style={[props.style,{backgroundColor:'#fff'}]}><span id="document-text">{actual.includes('/mobile/session')?'Compte vérifié':actual.includes('/auth')?'Connexion au compte':'Tableau de bord Santé'}</span></View>;
});
