// How the website signs in with Google (system design 4.1.7, C.2): by a full-page redirect on a phone and when the browser
// blocks the popup, and by popup otherwise.

/** The calls of the Firebase SDK, each with Google's provider. */
export interface GoogleCalls<User> {
  popup(): Promise<{ user: User }>;
  /** Never settles once the page leaves. */
  redirect(): Promise<never>;
}

/**
 * A phone: an iPhone, an iPod, or Android that says Mobile. A tablet is not one: an iPad's Safari calls itself a Mac, and
 * an Android tablet doesn't say Mobile.
 */
export const isPhone = (userAgent: string): boolean => /iPhone|iPod/.test(userAgent) || (/Android/.test(userAgent) && /Mobile/.test(userAgent));

/** The popup is the first thing asked for: a browser blocks one that the tap itself didn't open. */
export function googleSignIn<User>(calls: GoogleCalls<User>, phone: boolean): (beforeLeave: () => void) => Promise<User> {
  const redirect = (beforeLeave: () => void) => {
    beforeLeave();
    return calls.redirect();
  };
  return async (beforeLeave) => {
    if (phone) return redirect(beforeLeave);
    try {
      return (await calls.popup()).user;
    } catch (e) {
      if ((e as { code?: unknown } | null)?.code !== 'auth/popup-blocked') throw e;
      return redirect(beforeLeave);
    }
  };
}

/**
 * Back from Google's page, the browser can bring the page from its cache as it was left, with the button that started the
 * sign-in still busy: a page that left is loaded again, and then ends the sign-in as one that was cancelled.
 */
export function reloadOnReturn(flow: { readonly away: boolean }, reload: () => void = () => location.reload()): void {
  addEventListener('pageshow', (e) => {
    if (e.persisted && flow.away) reload();
  });
}
