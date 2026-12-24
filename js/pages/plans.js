/* Agro AI Plans page (File 22). Shows plans, the farmer's own plan and credits (always from the server), and sells
   through Cashfree Redirect Checkout on the website. The server decides every price and limit. Nothing here is proof of payment. */
(function () {
  'use strict';
  var ROOT_ID = 'plansRoot';
  var CACHE_KEY = 'agro_plans_last_known';
  var isNative = Boolean((window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform()) ||
    window.location.protocol === 'capacitor:');
  // In-app Buy is OFF until the owner decides (see PLAY_BILLING_FINDINGS.md). No website payment link is shown inside the app.
  var IN_APP_BUY_ENABLED = false;
  var canBuy = !isNative || IN_APP_BUY_ENABLED;

  var T = {
    en: {
      title: 'Plans', tagline: 'One account. Everywhere.', shared: 'Your plan and your limits are shared between the website and the app.',
      free: 'Free', current: 'Your plan', perMonth: '/ 30 days', buy: 'Buy', renew: 'Renew', upgrade: 'Upgrade', switchTo: 'Switch at renewal',
      diagLeft: 'Diagnoses left today', gptLeft: 'AgroGPT questions left today', fullAccess: 'Full access', resets: 'Resets at midnight India time',
      validTill: 'Valid till', signIn: 'Sign in to see your plan and buy.', signInBtn: 'Sign in', loading: 'Loading plans…',
      none: 'No paid plans are on sale right now.', diag: 'AI leaf diagnoses per day', gpt: 'AgroGPT questions per day', gptFull: 'AgroGPT full access',
      terms: 'Prepaid for 30 days. No automatic charge. You can cancel renewal any time and the plan runs to its end date.',
      refund: 'Refund policy', termsLink: 'Terms', advisory: 'AI results are advisory. Confirm with your local agriculture officer before treating.',
      credit: 'Credit for unused days', toPay: 'You pay', cancel: 'Stop renewal', cancelled: 'Renewal is off. Your plan keeps working until the end date.',
      appNote: 'Manage your plan here. Your credits are the same on the website and the app.', checking: 'Checking your payment…',
      paid: 'Payment confirmed. Your plan is active.', notYet: 'We have not received the payment yet. If money was deducted, it will be added automatically; check again in a few minutes.',
      retry: 'Try again', err: 'Something went wrong. Please try again.', sandbox: 'TEST MODE: no real money is taken.', lastKnown: 'Showing your last known plan (offline).',
      renewRemind: 'Your plan ends soon. Renew before it ends to keep your credits.', confirm: 'Continue to pay',
      h1: 'Choose the right plan for your farm', startFree: 'Start free', choose: 'Choose plan', popular: 'Most popular', yourPlan: 'Your plan',
      compare: 'Compare plans', feature: 'Feature', limited: 'Limited', perDay: 'per day', perDayShort: '/ day',
      faqT: 'Questions', q1: 'What happens when the limit is reached?', a1: 'You can use that feature again after midnight India time, when your daily count resets.',
      q2: 'Can I cancel?', a2: 'Yes. Stop renewal any time. Your plan keeps working until its end date. There is no automatic charge.',
      q3: 'How do I get a refund?', a3: 'The refund policy is being finalised. Until it is published, please contact support and we will look at your case.',
      q4: 'Does it work in the app?', a4: 'Yes. One account, one plan, and the same limits on the website and in the app.',
      q5: 'Is GST included?', a5: 'Prices shown are plus GST. The GST amount is shown before you pay.',
      secure: 'Secure payment by Cashfree', methods: 'Payment methods are shown on the secure Cashfree page.', contact: 'Contact us',
      sumT: 'Your order', sumPlan: 'Plan', sumPrice: 'Price', sumPeriod: 'Period', sumGst: 'Prices are plus GST. GST is shown on the payment page.',
      sumGet: 'What you get', sumRenew: 'Prepaid for 30 days. It does not renew by itself.', pay: 'Pay securely', back: 'Back',
      okT: 'Payment confirmed', okValid: 'Valid until', okGo: 'Go to Diagnose', pendT: 'We are confirming your payment',
      pendB: 'This can take a few minutes. Do not pay again. Your plan will start automatically.', failT: 'Payment did not go through',
      failB: 'This payment did not go through. If money left your account, do not pay again: contact support with the transaction ID.', checkAgain: 'Check again', histT: 'Payment history',
      histNone: 'No payments yet.', statusPaid: 'Paid', statusRefunded: 'Refunded', statusFailed: 'Failed', statusOther: 'Pending', soon: 'Plans coming soon',
      soonB: 'Paid plans are not on sale yet. Free access works as usual.', loadErr: 'Could not load plans.', renewBtn: 'Renew', upgradeBtn: 'Upgrade'
    },
    kn: {
      title: 'ಯೋಜನೆಗಳು', tagline: 'ಒಂದು ಖಾತೆ. ಎಲ್ಲೆಡೆ.', shared: 'ನಿಮ್ಮ ಯೋಜನೆ ಮತ್ತು ಮಿತಿಗಳು ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಆ್ಯಪ್‌ನಲ್ಲಿ ಒಂದೇ ಆಗಿರುತ್ತವೆ.',
      free: 'ಉಚಿತ', current: 'ನಿಮ್ಮ ಯೋಜನೆ', perMonth: '/ 30 ದಿನ', buy: 'ಖರೀದಿಸಿ', renew: 'ನವೀಕರಿಸಿ', upgrade: 'ಅಪ್‌ಗ್ರೇಡ್', switchTo: 'ನವೀಕರಣದಲ್ಲಿ ಬದಲಿಸಿ',
      diagLeft: 'ಇಂದು ಉಳಿದ ರೋಗ ಪತ್ತೆಗಳು', gptLeft: 'ಇಂದು ಉಳಿದ AgroGPT ಪ್ರಶ್ನೆಗಳು', fullAccess: 'ಪೂರ್ಣ ಪ್ರವೇಶ', resets: 'ಭಾರತೀಯ ಸಮಯ ಮಧ್ಯರಾತ್ರಿ ರೀಸೆಟ್',
      validTill: 'ಮಾನ್ಯತೆ', signIn: 'ನಿಮ್ಮ ಯೋಜನೆ ನೋಡಲು ಮತ್ತು ಖರೀದಿಸಲು ಸೈನ್ ಇನ್ ಮಾಡಿ.', signInBtn: 'ಸೈನ್ ಇನ್', loading: 'ಯೋಜನೆಗಳನ್ನು ಲೋಡ್ ಮಾಡಲಾಗುತ್ತಿದೆ…',
      none: 'ಈಗ ಯಾವುದೇ ಪಾವತಿ ಯೋಜನೆ ಲಭ್ಯವಿಲ್ಲ.', diag: 'ಪ್ರತಿದಿನ AI ಎಲೆ ರೋಗ ಪತ್ತೆ', gpt: 'ಪ್ರತಿದಿನ AgroGPT ಪ್ರಶ್ನೆಗಳು', gptFull: 'AgroGPT ಪೂರ್ಣ ಪ್ರವೇಶ',
      terms: '30 ದಿನಗಳಿಗೆ ಮುಂಗಡ ಪಾವತಿ. ಸ್ವಯಂಚಾಲಿತ ಕಡಿತ ಇಲ್ಲ. ನವೀಕರಣವನ್ನು ಯಾವಾಗ ಬೇಕಾದರೂ ನಿಲ್ಲಿಸಬಹುದು; ಯೋಜನೆ ಅಂತ್ಯ ದಿನಾಂಕದವರೆಗೆ ನಡೆಯುತ್ತದೆ.',
      refund: 'ಹಣ ಮರುಪಾವತಿ ನೀತಿ', termsLink: 'ನಿಯಮಗಳು', advisory: 'AI ಫಲಿತಾಂಶಗಳು ಸಲಹೆ ಮಾತ್ರ. ಚಿಕಿತ್ಸೆಗೆ ಮೊದಲು ಸ್ಥಳೀಯ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.',
      credit: 'ಬಳಕೆಯಾಗದ ದಿನಗಳ ಕ್ರೆಡಿಟ್', toPay: 'ನೀವು ಪಾವತಿಸಬೇಕಾದದ್ದು', cancel: 'ನವೀಕರಣ ನಿಲ್ಲಿಸಿ', cancelled: 'ನವೀಕರಣ ಆಫ್ ಆಗಿದೆ. ಅಂತ್ಯ ದಿನಾಂಕದವರೆಗೆ ನಿಮ್ಮ ಯೋಜನೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ.',
      appNote: 'ಇಲ್ಲಿ ನಿಮ್ಮ ಯೋಜನೆಯನ್ನು ನೋಡಿ. ನಿಮ್ಮ ಕ್ರೆಡಿಟ್‌ಗಳು ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಆ್ಯಪ್‌ನಲ್ಲಿ ಒಂದೇ.', checking: 'ನಿಮ್ಮ ಪಾವತಿಯನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…',
      paid: 'ಪಾವತಿ ದೃಢವಾಗಿದೆ. ನಿಮ್ಮ ಯೋಜನೆ ಸಕ್ರಿಯವಾಗಿದೆ.', notYet: 'ಇನ್ನೂ ಪಾವತಿ ಬಂದಿಲ್ಲ. ಹಣ ಕಡಿತವಾಗಿದ್ದರೆ ತಾನಾಗಿ ಸೇರುತ್ತದೆ; ಕೆಲವು ನಿಮಿಷಗಳ ನಂತರ ಪುನಃ ನೋಡಿ.',
      retry: 'ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ', err: 'ಏನೋ ತಪ್ಪಾಗಿದೆ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.', sandbox: 'ಪರೀಕ್ಷಾ ಮೋಡ್: ನಿಜವಾದ ಹಣ ಕಡಿತವಾಗುವುದಿಲ್ಲ.', lastKnown: 'ನಿಮ್ಮ ಕೊನೆಯ ತಿಳಿದ ಯೋಜನೆಯನ್ನು ತೋರಿಸಲಾಗುತ್ತಿದೆ (ಆಫ್‌ಲೈನ್).',
      renewRemind: 'ನಿಮ್ಮ ಯೋಜನೆ ಶೀಘ್ರದಲ್ಲೇ ಮುಗಿಯುತ್ತದೆ. ಕ್ರೆಡಿಟ್ ಉಳಿಸಲು ಮುಗಿಯುವ ಮೊದಲು ನವೀಕರಿಸಿ.', confirm: 'ಪಾವತಿಗೆ ಮುಂದುವರಿಯಿರಿ',
      /* DRAFT Kannada below: needs native review */
      h1: 'ನಿಮ್ಮ ಕೃಷಿಗೆ ಸರಿಯಾದ ಯೋಜನೆ ಆರಿಸಿ', startFree: 'ಉಚಿತವಾಗಿ ಪ್ರಾರಂಭಿಸಿ', choose: 'ಯೋಜನೆ ಆರಿಸಿ', popular: 'ಹೆಚ್ಚು ಆಯ್ಕೆಯಾದದ್ದು', yourPlan: 'ನಿಮ್ಮ ಯೋಜನೆ',
      compare: 'ಯೋಜನೆಗಳ ಹೋಲಿಕೆ', feature: 'ಸೌಲಭ್ಯ', limited: 'ಮಿತಿ ಇದೆ', perDay: 'ಪ್ರತಿದಿನ', perDayShort: '/ ದಿನ',
      faqT: 'ಪ್ರಶ್ನೆಗಳು', q1: 'ಮಿತಿ ಮುಗಿದರೆ ಏನಾಗುತ್ತದೆ?', a1: 'ಭಾರತೀಯ ಸಮಯ ಮಧ್ಯರಾತ್ರಿಯ ನಂತರ ದೈನಂದಿನ ಎಣಿಕೆ ಮರುಹೊಂದುತ್ತದೆ; ಆಗ ಮತ್ತೆ ಬಳಸಬಹುದು.',
      q2: 'ರದ್ದು ಮಾಡಬಹುದೇ?', a2: 'ಹೌದು. ಯಾವಾಗ ಬೇಕಾದರೂ ನವೀಕರಣ ನಿಲ್ಲಿಸಿ. ಯೋಜನೆ ಅಂತಿಮ ದಿನಾಂಕದವರೆಗೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ. ಸ್ವಯಂಚಾಲಿತ ಕಡಿತ ಇಲ್ಲ.',
      q3: 'ಹಣ ಮರುಪಾವತಿ ಹೇಗೆ?', a3: 'ಮರುಪಾವತಿ ನೀತಿಯನ್ನು ಅಂತಿಮಗೊಳಿಸಲಾಗುತ್ತಿದೆ. ಪ್ರಕಟವಾಗುವವರೆಗೆ ದಯವಿಟ್ಟು ಸಹಾಯವನ್ನು ಸಂಪರ್ಕಿಸಿ.',
      q4: 'ಆ್ಯಪ್‌ನಲ್ಲಿ ಕೆಲಸ ಮಾಡುತ್ತದೆಯೇ?', a4: 'ಹೌದು. ಒಂದು ಖಾತೆ, ಒಂದು ಯೋಜನೆ; ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಆ್ಯಪ್‌ನಲ್ಲಿ ಮಿತಿಗಳು ಒಂದೇ.',
      q5: 'GST ಸೇರಿದೆಯೇ?', a5: 'ತೋರಿಸಿರುವ ಬೆಲೆಗಳಿಗೆ GST ಹೆಚ್ಚುವರಿ. ಪಾವತಿಸುವ ಮೊದಲು GST ಮೊತ್ತ ತೋರಿಸಲಾಗುತ್ತದೆ.',
      secure: 'Cashfree ಮೂಲಕ ಸುರಕ್ಷಿತ ಪಾವತಿ', methods: 'ಪಾವತಿ ವಿಧಾನಗಳು ಸುರಕ್ಷಿತ Cashfree ಪುಟದಲ್ಲಿ ಕಾಣಿಸುತ್ತವೆ.', contact: 'ಸಂಪರ್ಕಿಸಿ',
      sumT: 'ನಿಮ್ಮ ಆರ್ಡರ್', sumPlan: 'ಯೋಜನೆ', sumPrice: 'ಬೆಲೆ', sumPeriod: 'ಅವಧಿ', sumGst: 'ಬೆಲೆಗಳಿಗೆ GST ಹೆಚ್ಚುವರಿ. GST ಪಾವತಿ ಪುಟದಲ್ಲಿ ತೋರಿಸಲಾಗುತ್ತದೆ.',
      sumGet: 'ನಿಮಗೆ ಸಿಗುವುದು', sumRenew: '30 ದಿನಗಳಿಗೆ ಮುಂಗಡ ಪಾವತಿ. ತಾನಾಗಿ ನವೀಕರಣವಾಗುವುದಿಲ್ಲ.', pay: 'ಸುರಕ್ಷಿತವಾಗಿ ಪಾವತಿಸಿ', back: 'ಹಿಂದೆ',
      okT: 'ಪಾವತಿ ದೃಢವಾಗಿದೆ', okValid: 'ಮಾನ್ಯತೆ', okGo: 'ರೋಗ ಪತ್ತೆಗೆ ಹೋಗಿ', pendT: 'ನಿಮ್ಮ ಪಾವತಿಯನ್ನು ದೃಢಪಡಿಸುತ್ತಿದ್ದೇವೆ',
      pendB: 'ಇದಕ್ಕೆ ಕೆಲವು ನಿಮಿಷ ಬೇಕಾಗಬಹುದು. ಮತ್ತೆ ಪಾವತಿಸಬೇಡಿ. ನಿಮ್ಮ ಯೋಜನೆ ತಾನಾಗಿ ಪ್ರಾರಂಭವಾಗುತ್ತದೆ.', failT: 'ಪಾವತಿ ಆಗಲಿಲ್ಲ',
      failB: 'ಈ ಪಾವತಿ ಪೂರ್ಣವಾಗಿಲ್ಲ. ನಿಮ್ಮ ಖಾತೆಯಿಂದ ಹಣ ಕಡಿತವಾಗಿದ್ದರೆ ಮತ್ತೆ ಪಾವತಿಸಬೇಡಿ: ವಹಿವಾಟು ಐಡಿಯೊಂದಿಗೆ ಬೆಂಬಲವನ್ನು ಸಂಪರ್ಕಿಸಿ.', checkAgain: 'ಮತ್ತೆ ಪರಿಶೀಲಿಸಿ', histT: 'ಪಾವತಿ ಇತಿಹಾಸ',
      histNone: 'ಇನ್ನೂ ಪಾವತಿಗಳಿಲ್ಲ.', statusPaid: 'ಪಾವತಿಯಾಗಿದೆ', statusRefunded: 'ಮರುಪಾವತಿಯಾಗಿದೆ', statusFailed: 'ವಿಫಲ', statusOther: 'ಬಾಕಿ', soon: 'ಯೋಜನೆಗಳು ಶೀಘ್ರದಲ್ಲೇ',
      soonB: 'ಪಾವತಿ ಯೋಜನೆಗಳು ಇನ್ನೂ ಮಾರಾಟಕ್ಕಿಲ್ಲ. ಉಚಿತ ಬಳಕೆ ಎಂದಿನಂತೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ.', loadErr: 'ಯೋಜನೆಗಳನ್ನು ಲೋಡ್ ಮಾಡಲಾಗಲಿಲ್ಲ.', renewBtn: 'ನವೀಕರಿಸಿ', upgradeBtn: 'ಅಪ್‌ಗ್ರೇಡ್'
    }
  };
  function lang() { try { return (localStorage.getItem('agroAiLang') || 'en') === 'kn' ? 'kn' : 'en'; } catch (_) { return 'en'; } }
  function t(k) { return (T[lang()] || T.en)[k] || T.en[k] || k; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); }
  function rupees(minor) { return '₹' + (Number(minor || 0) / 100).toLocaleString('en-IN', { maximumFractionDigits: 2 }); }
  function dateStr(iso) { try { return new Date(iso).toLocaleDateString(lang() === 'kn' ? 'kn-IN' : 'en-IN', { day: 'numeric', month: 'short', year: 'numeric' }); } catch (_) { return ''; } }

  // The page used to send the first token it found in storage, which could be an old driver-app or legacy token.
  // That produced "Session expired" at Buy. Now it collects every candidate and sends the first one that has not expired.
  function jwtValid(tok) {
    try {
      var p = JSON.parse(atob(tok.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
      return !p.exp || p.exp * 1000 > Date.now() + 30000;
    } catch (_) { return Boolean(tok); }
  }
  async function tokenCandidates(forceRefresh) {
    var list = [];
    try { if (typeof session !== 'undefined' && session && session.token) list.push(session.token); } catch (_) {}
    try {
      var c = window.supabaseClient;
      if (c && c.auth) {
        if (forceRefresh && c.auth.refreshSession) { try { await c.auth.refreshSession(); } catch (_) {} }
        if (c.auth.getSession) { var r = await c.auth.getSession(); if (r && r.data && r.data.session) list.push(r.data.session.access_token); }
      }
    } catch (_) {}
    try { var s = JSON.parse(localStorage.getItem('agroAiSession') || 'null'); if (s && s.token) list.push(s.token); } catch (_) {}
    ['agroToken', 'agro_access_token', 'sb-access-token'].forEach(function (k) { try { var v = localStorage.getItem(k); if (v) list.push(v); } catch (_) {} });
    return list.filter(Boolean);
  }
  // The site's own signed-in state (same flag the rest of the site uses). Guests are not signed in for buying.
  function appSignedIn() {
    try { return typeof session !== 'undefined' && Boolean(session && session.signedIn && !session.isGuest); } catch (_) { return false; }
  }
  async function token(forceRefresh) {
    var list = await tokenCandidates(forceRefresh);
    for (var i = 0; i < list.length; i++) { if (jwtValid(list[i])) return list[i]; }
    // Signed in but every saved token looks expired: still send the best one. The server answers 401, the site refreshes the
    // login behind the scenes, and api() retries. Only if that fails is the farmer sent to sign in.
    return appSignedIn() && list.length ? list[0] : '';
  }
  async function isSignedIn() {
    if (appSignedIn()) return true;
    try { if (typeof session !== 'undefined' && session && session.isGuest) return false; } catch (_) {}
    return Boolean(await token());
  }
  async function api(path, opts, retried) {
    opts = opts || {};
    var tok = await token(Boolean(retried));
    var headers = Object.assign({ 'Content-Type': 'application/json' }, tok ? { Authorization: 'Bearer ' + tok } : {});
    var res = await fetch('/api' + path, Object.assign({ cache: 'no-store' }, opts, { headers: headers }));
    var body = await res.json().catch(function () { return {}; });
    if (res.status === 401 && !retried) return api(path, opts, true);  // one retry with a refreshed token
    if (!res.ok) {
      var d = (body.detail && body.detail.error) || { message: t('err') };
      d.status = res.status;
      // Still expired after the retry: the farmer must sign in again. Use the site's own sign-in flow instead of a dead end.
      if (res.status === 401 && typeof window.handleSessionExpired === 'function') { try { window.handleSessionExpired(); } catch (_) {} }
      throw d;
    }
    return body;
  }
  function root() { return document.getElementById(ROOT_ID); }
  function setHtml(h) { var r = root(); if (r) r.innerHTML = h; }

  var CSS_ID = 'plansCss';
  function ensureCss() {
    if (document.getElementById(CSS_ID)) return;
    var st = document.createElement('style'); st.id = CSS_ID;
    st.textContent = '.pl-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:12px;margin:12px 0}' +
      '.pl-card{position:relative;padding:14px;border:1.5px solid #E5DFD3;border-radius:16px;background:#fff;display:flex;flex-direction:column;gap:8px;overflow-wrap:anywhere}' +
      '.pl-card.pop{border-color:#1F4D2B;box-shadow:0 4px 14px rgba(31,77,43,.14)}.pl-card.cur{border-color:#1F4D2B;border-style:dashed}' +
      '.pl-badge{align-self:flex-start;background:#1F4D2B;color:#fff;font-size:12px;font-weight:700;padding:3px 10px;border-radius:99px}' +
      '.pl-price{font-size:22px;font-weight:800;color:#1F4D2B}.pl-ul{list-style:none;margin:0;padding:0;font-size:14px;line-height:1.45}' +
      '.pl-ul li{padding:3px 0 3px 22px;position:relative}.pl-ul li:before{content:"\\2713";position:absolute;left:0;color:#1F4D2B;font-weight:800}' +
      '.pl-btn{min-height:44px;width:100%;border-radius:12px;border:1.5px solid #1F4D2B;background:#1F4D2B;color:#fff;font-weight:700;font-size:15px;cursor:pointer;padding:8px 12px;white-space:normal}' +
      '.pl-btn.alt{background:#fff;color:#1F4D2B}.pl-btn:disabled{opacity:.55;cursor:not-allowed}' +
      '.pl-tbl{width:100%;border-collapse:collapse;font-size:14px}.pl-tbl th,.pl-tbl td{border-bottom:1px solid #E5DFD3;padding:8px 6px;text-align:left;overflow-wrap:anywhere}.pl-tblwrap{overflow-x:auto}' +
      '.pl-faq details{border-bottom:1px solid #E5DFD3;padding:8px 0}.pl-faq summary{cursor:pointer;font-weight:700;min-height:32px}' +
      '.pl-strip{display:flex;flex-wrap:wrap;gap:8px 16px;font-size:13px;color:#1A1A1A;margin:12px 0}.pl-box{border:1.5px solid #E5DFD3;border-radius:16px;background:#fff;padding:14px;margin:12px 0}' +
      '.pl-note{background:#FFF8EC;border:1px solid #E5DFD3;border-radius:12px;padding:10px 12px;font-size:14px;margin:10px 0}';
    document.head.appendChild(st);
  }
  function limitRow(label, value) {
    return '<div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:14px;padding:5px 0;border-bottom:1px solid #E5DFD3"><span>' + esc(label) + '</span><b>' + esc(value) + '</b></div>';
  }
  function nm(v) { return (lang() === 'kn' && v.name_kn) ? v.name_kn : v.name; }
  function ent(v, k) { return v && v.entitlements && v.entitlements[k]; }
  function features(v) {
    var out = [], d = ent(v, 'diagnose_leaf'), g = ent(v, 'kisan_chat');
    if (d && d.enabled) out.push(t('diag') + ': ' + (d.usage_limit == null ? t('fullAccess') : d.usage_limit));
    if (g && g.enabled) out.push(g.usage_limit == null ? t('gptFull') : t('gpt') + ': ' + g.usage_limit);   // the hidden fair-use cap is never advertised
    return out;
  }
  function creditsCard(me) {
    var c = (me && me.credits) || {}; var d = c.diagnose_leaf || {}; var g = c.kisan_chat || {};
    function left(x) { return x.unlimited || x.limit == null ? t('fullAccess') : (x.remaining != null ? x.remaining + ' / ' + x.limit : '-'); }
    var cp = me.current_plan || {};
    return '<div class="pl-box"><div style="font-weight:700;color:#1F4D2B;margin-bottom:6px">' + esc(t('current')) + ': ' + esc((lang() === 'kn' && cp.name_kn) || cp.name || t('free')) + '</div>' +
      (cp.period_end ? '<div style="font-size:13px;margin-bottom:6px">' + esc(t('validTill')) + ' ' + esc(dateStr(cp.period_end)) + '</div>' : '') +
      limitRow(t('diagLeft'), left(d)) + (g.unlimited || g.limit == null ? '' : limitRow(t('gptLeft'), left(g))) +
      '<div style="font-size:12.5px;margin-top:6px">' + esc(t('resets')) + '</div></div>';
  }
  function cardHtml(o) {
    var cls = 'pl-card' + (o.pop ? ' pop' : '') + (o.cur ? ' cur' : '');
    return '<article class="' + cls + '" aria-label="' + esc(o.name) + '">' +
      (o.pop ? '<span class="pl-badge">' + esc(t('popular')) + '</span>' : '') + (o.cur ? '<span class="pl-badge" style="background:#3F7A3F">' + esc(t('yourPlan')) + '</span>' : '') +
      '<h3 class="display" style="margin:0;font-size:20px">' + esc(o.name) + '</h3>' +
      '<div class="pl-price">' + esc(o.price) + ' <span style="font-size:13px;font-weight:600;color:#1A1A1A">' + esc(o.period) + '</span></div>' +
      (o.desc ? '<p style="font-size:14px;margin:0">' + esc(o.desc) + '</p>' : '') +
      '<ul class="pl-ul">' + o.feats.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>' + (o.btn || '') + '</article>';
  }
  function btn(label, attr, alt) { return '<button type="button" class="pl-btn' + (alt ? ' alt' : '') + '" ' + attr + '>' + esc(label) + '</button>'; }

  function comparison(free, vers) {
    var cols = [{ name: lang() === 'kn' ? free.name_kn : free.name, d: free.limits.diagnose_leaf.limit, g: free.limits.kisan_chat.limit, gfull: false }];
    vers.forEach(function (v) { var d = ent(v, 'diagnose_leaf'), g = ent(v, 'kisan_chat'); cols.push({ name: nm(v), d: d && d.enabled ? (d.usage_limit == null ? t('fullAccess') : d.usage_limit) : '-', g: g && g.enabled ? (g.usage_limit == null ? t('fullAccess') : g.usage_limit) : '-', gfull: g && g.usage_limit == null }); });
    var head = '<tr><th scope="col">' + esc(t('feature')) + '</th>' + cols.map(function (c) { return '<th scope="col">' + esc(c.name) + '</th>'; }).join('') + '</tr>';
    var r1 = '<tr><th scope="row">' + esc(t('diag')) + '</th>' + cols.map(function (c) { return '<td>' + esc(c.d) + '</td>'; }).join('') + '</tr>';
    var r2 = '<tr><th scope="row">AgroGPT</th>' + cols.map(function (c) { return '<td>' + esc(c.gfull ? t('fullAccess') : (c.g === '-' ? '-' : t('limited') + ' (' + c.g + ' ' + t('perDayShort') + ')')) + '</td>'; }).join('') + '</tr>';
    return '<h3 class="display" style="font-size:19px;margin:18px 0 6px">' + esc(t('compare')) + '</h3><div class="pl-tblwrap"><table class="pl-tbl">' + head + r1 + r2 + '</table></div>';
  }
  function faq() {
    return '<h3 class="display" style="font-size:19px;margin:18px 0 6px">' + esc(t('faqT')) + '</h3><div class="pl-faq">' +
      [1, 2, 3, 4, 5].map(function (i) { return '<details><summary>' + esc(t('q' + i)) + '</summary><p style="margin:6px 0;font-size:14px">' + esc(t('a' + i)) + '</p></details>'; }).join('') + '</div>';
  }
  function trust() {
    return '<div class="pl-strip"><span>🔒 ' + esc(t('secure')) + '</span><span>' + esc(t('methods')) + '</span><a href="/terms" target="_blank" rel="noopener">' + esc(t('termsLink')) + '</a></div>';
  }
  function historyHtml(orders) {
    if (!orders) return '';
    var rows = orders.length ? orders.map(function (o) {
      var st = o.status === 'paid' ? t('statusPaid') : o.status === 'refunded' ? t('statusRefunded') : (o.status === 'failed' || o.status === 'cancelled' ? t('statusFailed') : t('statusOther'));
      return '<tr><td>' + esc(dateStr(o.created_at)) + '</td><td>' + esc(o.amount_formatted) + '</td><td>' + esc(st) + '</td></tr>';
    }).join('') : '<tr><td colspan="3">' + esc(t('histNone')) + '</td></tr>';
    return '<h3 class="display" style="font-size:19px;margin:18px 0 6px">' + esc(t('histT')) + '</h3><div class="pl-tblwrap"><table class="pl-tbl">' + rows + '</table></div>';
  }

  var state = { me: null, plans: [], free: null, offline: false, signedIn: false };

  async function render() {
    if (!root()) return;
    ensureCss();
    setHtml('<p>' + esc(t('loading')) + '</p>');
    var me = null, plans = [], free = null, offline = false, loadFailed = false, orders = null;
    try { plans = await api('/plans'); } catch (_) { offline = true; loadFailed = true; }
    try { free = await api('/plans/free'); } catch (_) {}
    var signedIn = await isSignedIn();
    if (signedIn) {
      try { me = await api('/plans/me'); localStorage.setItem(CACHE_KEY, JSON.stringify(me)); } catch (_) { try { me = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null'); offline = true; } catch (__) {} }
      try { orders = (await api('/payments/history')).orders; } catch (_) {}
    }
    state = { me: me, plans: plans, free: free, offline: offline, signedIn: signedIn };
    var vers = [];
    (plans || []).forEach(function (p) { (p.versions || []).slice(0, 1).forEach(function (v) { vers.push(v); }); });
    var h = '<h2 class="display" style="font-size:24px;margin:0 0 4px">' + esc(t('h1')) + '</h2>' +
      '<p style="margin:0 0 2px;font-weight:700;color:#1F4D2B">' + esc(t('tagline')) + '</p><p style="font-size:14px;margin:0 0 8px">' + esc(t('shared')) + '</p>';
    if (offline) h += '<div class="pl-note" role="status">' + esc(loadFailed && !me ? t('loadErr') : t('lastKnown')) + ' <button type="button" class="pl-btn alt" style="width:auto;min-height:44px" id="plansRetry">' + esc(t('retry')) + '</button></div>';
    if (me) h += creditsCard(me);
    else if (!signedIn) h += '<div class="pl-note">' + esc(t('signIn')) + '</div>';
    if (me && me.renewal && me.renewal.remind) h += '<div class="pl-note">' + esc(t('renewRemind')) + '</div>';
    var cp = (me && me.current_plan) || null;
    var cards = [];
    if (free) cards.push(cardHtml({ name: lang() === 'kn' ? free.name_kn : free.name, price: '₹0', period: '', cur: !cp || cp.status !== 'active',
      feats: [t('diag') + ': ' + free.limits.diagnose_leaf.limit, t('gpt') + ': ' + free.limits.kisan_chat.limit],
      btn: signedIn ? '' : btn(t('startFree'), 'data-free="1"', true) }));
    vers.forEach(function (v) {
      var cur = cp && cp.plan_version_id === v.id;
      var label = cur ? t('renewBtn') : (cp && cp.status === 'active' && cp.price_minor > v.price_minor ? t('switchTo') : (cp && cp.status === 'active' ? t('upgradeBtn') : t('choose')));
      cards.push(cardHtml({ name: nm(v), price: rupees(v.price_minor), period: t('perMonth'), pop: !!v.is_popular, cur: cur,
        desc: (lang() === 'kn' && v.description_kn) ? v.description_kn : (v.description || ''), feats: features(v),
        btn: canBuy ? btn(label, 'data-choose="' + esc(v.id) + '"') : '' }));
    });
    h += '<div class="pl-grid">' + cards.join('') + '</div>';
    if (!vers.length) h += '<div class="pl-note"><b>' + esc(t('soon')) + '</b><br>' + esc(t('soonB')) + '</div>';
    else if (free) h += comparison(free, vers);
    if (isNative && !canBuy) h += '<p style="font-size:13.5px">' + esc(t('appNote')) + '</p>';
    h += faq() + trust() + '<p style="font-size:13px;margin:8px 0">' + esc(t('terms')) + '</p><p style="font-size:12.5px">' + esc(t('advisory')) + '</p>';
    if (signedIn) h += historyHtml(orders);
    if (cp && cp.status === 'active' && cp.name !== 'Free' && !cp.cancel_at_period_end) h += '<button type="button" class="pl-btn alt" style="margin-top:12px" id="plansCancelBtn">' + esc(t('cancel')) + '</button>';
    else if (cp && cp.cancel_at_period_end) h += '<div class="pl-note">' + esc(t('cancelled')) + '</div>';
    setHtml(h);
    var r = root();
    Array.prototype.forEach.call(r.querySelectorAll('[data-choose]'), function (b) { b.addEventListener('click', function () { summary(b.getAttribute('data-choose')); }); });
    Array.prototype.forEach.call(r.querySelectorAll('[data-free]'), function (b) { b.addEventListener('click', function () { if (typeof go === 'function') go('account'); }); });
    var rt = document.getElementById('plansRetry'); if (rt) rt.addEventListener('click', render);
    var cb = document.getElementById('plansCancelBtn');
    if (cb) cb.addEventListener('click', async function () { try { await api('/plans/cancel', { method: 'POST', body: JSON.stringify({ immediate: false }) }); if (window.showToast) showToast(t('cancelled')); render(); } catch (e) { if (window.showToast) showToast(e.message || t('err')); } });
  }

  // Checkout summary shown BEFORE the redirect. The server still decides the price when the order is created.
  function summary(versionId) {
    var v = null; (state.plans || []).forEach(function (p) { (p.versions || []).forEach(function (x) { if (x.id === versionId) v = x; }); });
    if (!v) return;
    if (!state.signedIn) { if (typeof go === 'function') go('account'); if (window.showToast) showToast(t('signIn')); return; }
    setHtml('<div class="pl-box"><h2 class="display" style="font-size:22px;margin:0 0 8px">' + esc(t('sumT')) + '</h2>' +
      limitRow(t('sumPlan'), nm(v)) + limitRow(t('sumPrice'), rupees(v.price_minor)) + limitRow(t('sumPeriod'), t('perMonth').replace('/ ', '')) +
      '<p style="font-weight:700;margin:10px 0 4px">' + esc(t('sumGet')) + '</p><ul class="pl-ul">' + features(v).map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>' +
      '<p style="font-size:13.5px">' + esc(t('sumGst')) + '</p><p style="font-size:13.5px">' + esc(t('sumRenew')) + ' ' + esc(t('terms')) + '</p>' +
      '<p style="font-size:13px"><a href="/terms" target="_blank" rel="noopener">' + esc(t('termsLink')) + '</a></p>' +
      '<div style="display:grid;gap:8px;margin-top:10px">' + btn(t('pay'), 'id="plansPayBtn"') + btn(t('back'), 'id="plansBackBtn2"', true) + '</div></div>');
    document.getElementById('plansBackBtn2').addEventListener('click', render);
    var pb = document.getElementById('plansPayBtn'); pb.addEventListener('click', function () { buy(versionId, pb); });
  }

  function loadCashfree() {
    return new Promise(function (resolve, reject) {
      if (window.Cashfree) return resolve(window.Cashfree);
      var s = document.createElement('script'); s.src = 'https://sdk.cashfree.com/js/v3/cashfree.js';
      s.onload = function () { resolve(window.Cashfree); }; s.onerror = function () { reject({ message: t('err') }); };
      document.head.appendChild(s);
    });
  }
  // Under 768px Cashfree's script opens checkout in a frame. This site refuses to be framed, so phones showed
  // "This content is blocked". Phones send the same form the script uses on wide screens: a normal full page.
  function payFullPage(o) {
    var f = document.createElement('form');
    f.method = 'post';
    f.action = 'https://' + (o.mode === 'production' ? 'api' : 'sandbox') + '.cashfree.com/pg/view/sessions/checkout';
    var fields = {
      payment_session_id: o.payment_session_id, x_request_id: 'x_request_id_form_atom', form_id: 'form_id_atom',
      browser_meta: btoa(unescape(encodeURIComponent(JSON.stringify({ userAgent: navigator.userAgent })))),
      platform: 'jsxx-c-2026.12.14-x-m-c-4-a-xx.xx', checkForPayFast: 'false', referrer_url: location.origin + location.pathname
    };
    Object.keys(fields).forEach(function (k) {
      var i = document.createElement('input'); i.type = 'hidden'; i.name = k; i.value = fields[k]; f.appendChild(i);
    });
    document.body.appendChild(f);
    f.submit();
  }
  // Coming back with the phone's Back button must not leave a dead Pay button.
  window.addEventListener('pageshow', function (e) { if (e.persisted && document.getElementById('plansPayBtn')) render(); });
  async function buy(versionId, b) {
    if (!canBuy) return;
    b.disabled = true;
    try {
      var o = await api('/payments/create-order', { method: 'POST', body: JSON.stringify({ plan_version_id: versionId }) });
      if (o.mode === 'sandbox' && window.showToast) showToast(t('sandbox'));
      if (window.innerWidth < 768) { payFullPage(o); return; }
      var CF = await loadCashfree();
      var cf = CF({ mode: o.mode === 'production' ? 'production' : 'sandbox' });
      var res = await cf.checkout({ paymentSessionId: o.payment_session_id, redirectTarget: '_self' });
      // Cashfree reports problems by resolving with {error}. Show its real message instead of a generic one.
      if (res && res.error) throw { message: res.error.message || t('err') };
    } catch (e) { b.disabled = false; if (window.showToast) showToast((e && (e.message || (e.error && e.error.message))) || t('err')); }
  }

  // Cashfree returns the farmer here. The page proves nothing: the server confirms with Cashfree, and only a server "success" shows Success.
  function statusBox(kind, title, body, extra) {
    var bg = kind === 'ok' ? '#E8F5E9' : (kind === 'fail' ? '#FDECEA' : '#FFF8EC');
    var icon = kind === 'ok' ? '✓ ' : (kind === 'fail' ? '✕ ' : '… ');
    return '<div class="pl-box" role="status" style="background:' + bg + '"><h2 class="display" style="font-size:22px;margin:0 0 6px">' + icon + esc(title) + '</h2><p style="margin:0 0 10px;font-size:15px">' + body + '</p>' + (extra || '') + '</div>';
  }
  async function handleReturn() {
    var q = new URLSearchParams(location.search); var id = q.get('order_id');
    if (!id) return false;
    ensureCss();
    setHtml('<div class="pl-box"><p>' + esc(t('checking')) + '</p></div>');
    var res = null;
    for (var i = 0; i < 4 && !res; i++) {
      try { res = await api('/payments/verify-payment', { method: 'POST', body: JSON.stringify({ order_id: id }) }); } catch (e) { await new Promise(function (r) { setTimeout(r, 2500); }); }
    }
    var failed = false;
    if (!res) { try { var hs = await api('/payments/history'); (hs.orders || []).forEach(function (o) { if (o.id === id || o.order_id === id) failed = (o.status === 'failed' || o.status === 'cancelled'); }); } catch (_) {} }
    var html;
    if (res) {
      html = statusBox('ok', t('okT'), esc((res.plan_name || '') + (res.current_period_end ? ' · ' + t('okValid') + ' ' + dateStr(res.current_period_end) : '')),
        '<button type="button" class="pl-btn" id="plansGoDiag">' + esc(t('okGo')) + '</button>');
    } else if (failed) {
      html = statusBox('fail', t('failT'), esc(t('failB')), '<div style="display:grid;gap:8px"><button type="button" class="pl-btn" id="plansRetryPay">' + esc(t('retry')) + '</button></div>');
    } else {
      html = statusBox('pend', t('pendT'), esc(t('pendB')), '<button type="button" class="pl-btn alt" id="plansRecheck">' + esc(t('checkAgain')) + '</button>');
    }
    try { if (res || failed) history.replaceState(null, '', location.pathname); } catch (_) {}
    setHtml(html);
    var g = document.getElementById('plansGoDiag'); if (g) g.addEventListener('click', function () { if (typeof go === 'function') go('diagnose'); });
    var rp = document.getElementById('plansRetryPay'); if (rp) rp.addEventListener('click', render);
    var rc = document.getElementById('plansRecheck'); if (rc) rc.addEventListener('click', handleReturn);
    return true;
  }
  async function load() { if (!(await handleReturn())) await render(); }
  window.AgroPlans = { load: load, render: render };
})();
