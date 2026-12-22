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
      renewRemind: 'Your plan ends soon. Renew before it ends to keep your credits.', confirm: 'Continue to pay'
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
      renewRemind: 'ನಿಮ್ಮ ಯೋಜನೆ ಶೀಘ್ರದಲ್ಲೇ ಮುಗಿಯುತ್ತದೆ. ಕ್ರೆಡಿಟ್ ಉಳಿಸಲು ಮುಗಿಯುವ ಮೊದಲು ನವೀಕರಿಸಿ.', confirm: 'ಪಾವತಿಗೆ ಮುಂದುವರಿಯಿರಿ'
    }
  };
  function lang() { try { return (localStorage.getItem('agroAiLang') || 'en') === 'kn' ? 'kn' : 'en'; } catch (_) { return 'en'; } }
  function t(k) { return (T[lang()] || T.en)[k] || T.en[k] || k; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); }
  function rupees(minor) { return '₹' + (Number(minor || 0) / 100).toLocaleString('en-IN', { maximumFractionDigits: 2 }); }
  function dateStr(iso) { try { return new Date(iso).toLocaleDateString(lang() === 'kn' ? 'kn-IN' : 'en-IN', { day: 'numeric', month: 'short', year: 'numeric' }); } catch (_) { return ''; } }

  async function token() {
    var tok = localStorage.getItem('agro_access_token') || localStorage.getItem('agroToken') || localStorage.getItem('sb-access-token') || '';
    try { var c = window.supabaseClient; if (c && c.auth && c.auth.getSession) { var r = await c.auth.getSession(); tok = (r.data && r.data.session && r.data.session.access_token) || tok; } } catch (_) {}
    return tok;
  }
  async function api(path, opts) {
    opts = opts || {};
    var tok = await token();
    var headers = Object.assign({ 'Content-Type': 'application/json' }, tok ? { Authorization: 'Bearer ' + tok } : {});
    var res = await fetch('/api' + path, Object.assign({ cache: 'no-store' }, opts, { headers: headers }));
    var body = await res.json().catch(function () { return {}; });
    if (!res.ok) { var d = (body.detail && body.detail.error) || { message: t('err') }; d.status = res.status; throw d; }
    return body;
  }
  function root() { return document.getElementById(ROOT_ID); }
  function setHtml(h) { var r = root(); if (r) r.innerHTML = h; }

  function limitRow(label, value) {
    return '<div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:13px;padding:5px 0;border-bottom:1px solid var(--line,#eee)"><span>' + esc(label) + '</span><b>' + esc(value) + '</b></div>';
  }
  function creditsCard(me) {
    var c = (me && me.credits) || {}; var d = c.diagnose_leaf || {}; var g = c.kisan_chat || {};
    function left(x) { return x.limit == null ? t('fullAccess') : (x.remaining != null ? x.remaining + ' / ' + x.limit : '—'); }
    return '<div class="card" style="padding:14px;margin-bottom:12px">' +
      '<div style="font-weight:700;color:var(--forest,#1F4D2B);margin-bottom:6px">' + esc(t('current')) + ': ' + esc(me.current_plan && me.current_plan.name || t('free')) + '</div>' +
      (me.current_plan && me.current_plan.period_end ? '<div class="muted" style="font-size:12px;margin-bottom:6px">' + esc(t('validTill')) + ' ' + esc(dateStr(me.current_plan.period_end)) + '</div>' : '') +
      limitRow(t('diagLeft'), left(d)) + limitRow(t('gptLeft'), left(g)) +
      '<div class="muted" style="font-size:11.5px;margin-top:6px">' + esc(t('resets')) + '</div></div>';
  }
  function planCard(p, v, me, sandbox) {
    var diag = v.entitlements && v.entitlements.diagnose_leaf, gpt = v.entitlements && v.entitlements.kisan_chat;
    var name = (lang() === 'kn' && v.name_kn) ? v.name_kn : v.name;
    var desc = (lang() === 'kn' && v.description_kn) ? v.description_kn : (v.description || '');
    var cur = me && me.current_plan && me.current_plan.plan_version_id === v.id;
    var label = cur ? t('renew') : ((me && me.current_plan && (me.current_plan.price_minor || 0) > v.price_minor) ? t('switchTo') : (me && me.current_plan && me.current_plan.name !== 'Free' ? t('upgrade') : t('buy')));
    var html = '<div class="card" style="padding:14px;margin-bottom:12px;border:1.5px solid ' + (cur ? 'var(--saffron,#E58A2D)' : 'var(--line,#eee)') + '">' +
      '<div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:6px"><h3 class="display" style="margin:0;font-size:19px">' + esc(name) + '</h3>' +
      '<div><b style="font-size:20px;color:var(--forest,#1F4D2B)">' + rupees(v.price_minor) + '</b> <span class="muted" style="font-size:12px">' + esc(t('perMonth')) + '</span></div></div>' +
      (desc ? '<p class="muted" style="font-size:12.5px;margin:6px 0">' + esc(desc) + '</p>' : '') +
      (diag && diag.enabled ? limitRow(t('diag'), diag.usage_limit == null ? t('fullAccess') : diag.usage_limit) : '') +
      (gpt && gpt.enabled ? limitRow(gpt.usage_limit == null ? t('gptFull') : t('gpt'), gpt.usage_limit == null ? '✓' : gpt.usage_limit) : '');
    if (canBuy) {
      html += '<button type="button" class="btn btn-primary btn-block" style="margin-top:10px;white-space:normal" data-buy="' + esc(v.id) + '">' + esc(label) + '</button>';
    }
    return html + '</div>';
  }

  async function render() {
    if (!root()) return;
    setHtml('<p class="muted">' + esc(t('loading')) + '</p>');
    var me = null, plans = [], free = null, offline = false;
    try { plans = await api('/plans'); } catch (_) { offline = true; }
    try { free = await api('/plans/free'); } catch (_) {}
    var signedIn = Boolean(await token());
    if (signedIn) { try { me = await api('/plans/me'); localStorage.setItem(CACHE_KEY, JSON.stringify(me)); } catch (_) { try { me = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null'); offline = true; } catch (__) {} } }
    var h = '<h2 class="display" style="font-size:22px;margin:0 0 4px">' + esc(t('title')) + '</h2>' +
      '<p style="margin:0 0 2px;font-weight:700;color:var(--forest,#1F4D2B)">' + esc(t('tagline')) + '</p><p class="muted" style="font-size:12.5px;margin:0 0 12px">' + esc(t('shared')) + '</p>';
    if (offline) h += '<p class="muted" style="font-size:12px">' + esc(t('lastKnown')) + '</p>';
    if (me) h += creditsCard(me); else if (!signedIn) h += '<div class="card" style="padding:14px;margin-bottom:12px"><p style="margin:0 0 8px">' + esc(t('signIn')) + '</p></div>';
    if (me && me.renewal && me.renewal.remind) h += '<div class="card" style="padding:10px 12px;margin-bottom:12px;background:var(--saffron-light,#FBEBD8)">' + esc(t('renewRemind')) + '</div>';
    if (free) h += '<div class="card" style="padding:14px;margin-bottom:12px"><h3 class="display" style="margin:0 0 4px;font-size:19px">' + esc(lang() === 'kn' ? free.name_kn : free.name) + ' <span class="muted" style="font-size:13px">₹0</span></h3>' +
      limitRow(t('diag'), free.limits.diagnose_leaf.limit) + limitRow(t('gpt'), free.limits.kisan_chat.limit) + '</div>';
    var any = false;
    (plans || []).forEach(function (p) { (p.versions || []).slice(0, 1).forEach(function (v) { any = true; h += planCard(p, v, me, false); }); });
    if (!any) h += '<p class="muted">' + esc(t('none')) + '</p>';
    if (isNative && !canBuy) h += '<p class="muted" style="font-size:12.5px">' + esc(t('appNote')) + '</p>';
    h += '<p class="muted" style="font-size:12px;margin:8px 0">' + esc(t('terms')) + '</p>' +
      '<p style="font-size:12px;margin:0 0 8px"><a href="/terms" target="_blank">' + esc(t('termsLink')) + '</a></p>' +
      '<p class="muted" style="font-size:11.5px">' + esc(t('advisory')) + '</p>';
    if (me && me.current_plan && me.current_plan.status === 'active' && me.current_plan.name !== 'Free' && !me.current_plan.cancel_at_period_end) {
      h += '<button type="button" class="btn btn-outline btn-block" style="margin-top:8px" id="plansCancelBtn">' + esc(t('cancel')) + '</button>';
    }
    setHtml(h);
    var r = root();
    Array.prototype.forEach.call(r.querySelectorAll('[data-buy]'), function (b) { b.addEventListener('click', function () { buy(b.getAttribute('data-buy'), b); }); });
    var cb = document.getElementById('plansCancelBtn');
    if (cb) cb.addEventListener('click', async function () { try { await api('/plans/cancel', { method: 'POST', body: JSON.stringify({ immediate: false }) }); if (window.showToast) showToast(t('cancelled')); render(); } catch (e) { if (window.showToast) showToast(e.message || t('err')); } });
  }

  function loadCashfree() {
    return new Promise(function (resolve, reject) {
      if (window.Cashfree) return resolve(window.Cashfree);
      var s = document.createElement('script'); s.src = 'https://sdk.cashfree.com/js/v3/cashfree.js';
      s.onload = function () { resolve(window.Cashfree); }; s.onerror = function () { reject({ message: t('err') }); };
      document.head.appendChild(s);
    });
  }
  async function buy(versionId, btn) {
    if (!(await token())) { if (typeof go === 'function') go('account'); if (window.showToast) showToast(t('signIn')); return; }
    if (!canBuy) return;
    btn.disabled = true;
    try {
      var o = await api('/payments/create-order', { method: 'POST', body: JSON.stringify({ plan_version_id: versionId }) });
      var msg = (o.purchase_kind === 'upgrade' && o.upgrade_credit_minor ? t('credit') + ': ' + rupees(o.upgrade_credit_minor) + '\n' : '') + t('toPay') + ': ' + o.amount_formatted + (o.mode === 'sandbox' ? '\n' + t('sandbox') : '') + '\n\n' + t('terms');
      if (!window.confirm(msg)) { btn.disabled = false; return; }
      var CF = await loadCashfree();
      var cf = CF({ mode: o.mode === 'production' ? 'production' : 'sandbox' });
      await cf.checkout({ paymentSessionId: o.payment_session_id, redirectTarget: '_self' });
    } catch (e) { btn.disabled = false; if (window.showToast) showToast((e && e.message) || t('err')); }
  }

  // Cashfree sends the farmer back to /plans?order_id=...: ask the server to confirm. The page itself proves nothing.
  async function handleReturn() {
    var q = new URLSearchParams(location.search); var id = q.get('order_id');
    if (!id) return false;
    setHtml('<div class="card" style="padding:16px"><p>' + esc(t('checking')) + '</p></div>');
    var ok = false;
    for (var i = 0; i < 4 && !ok; i++) {
      try { await api('/payments/verify-payment', { method: 'POST', body: JSON.stringify({ order_id: id }) }); ok = true; } catch (e) { await new Promise(function (r) { setTimeout(r, 2500); }); }
    }
    try { history.replaceState(null, '', location.pathname); } catch (_) {}
    await render();
    var r = root(); if (r) r.insertAdjacentHTML('afterbegin', '<div class="card" style="padding:12px;margin-bottom:12px;background:' + (ok ? '#E8F5E9' : 'var(--saffron-light,#FBEBD8)') + '">' + esc(ok ? t('paid') : t('notYet')) + '</div>');
    return true;
  }
  async function load() { if (!(await handleReturn())) await render(); }
  window.AgroPlans = { load: load, render: render };
})();
