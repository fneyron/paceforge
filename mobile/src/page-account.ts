import { ORIGIN, trusted } from './api';

// Who is signed in on the page the WebView shows: each page of the site carries its account
// (data-account). Settings compares it with the account the server answers for, so that a page of
// another account (a sign-in elsewhere while Settings covered it) is replaced.
export type AccountRequest = { nonce: string; url: string };

export function accountScript(nonce: string): string {
  return `if (location.origin === ${JSON.stringify(ORIGIN)}) {
    const account = document.querySelector('[data-account]');
    // Public help/privacy pages omit identity even when the session is signed in.
    if (account || ['/', '/auth/login', '/auth/register', '/auth/check-email'].includes(location.pathname)) {
      window.ReactNativeWebView.postMessage(JSON.stringify({type:'page-account',page_url:location.href,nonce:${JSON.stringify(nonce)},user_id:Number(account?.dataset.account)||null}));
    }
  } true;`;
}

/** The account a page reported (`null`: a sign-in page), or `undefined` when the message is not its answer. */
export function readAccount(request: AccountRequest | null, raw: string, url: string): number | null | undefined {
  if (!request || !trusted(url) || url !== request.url || raw.length > 4000) return undefined;
  try {
    const data = JSON.parse(raw);
    if (data?.nonce !== request.nonce || data.type !== 'page-account') return undefined;
    const uid = data.user_id;
    return uid === null || (typeof uid === 'number' && Number.isSafeInteger(uid) && uid > 0) ? uid : undefined;
  } catch { return undefined; }
}
