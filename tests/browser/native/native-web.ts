export * from 'react-native-web';
// ?os=android: the app's Android side
const os=new URLSearchParams(location.search).get('os')||'ios';
export const Platform = { OS:os, select:(v:any)=>v[os]??v.default };
// ?state=background starts like an iOS background launch (HealthKit, periodic task): no screen shown.
// ?missed=1: the app became active while it was starting, before any listener (no change event).
const params=new URLSearchParams(location.search),appListeners=new Set<(state:string)=>void>();
export const AppState = { currentState:params.get('state')||'active',
 addEventListener:(_:string,cb:any)=>{if(params.has('missed'))AppState.currentState='active';appListeners.add(cb);return{remove(){appListeners.delete(cb)}}} };
const change=(state:string)=>{AppState.currentState=state;appListeners.forEach(cb=>cb(state));};
(window as any).foreground=()=>change('active');(window as any).background=()=>change('background');
// Links handed to the system are recorded; ?nocalendar=1: no app takes them (openURL rejects).
(window as any).opened=[];
export const Linking = {getInitialURL:async()=>null,addEventListener:(_:string,cb:any)=>{(window as any).appLink=(url:string)=>cb({url});return{remove(){}}},openURL:async(url:string)=>{(window as any).opened.push(url);if(params.has('nocalendar'))throw Error('no handler');},
 openSettings:async()=>{(window as any).opened.push('app-settings:');}};
// The system's share sheet (an event's « Envoyer le lien »): what it was given.
(window as any).shared=[];
export const Share = {share:async(content:any)=>{(window as any).shared.push(content);return{action:'sharedAction'};}};
