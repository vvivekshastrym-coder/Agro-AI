// Agro AI — Logistics partner pages: /logistics (overview), /logistics/register/company (wizard),
// /logistics/partner-login, /logistics/application (status for driver and company applications).
// /logistics/register/driver is served by drive.html (the Driver Network wizard).
// Framework-free so it also runs inside the Capacitor app. The server enforces every rule; the
// checks here only give faster feedback.
(function () {
  'use strict';
  const I = window.AgroLogisticsI18n;
  const t = I.t;
  const API = (window.AGRO_API_BASE || '') + '/api';
  const CO = '/logistics/company-application';
  const app = document.getElementById('app');
  const live = document.getElementById('live');
  const MAX_MB = 5;
  const TOTAL = 9;
  const S = { config: null, data: null, step: 1, editVehicle: null, editDriver: null, areas: null, otpPhone: null, cooldownUntil: 0 };

  // ── utilities ─────────────────────────────────────────────────────────────
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const announce = (msg) => { live.textContent = ''; setTimeout(() => { live.textContent = msg; }, 30); };
  const val = (id) => { const el = document.getElementById(id); return el ? el.value.trim() : ''; };
  const orNull = (v) => (v === '' ? null : v);
  const num = (id) => { const v = val(id); return v === '' ? null : Number(v); };
  const token = () => { try { return localStorage.getItem('agro_access_token') || localStorage.getItem('kisanToken') || localStorage.getItem('sb-access-token') || ''; } catch (_) { return ''; } };
  const setToken = (v) => { try { localStorage.setItem('agro_access_token', v); } catch (_) {} };
  const clearToken = () => { try { ['agro_access_token', 'sb-access-token', 'kisanToken'].forEach((k) => localStorage.removeItem(k)); } catch (_) {} };
  try { const lang = localStorage.getItem('agroAiLang'); if (lang) I.use(lang); } catch (_) {}

  const RE = {
    pin: /^[1-9][0-9]{5}$/,
    phone: /^(\+?91|0)?[6-9][0-9]{9}$/,
    gstin: /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/,
    pan: /^[A-Z]{5}[0-9]{4}[A-Z]$/,
    reg: /^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[0-9]{2}BH[0-9]{4}[A-Z]{1,2})$/,
  };
  const norm = (v) => String(v || '').replace(/[\s\-./]/g, '').toUpperCase();

  class ApiError extends Error {
    constructor(status, payload) {
      const e = (payload && payload.detail && (payload.detail.error || payload.detail)) || {};
      let msg = typeof e === 'string' ? e : e.message;
      if (!msg && Array.isArray(payload && payload.detail)) msg = t('err.required');  // pydantic field errors
      super(msg || t('err.generic'));
      this.status = status; this.code = e.code; this.missing = e.missing || null;
    }
  }
  async function api(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    const tk = token();
    if (tk) headers.Authorization = 'Bearer ' + tk;
    let body = opts.body;
    if (body && !(body instanceof FormData)) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(body); }
    let res;
    // Abort a hung request (cold server / sleeping database) instead of leaving "Loading…" up forever.
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), opts.timeoutMs || 25000) : null;
    try { res = await fetch(API + path, { method: opts.method || 'GET', headers, body, cache: 'no-store', signal: ctrl ? ctrl.signal : undefined }); }
    catch (_) { throw new ApiError(0, { detail: { error: { message: t('err.network') } } }); }
    finally { if (timer) clearTimeout(timer); }
    let data = null;
    try { data = await res.json(); } catch (_) {}
    if (res.status === 401) clearToken();
    if (!res.ok) throw new ApiError(res.status, data);
    return data;
  }
  function errorBox(err) {
    const list = err && err.missing ? '<ul class="plain">' + err.missing.map((m) => '<li>' + esc(m) + '</li>').join('') + '</ul>' : '';
    return '<div class="alert alert-error" role="alert">' + esc(err && err.message ? err.message : t('err.generic')) + list + '</div>';
  }
  function showError(container, err) {
    const box = $('.form-error', container) || container;
    box.innerHTML = errorBox(err);
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function clientError(container, message) { showError(container, { message }); }
  function busy(btn, on) { if (btn) { btn.disabled = on; btn.setAttribute('aria-busy', on ? 'true' : 'false'); } }
  const badge = (s) => '<span class="badge b-' + esc(s) + '">' + esc(t('status.' + s)) + '</span>';
  const options = (items, selected, placeholder) =>
    (placeholder ? '<option value="">' + esc(placeholder) + '</option>' : '') +
    items.map((it) => { const v = typeof it === 'string' ? it : it.key; const l = typeof it === 'string' ? it : it.label;
      return '<option value="' + esc(v) + '"' + (String(v) === String(selected == null ? '' : selected) ? ' selected' : '') + '>' + esc(l) + '</option>'; }).join('');
  const field = (id, label, input, opt) => '<div><label for="' + id + '">' + esc(label) + (opt ? ' <span class="opt">' + esc(t('f.optional')) + '</span>' : '') + '</label>' + input + '</div>';
  const text = (id, v, attrs) => '<input id="' + id + '" type="text" value="' + esc(v) + '" ' + (attrs || '') + ' />';

  // ── routing (path based; history API) ────────────────────────────────────
  function nav(path) { history.pushState(null, '', path); render(); }
  window.addEventListener('popstate', render);
  document.addEventListener('click', (e) => {
    const a = e.target.closest && e.target.closest('a[data-nav]');
    if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); nav(a.getAttribute('href')); }
  });

  function renderTopNav() {
    const n = document.getElementById('topNav');
    n.innerHTML = '<a href="/logistics" data-nav>' + esc(t('nav.overview')) + '</a>' +
      (token() ? '<a href="/logistics/application" data-nav>' + esc(t('nav.application')) + '</a> <button type="button" id="signOut">' + esc(t('nav.signout')) + '</button>'
               : '<a href="/logistics/partner-login" data-nav>' + esc(t('nav.signin')) + '</a>');
    const so = $('#signOut');
    so && so.addEventListener('click', () => { clearToken(); try { localStorage.removeItem('kisanToken'); } catch (_) {} S.data = null; nav('/logistics'); });
  }
  // The config is static reference data: reuse it across page loads in this tab so the wizard
  // does not wait for it on every visit.
  const CONFIG_KEY = 'agroLxConfig';
  try { const c = JSON.parse(sessionStorage.getItem(CONFIG_KEY) || 'null'); if (c && typeof c === 'object') S.config = c; } catch (_) {}
  async function ensureConfig() {
    if (!S.config) {
      S.config = await api('/drivers/config');
      try { sessionStorage.setItem(CONFIG_KEY, JSON.stringify(S.config)); } catch (_) {}
    }
    return S.config;
  }
  // Shown while API calls are in flight; after a few seconds explain the wait (server cold start).
  let slowTimer = null;
  function showLoading() {
    clearTimeout(slowTimer);
    app.innerHTML = '<div class="lx-loading" role="status"><span class="lx-spinner" aria-hidden="true"></span><span>Loading…</span></div>';
    slowTimer = setTimeout(() => {
      const el = $('.lx-loading span:last-child', app);
      if (el) el.textContent = 'Still loading — the server is waking up, this can take a few seconds…';
    }, 4000);
  }

  async function render() {
    renderTopNav();
    const path = location.pathname.replace(/\/+$/, '') || '/logistics';
    if (path === '/logistics/register/company' || path === '/logistics/application') {
      if (token()) showLoading();
    }
    try {
      if (path === '/logistics/partner-login') return renderSignin();
      if (path === '/logistics/register/company') return await renderCompany();
      if (path === '/logistics/application') return await renderStatus();
      return renderLanding();
    } catch (err) {
      if (err.status === 401) {
        if (path === '/logistics/register/company') return nav('/logistics/partner-login?next=' + encodeURIComponent(location.pathname));
        return toDriverLogin(path);
      }
      app.innerHTML = errorBox(err) + '<button class="btn btn-outline" id="retry">Retry</button>';
      $('#retry').addEventListener('click', render);
    } finally { clearTimeout(slowTimer); window.scrollTo(0, 0); }
  }

  // ── /logistics ────────────────────────────────────────────────────────────
  function renderLanding() {
    document.title = 'Logistics Partners — Agro AI';
    const card = (title, points, href, cta, internal) => '<section class="card type-card"><h2>' + esc(title) + '</h2><ul class="plain">' +
      points.map((p) => '<li>' + esc(p) + '</li>').join('') + '</ul><a class="btn btn-accent" href="' + href + '"' + (internal ? ' data-nav' : '') + '>' + esc(cta) + '</a></section>';
    app.innerHTML =
      '<section class="hero"><h1>' + esc(t('landing.title')) + '</h1><p>' + esc(t('landing.lead')) + '</p></section>' +
      '<div class="type-grid">' +
      card(t('landing.driver_title'), t('landing.driver_points'), '/logistics/register/driver', t('landing.driver_cta'), false) +
      card(t('landing.company_title'), t('landing.company_points'), '/logistics/register/company', t('landing.company_cta'), true) + '</div>' +
      '<p class="small muted">' + esc(t('landing.existing')) + ' <a href="/logistics/partner-login" data-nav>' + esc(t('nav.signin')) + '</a> · ' +
      esc(t('landing.farmer')) + ' <a href="/">' + esc(t('landing.farmer_cta')) + '</a></p>' +
      '<section class="card"><h2>' + esc(t('landing.how_title')) + '</h2><ol class="steps-list">' + t('landing.how').map((s) => '<li>' + esc(s) + '</li>').join('') + '</ol></section>' +
      '<section class="card"><h2>' + esc(t('landing.docs_title')) + '</h2><div class="type-grid">' +
      '<div><h3>' + esc(t('landing.driver_title')) + '</h3><ul class="plain">' + t('landing.docs_driver').map((d) => '<li>' + esc(d) + '</li>').join('') + '</ul></div>' +
      '<div><h3>' + esc(t('landing.company_title')) + '</h3><ul class="plain">' + t('landing.docs_company').map((d) => '<li>' + esc(d) + '</li>').join('') + '</ul></div></div></section>' +
      '<section class="card coming-soon" style="text-align:left;"><h2>' + esc(t('landing.soon_title')) + '</h2><p>' + esc(t('landing.soon_body')) + '</p></section>';
  }

  // ── /logistics/partner-login ─────────────────────────────────────────────
  function nextPath() {
    const n = new URLSearchParams(location.search).get('next') || '/logistics/application';
    return /^\/logistics(\/[a-z/-]*)?$/.test(n) ? n : '/logistics/application';  // same-site paths only
  }
  // Driver sign-in uses the main login screen (Driver variant). The transport-company flow keeps this page.
  function toDriverLogin(next) {
    try { ['agro_access_token', 'sb-access-token', 'kisanToken'].forEach((k) => localStorage.removeItem(k)); } catch (_) {}
    location.replace('/login?as=driver&reason=signin&next=' + encodeURIComponent(next || '/logistics/application'));
  }
  function renderSignin() {
    document.title = 'Partner login — Agro AI';
    if (token()) return nav(nextPath());
    if (nextPath() !== '/logistics/register/company') return toDriverLogin(nextPath());
    app.innerHTML =
      '<section class="card" style="margin-top:22px;"><h1>' + esc(t('signin.title')) + '</h1><p class="muted">' + esc(t('signin.lead')) + '</p>' +
      '<div class="form-error"></div>' +
      '<label for="si_phone">' + esc(t('signin.phone')) + '</label><input id="si_phone" type="tel" inputmode="numeric" autocomplete="tel" maxlength="14" placeholder="98765 43210" />' +
      '<div class="actions"><button class="btn btn-primary" id="si_send">' + esc(t('signin.send')) + '</button></div>' +
      '<div id="si_codeBox" hidden><label for="si_code">' + esc(t('signin.code')) + '</label>' +
      '<input id="si_code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" />' +
      '<div class="actions"><button class="btn btn-primary" id="si_verify">' + esc(t('signin.verify')) + '</button></div><p class="hint" id="si_cool"></p></div>' +
      '<hr style="border:0;border-top:1px solid var(--line);margin:18px 0;" />' +
      '<button class="btn btn-outline btn-block" id="si_google">' + esc(t('signin.google')) + '</button><p class="hint">' + esc(t('signin.google_hint')) + '</p></section>';
    const card = $('.card', app);
    $('#si_send').addEventListener('click', async (e) => {
      if (!RE.phone.test(norm(val('si_phone')))) return clientError(card, t('err.phone'));
      busy(e.target, true);
      try {
        await api('/auth/phone-otp/send', { method: 'POST', body: { phone: val('si_phone') } });
        $('#si_codeBox').hidden = false; $('#si_code').focus(); $('.form-error', card).innerHTML = '';
        startCooldown('#si_cool', '#si_send');
      } catch (err) { showError(card, err); busy(e.target, false); }
    });
    $('#si_verify').addEventListener('click', async (e) => {
      busy(e.target, true);
      try {
        const r = await api('/auth/phone-otp/verify', { method: 'POST', body: { phone: val('si_phone'), otp: val('si_code') } });
        setToken(r.access_token); nav(nextPath());
      } catch (err) { showError(card, err); busy(e.target, false); }
    });
    $('#si_google').addEventListener('click', () => {
      try { sessionStorage.setItem('authRedirect', nextPath()); } catch (_) {}
      location.assign('/');
    });
    $('#si_phone').focus();
  }
  function startCooldown(hintSel, btnSel) {
    S.cooldownUntil = Date.now() + 60000;
    const btn = $(btnSel); busy(btn, true);
    const tick = () => {
      const left = Math.ceil((S.cooldownUntil - Date.now()) / 1000);
      const h = $(hintSel); if (!h) return;
      if (left <= 0) { h.textContent = ''; busy($(btnSel), false); return; }
      h.textContent = t('signin.cooldown', { s: left }); setTimeout(tick, 1000);
    };
    tick();
  }

  // ── documents ─────────────────────────────────────────────────────────────
  function findDoc(type, ownerId, side) {
    const docs = (S.data && S.data.documents) || [];
    for (let i = docs.length - 1; i >= 0; i--) {
      const d = docs[i];
      if (d.doc_type === type && (d.owner_id || null) === (ownerId || null) && (!side || d.side === side)) return d;
    }
    return null;
  }
  function docRow(label, type, opts = {}) {
    const d = findDoc(type, opts.ownerId, opts.side);
    const photoOnly = type === 'owner_photo' || type === 'vehicle_photo';
    const id = 'up_' + type + '_' + (opts.ownerId || 'x') + '_' + (opts.side || 'x');
    const st = d ? '<span class="badge b-' + esc(d.status === 'pending' ? 'submitted' : d.status) + '">' + esc(t(d.status === 'pending' ? 'doc.uploaded' : d.status === 'approved' ? 'doc.verified' : 'doc.rejected')) + '</span>'
                 : '<span class="muted small">' + esc(t('doc.none')) + '</span>';
    const reason = d && d.status === 'rejected' && d.rejection_reason ? '<div class="small bad">' + esc(d.rejection_reason) + '</div>' : '';
    const locked = d && d.status === 'approved';
    return '<div class="doc"><div><div class="doc-name">' + esc(label) + (opts.optional ? ' <span class="opt muted small">' + esc(t('f.optional')) + '</span>' : '') + '</div>' + st + reason +
      '<div class="small" id="' + id + '_msg" aria-live="polite"></div></div><div class="doc-actions">' +
      (d ? '<button type="button" class="btn btn-link" data-view="' + esc(d.id) + '">' + esc(t('doc.view')) + '</button>' : '') +
      (locked ? '' : '<label class="btn btn-outline" for="' + id + '" style="margin:0;">' + esc(d ? t('doc.replace') : t('doc.upload')) + '</label>' +
        '<input class="sr-only" type="file" id="' + id + '" aria-label="' + esc(label) + '" accept="' + (photoOnly ? 'image/jpeg,image/png,image/webp' : 'image/jpeg,image/png,image/webp,application/pdf') + '"' +
        ' data-type="' + esc(type) + '" data-owner="' + esc(opts.ownerId || '') + '" data-side="' + esc(opts.side || '') + '"' +
        (opts.last4Field ? ' data-last4-field="' + esc(opts.last4Field) + '"' : '') + (opts.expiryField ? ' data-expiry-field="' + esc(opts.expiryField) + '"' : '') + ' />') +
      '</div></div>';
  }
  function bindDocs(root) {
    $$('input[type=file][data-type]', root).forEach((input) => input.addEventListener('change', () => {
      const f = input.files && input.files[0]; if (f) uploadFile(input, f);
    }));
    $$('[data-view]', root).forEach((b) => b.addEventListener('click', async () => {
      try { const r = await api(CO + '/me/documents/' + encodeURIComponent(b.getAttribute('data-view')) + '/view'); window.open(r.url, '_blank', 'noopener'); }
      catch (err) { announce(err.message); }
    }));
  }
  async function uploadFile(input, file) {
    const msg = document.getElementById(input.id + '_msg');
    if (file.size > MAX_MB * 1024 * 1024) { msg.innerHTML = '<span class="bad">' + esc(t('doc.too_big')) + '</span>'; return; }
    const fd = new FormData();
    fd.append('file', file); fd.append('doc_type', input.dataset.type);
    if (input.dataset.owner) fd.append('owner_id', input.dataset.owner);
    if (input.dataset.side) fd.append('side', input.dataset.side);
    if (input.dataset.last4Field && val(input.dataset.last4Field)) fd.append('last4', val(input.dataset.last4Field));
    if (input.dataset.expiryField && val(input.dataset.expiryField)) fd.append('expiry_date', val(input.dataset.expiryField));
    msg.textContent = t('doc.uploading');
    try {
      const r = await api(CO + '/me/documents', { method: 'POST', body: fd });
      S.data = r.application; announce(t('doc.uploaded'));
      renderWizard(true);
    } catch (err) { msg.innerHTML = '<span class="bad">' + esc(err.message) + '</span>'; input.value = ''; }
  }

  // ── /logistics/register/company ──────────────────────────────────────────
  async function renderCompany() {
    document.title = 'Register your transport company — Agro AI';
    if (!token()) {
      app.innerHTML = '<section class="card" style="margin-top:22px;"><h1>' + esc(t('gate.title')) + '</h1><p>' + esc(t('gate.lead')) + '</p>' +
        '<h3>' + esc(t('landing.docs_title')) + '</h3><ul class="plain">' + t('landing.docs_company').map((d) => '<li>' + esc(d) + '</li>').join('') + '</ul>' +
        '<div class="actions"><a class="btn btn-accent" data-nav href="/logistics/partner-login?next=%2Flogistics%2Fregister%2Fcompany">' + esc(t('gate.cta')) + '</a></div></section>';
      return;
    }
    // Fetch the config and the application in parallel rather than one after the other.
    let [, me] = await Promise.all([ensureConfig(), api(CO + '/me')]);
    if (!me.application) me = await api(CO + '/me/start', { method: 'POST' });
    S.data = me;
    if (location.hash === '#submitted' && me.application.status !== 'draft') return renderSubmitted();
    if (!me.application.editable) return nav('/logistics/application');
    S.step = Math.min(Math.max(1, me.application.current_step || 1), TOTAL);
    S.areas = null; S.editVehicle = null; S.editDriver = null;
    renderWizard(false);
  }

  function stepper() {
    const items = S.data.checklist || [];
    const done = (n) => items.filter((i) => i.step === n).every((i) => i.done);
    let h = '<ol class="stepper" aria-label="' + esc(t('wiz.step_of', { n: S.step, total: TOTAL })) + '">';
    for (let n = 1; n <= TOTAL; n++) {
      const cls = n === S.step ? 'now' : (done(n) ? 'done' : '');
      h += '<li class="' + cls + '"' + (n === S.step ? ' aria-current="step"' : '') + '><button type="button" class="btn-link" data-goto="' + n + '" style="background:none;border:0;color:inherit;font:inherit;cursor:pointer;padding:0;">' + n + '. ' + esc(t('step.' + n)) + '</button></li>';
    }
    return h + '</ol><div class="progress" aria-hidden="true">' + Array.from({ length: TOTAL }, (_, i) => '<span class="' + (i + 1 < S.step ? 'done' : i + 1 === S.step ? 'now' : '') + '"></span>').join('') + '</div>';
  }

  function renderWizard(keepScroll) {
    const a = S.data.application;
    const y = window.scrollY;
    app.innerHTML = '<h1 style="margin-top:22px;">' + esc(t('wiz.title')) + '</h1>' +
      '<p class="small muted">' + esc(t('done.app_id')) + ': <strong>' + esc(a.application_id) + '</strong> · ' + badge(a.status) + '</p>' +
      (a.status_reason && a.status !== 'draft' ? '<div class="alert alert-warn"><strong>' + esc(t('status.reason')) + ':</strong> ' + esc(a.status_reason) + '</div>' : '') +
      stepper() +
      '<section class="card" id="stepCard"><p class="small muted">' + esc(t('wiz.step_of', { n: S.step, total: TOTAL })) + '</p>' +
      stepHtml(S.step) + '<div class="form-error"></div>' +
      '<div class="actions">' + (S.step > 1 ? '<button type="button" class="btn btn-outline" id="back">' + esc(t('wiz.back')) + '</button>' : '<span></span>') +
      (S.step < TOTAL ? '<button type="button" class="btn btn-primary" id="next">' + esc(t('wiz.next')) + '</button>' : '') + '</div></section>';
    $$('[data-goto]').forEach((b) => b.addEventListener('click', () => { S.step = Number(b.dataset.goto); renderWizard(false); }));
    const back = $('#back'); back && back.addEventListener('click', () => { S.step -= 1; renderWizard(false); });
    const next = $('#next'); next && next.addEventListener('click', () => saveAndMove(next));
    bindStep(S.step);
    bindDocs(app);
    if (keepScroll) window.scrollTo(0, y); else { window.scrollTo(0, 0); const h = $('#stepCard h2'); if (h) h.focus({ preventScroll: true }); }
  }

  async function saveAndMove(btn) {
    const card = $('#stepCard');
    busy(btn, true);
    try {
      const ok = await saveStep(S.step, card);
      if (ok === false) { busy(btn, false); return; }
      S.step = Math.min(S.step + 1, TOTAL);
      announce(t('wiz.saved'));
      renderWizard(false);
    } catch (err) { showError(card, err); busy(btn, false); }
  }

  const c = () => S.data.company;
  function stepHtml(n) {
    const cfg = S.config; const co = c();
    switch (n) {
      case 1: return '<h2 tabindex="-1">' + esc(t('step.1')) + '</h2>' +
        '<div class="row">' + field('c_legal', t('f.legal_name'), text('c_legal', co.legal_name, 'maxlength="150" autocomplete="organization"')) +
        field('c_trade', t('f.trade_name'), text('c_trade', co.trade_name, 'maxlength="150"'), true) + '</div>' +
        '<div class="row">' + field('c_type', t('f.company_type'), '<select id="c_type">' + options(['proprietorship', 'partnership', 'llp', 'private_limited', 'cooperative', 'other'].map((k) => ({ key: k, label: t('ct.' + k) })), co.company_type, '—') + '</select>') +
        field('c_year', t('f.year_established'), '<input id="c_year" type="number" min="1900" max="' + new Date().getFullYear() + '" value="' + esc(co.year_established) + '" />') + '</div>' +
        field('c_addr', t('f.address'), '<textarea id="c_addr" rows="2" maxlength="400" autocomplete="street-address">' + esc(co.address) + '</textarea>') +
        '<div class="row">' + field('c_taluk', t('f.taluk'), text('c_taluk', co.taluk, 'maxlength="80"'), true) + field('c_dist', t('f.district'), text('c_dist', co.district, 'maxlength="80"')) + '</div>' +
        '<div class="row">' + field('c_state', t('f.state'), '<select id="c_state">' + options(cfg.states, co.state || 'Karnataka') + '</select>') +
        field('c_pin', t('f.pincode'), text('c_pin', co.pincode, 'inputmode="numeric" maxlength="6" autocomplete="postal-code"')) + '</div>' +
        '<fieldset style="border:0;padding:0;margin:12px 0 0;"><legend style="font-weight:600;font-size:14px;">' + esc(t('f.operating_states')) + '</legend><div class="checks">' +
        cfg.states.map((s, i) => '<label><input type="checkbox" name="opstate" value="' + esc(s) + '" id="ops_' + i + '"' + ((co.operating_states || []).includes(s) ? ' checked' : '') + ' /> ' + esc(s) + '</label>').join('') + '</div></fieldset>';
      case 2: {
        const verified = co.owner_phone_verified && S.otpPhone === null;
        return '<h2 tabindex="-1">' + esc(t('step.2')) + '</h2>' +
          '<div class="row">' + field('o_name', t('f.owner_name'), text('o_name', co.owner_name, 'maxlength="100" autocomplete="name"')) +
          field('o_desig', t('f.designation'), text('o_desig', co.owner_designation, 'maxlength="80" placeholder="Owner, Director, Partner…"')) + '</div>' +
          field('o_email', t('f.email'), '<input id="o_email" type="email" maxlength="150" autocomplete="email" value="' + esc(co.owner_email) + '" />') +
          '<div class="vehicle"><label for="o_phone">' + esc(t('f.owner_mobile')) + '</label>' +
          (verified ? '<p><span class="ok">✔ ' + esc(t('f.verified')) + '</span> ' + esc(co.owner_mobile) + (S.data.application.identity_locked ? '' : ' <button type="button" class="btn btn-link" id="o_change">' + esc(t('f.change_number')) + '</button>') + '</p>'
            : '<input id="o_phone" type="tel" inputmode="numeric" maxlength="14" value="' + esc(S.otpPhone || '') + '" /><div class="actions" style="justify-content:flex-start;"><button type="button" class="btn btn-outline" id="o_send">' + esc(t('f.send_otp')) + '</button></div>' +
              '<div id="o_codeBox" hidden><label for="o_code">' + esc(t('f.otp')) + '</label><input id="o_code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" />' +
              '<div class="actions" style="justify-content:flex-start;"><button type="button" class="btn btn-primary" id="o_verify">' + esc(t('f.verify_otp')) + '</button></div><p class="hint" id="o_cool"></p></div>') + '</div>' +
          docRow(t('f.owner_photo'), 'owner_photo') +
          '<p class="hint">' + esc(t('f.owner_id_hint')) + '</p>' +
          '<div class="row">' + field('o_last4', t('f.id_last4'), text('o_last4', co.owner_id_last4, 'inputmode="numeric" maxlength="4"'), true) + '</div>' +
          docRow(t('f.owner_id'), 'owner_id_masked', { last4Field: 'o_last4' });
      }
      case 3: return '<h2 tabindex="-1">' + esc(t('step.3')) + '</h2>' +
        '<div class="row">' + field('b_gstin', t('f.gstin'), text('b_gstin', co.gstin, 'maxlength="15" autocapitalize="characters"'), true) +
        field('b_pan', t('f.pan'), text('b_pan', '', 'maxlength="10" autocapitalize="characters" autocomplete="off"') + (co.pan_masked ? '<div class="hint">' + esc(t('f.pan_saved', { m: co.pan_masked })) + '</div>' : '')) + '</div>' +
        field('b_years', t('f.years_agri'), '<input id="b_years" type="number" min="0" max="100" value="' + esc(co.years_in_agri_transport) + '" />') +
        '<fieldset style="border:0;padding:0;margin:12px 0 0;"><legend style="font-weight:600;font-size:14px;">' + esc(t('f.goods')) + '</legend><div class="checks">' +
        S.config.goods_types.map((g) => '<label><input type="checkbox" name="goods" value="' + esc(g.key) + '"' + ((co.goods_types || []).includes(g.key) ? ' checked' : '') + ' /> ' + esc(g.label) + '</label>').join('') + '</div></fieldset>' +
        (co.company_type !== 'proprietorship' ? docRow(t('f.reg_cert'), 'registration_certificate') : '') +
        docRow(t('f.transport_licence'), 'transport_licence', { optional: true }) +
        docRow(t('f.fleet_insurance_doc'), 'fleet_insurance', { optional: true });
      case 4: return '<h2 tabindex="-1">' + esc(t('step.4')) + '</h2>' +
        '<div class="row">' + field('k_office', t('f.office_phone'), '<input id="k_office" type="tel" inputmode="numeric" maxlength="14" value="' + esc((co.office_phone || '').replace('+91', '')) + '" />') +
        field('k_wa', t('f.whatsapp'), '<input id="k_wa" type="tel" inputmode="numeric" maxlength="14" value="' + esc((co.whatsapp_phone || '').replace('+91', '')) + '" />', true) + '</div>' +
        field('k_email', t('f.contact_email'), '<input id="k_email" type="email" maxlength="150" value="' + esc(co.contact_email) + '" />') +
        '<div class="row">' + field('k_sname', t('f.support_name'), text('k_sname', co.support_contact_name, 'maxlength="100"')) +
        field('k_sphone', t('f.support_phone'), '<input id="k_sphone" type="tel" inputmode="numeric" maxlength="14" value="' + esc((co.support_contact_phone || '').replace('+91', '')) + '" />') + '</div>' +
        field('k_web', t('f.website'), '<input id="k_web" type="url" maxlength="200" placeholder="https://" value="' + esc(co.website) + '" />', true);
      case 5: return fleetHtml();
      case 6: return vehiclesHtml();
      case 7: return driversHtml();
      case 8: {
        const p = co.payout || {};
        return '<h2 tabindex="-1">' + esc(t('step.8')) + '</h2>' +
          docRow(t('f.pan_card'), 'pan_card') + (co.gstin ? docRow(t('f.gst_cert'), 'gst_certificate') : '') +
          docRow(t('f.address_proof'), 'address_proof') +
          (co.company_type !== 'proprietorship' ? docRow(t('f.auth_letter'), 'authorisation_letter') : '') +
          '<h3 style="margin-top:18px;">' + esc(t('f.payout_title')) + '</h3><p class="hint">' + esc(t('f.payout_hint')) + '</p>' +
          field('p_upi', t('f.upi'), text('p_upi', p.upi_id, 'maxlength="80" autocomplete="off" placeholder="name@bank"')) +
          '<div class="row">' + field('p_holder', t('f.holder'), text('p_holder', p.account_holder, 'maxlength="120"'), true) +
          field('p_ifsc', t('f.ifsc'), text('p_ifsc', p.ifsc, 'maxlength="11" autocapitalize="characters"'), true) +
          field('p_last4', t('f.acc_last4'), text('p_last4', p.account_last4, 'inputmode="numeric" maxlength="4" autocomplete="off"'), true) + '</div>' +
          docRow(t('f.bank_proof'), 'bank_proof', { optional: true });
      }
      case 9: return reviewHtml();
    }
    return '';
  }

  function fleetHtml() {
    const co = c();
    if (!S.areas) S.areas = (co.service_districts && co.service_districts.length) ? co.service_districts.map((a) => Object.assign({}, a))
      : [{ state: co.state || 'Karnataka', district: co.district || '', pincodes: co.pincode ? [co.pincode] : [] }];
    const counts = co.vehicle_type_counts || {};
    return '<h2 tabindex="-1">' + esc(t('step.5')) + '</h2>' +
      '<div class="row">' + field('fl_total', t('f.total_vehicles'), '<input id="fl_total" type="number" min="1" max="10000" value="' + esc(co.total_vehicles_declared) + '" />') +
      field('fl_fridge', t('f.refrigerated_count'), '<input id="fl_fridge" type="number" min="0" max="10000" value="' + esc(co.refrigerated_count == null ? 0 : co.refrigerated_count) + '" />') + '</div>' +
      '<fieldset style="border:0;padding:0;margin:12px 0 0;"><legend style="font-weight:600;font-size:14px;">' + esc(t('f.type_counts')) + '</legend><div class="row">' +
      S.config.vehicle_types.map((vt) => '<div><label for="cnt_' + esc(vt.key) + '" style="font-weight:500;">' + esc(vt.label) + '</label><input id="cnt_' + esc(vt.key) + '" data-count="' + esc(vt.key) + '" type="number" min="0" max="10000" value="' + esc(counts[vt.key] || '') + '" /></div>').join('') + '</div></fieldset>' +
      '<h3 style="margin-top:16px;">' + esc(t('f.service_areas')) + '</h3>' +
      S.areas.map((a, i) => '<div class="vehicle"><div class="row">' +
        field('ar_state_' + i, t('f.area_state'), '<select id="ar_state_' + i + '">' + options(S.config.states, a.state) + '</select>') +
        field('ar_dist_' + i, t('f.area_district'), text('ar_dist_' + i, a.district, 'maxlength="80"')) + '</div>' +
        field('ar_pins_' + i, t('f.area_pins'), text('ar_pins_' + i, (a.pincodes || []).join(', '), 'inputmode="numeric"'), true) +
        (S.areas.length > 1 ? '<button type="button" class="btn btn-link" data-rm-area="' + i + '">' + esc(t('f.remove')) + '</button>' : '') + '</div>').join('') +
      '<button type="button" class="btn btn-outline" id="addArea">+ ' + esc(t('f.add_area')) + '</button>' +
      '<label class="check" style="margin-top:14px;"><input type="checkbox" id="fl_inter"' + (co.accepts_interstate ? ' checked' : '') + ' /> ' + esc(t('f.interstate')) + '</label>' +
      field('fl_ins', t('f.fleet_insurance'), text('fl_ins', co.fleet_insurance_details, 'maxlength="300"'), true) +
      '<div class="coming-soon" style="margin-top:14px;" aria-disabled="true">🗺️ ' + esc(t('f.map_soon')) + '</div>';
  }
  function readAreas() {
    S.areas = S.areas.map((a, i) => ({ state: val('ar_state_' + i), district: val('ar_dist_' + i),
      pincodes: val('ar_pins_' + i).split(/[\s,]+/).filter(Boolean) }));
    return S.areas;
  }

  function vehicleLabel(id) { const v = (S.data.vehicles || []).find((x) => x.id === id); return v ? v.registration_number : '—'; }
  function vehiclesHtml() {
    const vs = S.data.vehicles || [];
    const typeLabel = (k) => (S.config.vehicle_types.find((x) => x.key === k) || {}).label || k;
    const list = vs.map((v) => {
      if (S.editVehicle === v.id) return '<div class="vehicle">' + vehicleForm(v) + '</div>';
      const type = S.config.vehicle_types.find((x) => x.key === v.vehicle_type) || {};
      return '<div class="vehicle"><div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;"><div><strong>' + esc(v.registration_number) + '</strong> · ' + esc(typeLabel(v.vehicle_type)) +
        ' · ' + esc(v.capacity_kg) + ' kg ' + (v.status !== 'draft' ? badge(v.status === 'pending' ? 'submitted' : v.status) : '') +
        (v.status_reason ? '<div class="small bad">' + esc(v.status_reason) + '</div>' : '') + '</div>' +
        (v.status === 'approved' ? '' : '<div><button type="button" class="btn btn-link" data-edit-vehicle="' + esc(v.id) + '">' + esc(t('f.edit')) + '</button> <button type="button" class="btn btn-link" data-rm-vehicle="' + esc(v.id) + '">' + esc(t('f.remove')) + '</button></div>') + '</div>' +
        docRow(t('doc.rc'), 'rc', { ownerId: v.id }) + docRow(t('doc.insurance'), 'insurance', { ownerId: v.id }) +
        (type.requires_fitness === false ? '' : docRow(t('doc.fitness'), 'fitness', { ownerId: v.id })) +
        (type.requires_permit === false ? '' : docRow(t('doc.permit'), 'permit', { ownerId: v.id })) +
        ['front', 'back', 'side', 'loading'].map((side) => docRow(t('doc.photo_' + side), 'vehicle_photo', { ownerId: v.id, side })).join('') + '</div>';
    }).join('');
    const adding = S.editVehicle === 'new' || vs.length === 0;
    return '<h2 tabindex="-1">' + esc(t('step.6')) + '</h2>' + (vs.length ? '' : '<p class="muted">' + esc(t('f.no_vehicles')) + '</p>') + list +
      (adding ? '<div class="vehicle">' + vehicleForm(null) + '</div>' : '<button type="button" class="btn btn-outline" id="addVehicle">+ ' + esc(t('f.add_vehicle')) + '</button>');
  }
  function vehicleForm(v) {
    v = v || {};
    const f = (k) => 'vf_' + k;
    return '<div id="vehicleForm" data-id="' + esc(v.id || '') + '">' +
      '<div class="row">' + field(f('type'), t('f.vehicle_type'), '<select id="' + f('type') + '">' + options(S.config.vehicle_types, v.vehicle_type, '—') + '</select>') +
      field(f('reg'), t('f.reg'), text(f('reg'), v.registration_number, 'maxlength="16" autocapitalize="characters" placeholder="KA01AB1234"')) + '</div>' +
      '<div class="row">' + field(f('mm'), t('f.make_model'), text(f('mm'), v.make_model, 'maxlength="80"')) +
      field(f('year'), t('f.year'), '<input id="' + f('year') + '" type="number" min="1990" max="' + (new Date().getFullYear() + 1) + '" value="' + esc(v.year) + '" />') + '</div>' +
      '<div class="row">' + field(f('cap'), t('f.capacity'), '<input id="' + f('cap') + '" type="number" min="1" max="60000" value="' + esc(v.capacity_kg) + '" />') +
      field(f('body'), t('f.body'), '<select id="' + f('body') + '">' + options(S.config.body_types.map((b) => ({ key: b, label: b[0].toUpperCase() + b.slice(1) })), v.body_type, '—') + '</select>') +
      field(f('own'), t('f.ownership'), '<select id="' + f('own') + '">' + options([{ key: 'own', label: t('own.own') }, { key: 'leased', label: t('own.leased') }], v.ownership, '—') + '</select>') + '</div>' +
      '<label class="check" style="margin-top:10px;"><input type="checkbox" id="' + f('fridge') + '"' + (v.has_refrigeration ? ' checked' : '') + ' /> ' + esc(t('f.fridge')) + '</label>' +
      '<div class="row">' + field(f('rc'), t('f.rc_valid'), '<input id="' + f('rc') + '" type="date" value="' + esc(v.rc_valid_until) + '" />') +
      field(f('ins'), t('f.ins_exp'), '<input id="' + f('ins') + '" type="date" value="' + esc(v.insurance_expiry) + '" />') + '</div>' +
      '<div class="row"><div id="' + f('fitWrap') + '">' + field(f('fit'), t('f.fit_exp'), '<input id="' + f('fit') + '" type="date" value="' + esc(v.fitness_expiry) + '" />') + '</div>' +
      '<div id="' + f('perWrap') + '">' + field(f('per'), t('f.permit_exp'), '<input id="' + f('per') + '" type="date" value="' + esc(v.permit_expiry) + '" />') + '</div></div>' +
      '<div class="actions"><button type="button" class="btn btn-primary" id="saveVehicle">' + esc(t('f.save_vehicle')) + '</button>' +
      ((S.data.vehicles || []).length ? '<button type="button" class="btn btn-link" id="cancelVehicle">' + esc(t('f.cancel')) + '</button>' : '') + '</div></div>';
  }
  function syncVehicleType() {
    const sel = $('#vf_type'); if (!sel) return;
    const type = S.config.vehicle_types.find((x) => x.key === sel.value);
    $('#vf_fitWrap').hidden = !!type && !type.requires_fitness;
    $('#vf_perWrap').hidden = !!type && !type.requires_permit;
  }
  async function saveVehicle(card) {
    const id = $('#vehicleForm').dataset.id;
    const reg = norm(val('vf_reg'));
    if (!RE.reg.test(reg)) return clientError(card, t('err.reg'));
    const body = { vehicle_type: val('vf_type'), registration_number: reg, make_model: val('vf_mm'), year: num('vf_year'),
      capacity_kg: num('vf_cap'), body_type: val('vf_body'), ownership: val('vf_own'), has_refrigeration: $('#vf_fridge').checked,
      rc_valid_until: val('vf_rc'), insurance_expiry: val('vf_ins'), fitness_expiry: orNull(val('vf_fit')), permit_expiry: orNull(val('vf_per')) };
    if (!body.vehicle_type || !body.make_model || !body.year || !body.capacity_kg || !body.body_type || !body.ownership || !body.rc_valid_until || !body.insurance_expiry)
      return clientError(card, t('err.required'));
    S.data = await api(CO + '/me/vehicles' + (id ? '/' + encodeURIComponent(id) : ''), { method: id ? 'PUT' : 'POST', body });
    S.editVehicle = null; renderWizard(true);
  }

  function driversHtml() {
    const ds = S.data.drivers || [];
    const list = ds.map((d) => {
      if (S.editDriver === d.id) return '<div class="vehicle">' + driverForm(d) + '</div>';
      return '<div class="vehicle"><div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;"><div><strong>' + esc(d.full_name) + '</strong> · ' + esc(d.licence_number) +
        ' · ' + esc((d.licence_class || []).join(', ')) + ' · ' + esc(t('f.assigned_vehicle')) + ': ' + esc(d.assigned_vehicle_id ? vehicleLabel(d.assigned_vehicle_id) : t('f.none')) + ' ' +
        (d.status !== 'draft' ? badge(d.status === 'pending' ? 'submitted' : d.status) : '') + (d.status_reason ? '<div class="small bad">' + esc(d.status_reason) + '</div>' : '') + '</div>' +
        (d.status === 'approved' ? '' : '<div><button type="button" class="btn btn-link" data-edit-driver="' + esc(d.id) + '">' + esc(t('f.edit')) + '</button> <button type="button" class="btn btn-link" data-rm-driver="' + esc(d.id) + '">' + esc(t('f.remove')) + '</button></div>') + '</div>' +
        docRow(t('doc.licence_front'), 'driving_licence', { ownerId: d.id, side: 'front' }) + docRow(t('doc.licence_back'), 'driving_licence', { ownerId: d.id, side: 'back' }) + '</div>';
    }).join('');
    const adding = S.editDriver === 'new' || ds.length === 0;
    return '<h2 tabindex="-1">' + esc(t('step.7')) + '</h2>' + (ds.length ? '' : '<p class="muted">' + esc(t('f.no_drivers')) + '</p>') + list +
      (adding ? '<div class="vehicle">' + driverForm(null) + '</div>' : '<button type="button" class="btn btn-outline" id="addDriver">+ ' + esc(t('f.add_driver')) + '</button>');
  }
  function driverForm(d) {
    d = d || {};
    const f = (k) => 'df_' + k;
    const vehicles = (S.data.vehicles || []).map((v) => ({ key: v.id, label: v.registration_number }));
    return '<div id="driverForm" data-id="' + esc(d.id || '') + '">' +
      '<div class="row">' + field(f('name'), t('f.driver_name'), text(f('name'), d.full_name, 'maxlength="100"')) +
      field(f('mobile'), t('f.driver_mobile'), '<input id="' + f('mobile') + '" type="tel" inputmode="numeric" maxlength="14" value="' + esc((d.mobile || '').replace('+91', '')) + '" />') + '</div>' +
      '<div class="row">' + field(f('lic'), t('f.licence_no'), text(f('lic'), d.licence_number, 'maxlength="24" autocapitalize="characters"')) +
      field(f('exp'), t('f.licence_exp'), '<input id="' + f('exp') + '" type="date" value="' + esc(d.licence_expiry) + '" />') + '</div>' +
      '<fieldset style="border:0;padding:0;margin:12px 0 0;"><legend style="font-weight:600;font-size:14px;">' + esc(t('f.licence_class')) + '</legend><div class="checks">' +
      ['LMV', 'HMV', 'MCWG', 'TRANS', 'OTHER'].map((k) => '<label><input type="checkbox" name="licclass" value="' + k + '"' + ((d.licence_class || []).includes(k) ? ' checked' : '') + ' /> ' + k + '</label>').join('') + '</div></fieldset>' +
      field(f('veh'), t('f.assigned_vehicle'), '<select id="' + f('veh') + '">' + options(vehicles, d.assigned_vehicle_id, t('f.none')) + '</select>', true) +
      '<div class="actions"><button type="button" class="btn btn-primary" id="saveDriver">' + esc(t('f.save_driver')) + '</button>' +
      ((S.data.drivers || []).length ? '<button type="button" class="btn btn-link" id="cancelDriver">' + esc(t('f.cancel')) + '</button>' : '') + '</div></div>';
  }
  async function saveDriver(card) {
    const id = $('#driverForm').dataset.id;
    if (!RE.phone.test(norm(val('df_mobile')))) return clientError(card, t('err.phone'));
    const body = { full_name: val('df_name'), mobile: val('df_mobile'), licence_number: norm(val('df_lic')), licence_expiry: val('df_exp'),
      licence_class: $$('input[name=licclass]:checked').map((x) => x.value), assigned_vehicle_id: orNull(val('df_veh')) };
    if (!body.full_name || !body.licence_number || !body.licence_expiry || !body.licence_class.length) return clientError(card, t('err.required'));
    S.data = await api(CO + '/me/drivers' + (id ? '/' + encodeURIComponent(id) : ''), { method: id ? 'PUT' : 'POST', body });
    S.editDriver = null; renderWizard(true);
  }

  function reviewHtml() {
    const co = c(); const missing = S.data.missing || [];
    const row = (k, v) => '<tr><th scope="row">' + esc(k) + '</th><td>' + esc(v == null || v === '' ? '—' : v) + '</td></tr>';
    return '<h2 tabindex="-1">' + esc(t('step.9')) + '</h2>' +
      '<h3>' + esc(t('review.summary')) + '</h3><table class="plain">' +
      row(t('f.legal_name'), co.legal_name) + row(t('f.company_type'), co.company_type ? t('ct.' + co.company_type) : '') +
      row(t('f.district'), [co.district, co.state].filter(Boolean).join(', ')) + row(t('f.owner_name'), co.owner_name) +
      row(t('f.owner_mobile'), co.owner_mobile) + row(t('f.gstin'), co.gstin) + row(t('f.pan'), co.pan_masked) +
      row(t('step.6'), t('review.vehicles', { n: (S.data.vehicles || []).length })) + row(t('step.7'), t('review.drivers', { n: (S.data.drivers || []).length })) + '</table>' +
      (missing.length ? '<div class="alert alert-warn"><strong>' + esc(t('review.missing')) + '</strong><ul class="plain">' + missing.filter((m) => !/^Declaration/.test(m)).map((m) => '<li>' + esc(m) + '</li>').join('') + '</ul></div>'
                      : '<div class="alert alert-info">' + esc(t('review.ready')) + '</div>') +
      '<fieldset style="border:0;padding:0;margin:14px 0 0;display:grid;gap:10px;"><legend class="sr-only">Declaration</legend>' +
      '<label class="check"><input type="checkbox" id="cs_decl" /> ' + esc(t('consent.declaration')) + '</label>' +
      '<label class="check"><input type="checkbox" id="cs_terms" /> <span>' + esc(t('consent.terms')) + ' <a href="/terms" target="_blank" rel="noopener">/terms</a></span></label>' +
      '<label class="check"><input type="checkbox" id="cs_priv" /> <span>' + esc(t('consent.privacy')) + ' <a href="/privacy" target="_blank" rel="noopener">/privacy</a></span></label>' +
      '<label class="check"><input type="checkbox" id="cs_verify" /> ' + esc(t('consent.verification')) + '</label></fieldset>' +
      '<div class="form-error"></div><button type="button" class="btn btn-accent btn-block" id="submitApp" style="margin-top:14px;">' + esc(t('consent.submit')) + '</button>';
  }

  function bindStep(n) {
    const card = $('#stepCard');
    if (n === 2) {
      const send = $('#o_send');
      send && send.addEventListener('click', async () => {
        if (!RE.phone.test(norm(val('o_phone')))) return clientError(card, t('err.phone'));
        busy(send, true);
        try { S.otpPhone = val('o_phone'); await api(CO + '/me/owner/send-otp', { method: 'POST', body: { phone: S.otpPhone } });
          $('#o_codeBox').hidden = false; $('#o_code').focus(); startCooldown('#o_cool', '#o_send'); }
        catch (err) { showError(card, err); busy(send, false); }
      });
      const ver = $('#o_verify');
      ver && ver.addEventListener('click', async () => {
        busy(ver, true);
        try { S.data = await api(CO + '/me/owner/verify-otp', { method: 'POST', body: { phone: val('o_phone'), otp: val('o_code') } }); S.otpPhone = null; renderWizard(true); }
        catch (err) { showError(card, err); busy(ver, false); }
      });
      const ch = $('#o_change'); ch && ch.addEventListener('click', () => { S.otpPhone = ''; renderWizard(true); });
    }
    if (n === 5) {
      $('#addArea').addEventListener('click', () => { readAreas(); S.areas.push({ state: S.areas[0].state, district: '', pincodes: [] }); renderWizard(true); });
      $$('[data-rm-area]').forEach((b) => b.addEventListener('click', () => { readAreas(); S.areas.splice(Number(b.dataset.rmArea), 1); renderWizard(true); }));
    }
    if (n === 6) {
      const add = $('#addVehicle'); add && add.addEventListener('click', () => { S.editVehicle = 'new'; renderWizard(true); });
      $$('[data-edit-vehicle]').forEach((b) => b.addEventListener('click', () => { S.editVehicle = b.dataset.editVehicle; renderWizard(true); }));
      $$('[data-rm-vehicle]').forEach((b) => b.addEventListener('click', async () => {
        if (!confirm(t('f.remove') + ' ' + vehicleLabel(b.dataset.rmVehicle) + '?')) return;
        try { S.data = await api(CO + '/me/vehicles/' + encodeURIComponent(b.dataset.rmVehicle), { method: 'DELETE' }); renderWizard(true); } catch (err) { showError(card, err); }
      }));
      const sv = $('#saveVehicle'); sv && sv.addEventListener('click', async () => { busy(sv, true); try { await saveVehicle(card); } catch (err) { showError(card, err); } busy(sv, false); });
      const cv = $('#cancelVehicle'); cv && cv.addEventListener('click', () => { S.editVehicle = null; renderWizard(true); });
      const ty = $('#vf_type'); ty && (ty.addEventListener('change', syncVehicleType), syncVehicleType());
    }
    if (n === 7) {
      const add = $('#addDriver'); add && add.addEventListener('click', () => { S.editDriver = 'new'; renderWizard(true); });
      $$('[data-edit-driver]').forEach((b) => b.addEventListener('click', () => { S.editDriver = b.dataset.editDriver; renderWizard(true); }));
      $$('[data-rm-driver]').forEach((b) => b.addEventListener('click', async () => {
        if (!confirm(t('f.remove') + '?')) return;
        try { S.data = await api(CO + '/me/drivers/' + encodeURIComponent(b.dataset.rmDriver), { method: 'DELETE' }); renderWizard(true); } catch (err) { showError(card, err); }
      }));
      const sd = $('#saveDriver'); sd && sd.addEventListener('click', async () => { busy(sd, true); try { await saveDriver(card); } catch (err) { showError(card, err); } busy(sd, false); });
      const cd = $('#cancelDriver'); cd && cd.addEventListener('click', () => { S.editDriver = null; renderWizard(true); });
    }
    if (n === 9) {
      const submit = $('#submitApp');
      submit.addEventListener('click', async () => {
        if (!['cs_decl', 'cs_terms', 'cs_priv', 'cs_verify'].every((id) => $('#' + id).checked)) return clientError(card, t('err.required'));
        busy(submit, true);
        try {
          await api(CO + '/me/consent', { method: 'POST', body: { declaration_true: true, accept_terms: true, accept_privacy: true,
            verification_consent: true, consent_version: S.config.consent_version, language: I.lang } });
          S.data = await api(CO + '/me/submit', { method: 'POST' });
          history.replaceState(null, '', '/logistics/register/company#submitted');
          renderSubmitted();
        } catch (err) { showError(card, err); busy(submit, false); }
      });
    }
  }

  async function saveStep(n, card) {
    if (n === 1) {
      if (!RE.pin.test(val('c_pin'))) return clientError(card, t('err.pin')), false;
      S.data = await api(CO + '/me/company', { method: 'PUT', body: { legal_name: val('c_legal'), trade_name: orNull(val('c_trade')),
        company_type: val('c_type'), year_established: num('c_year'), address: val('c_addr'), taluk: orNull(val('c_taluk')),
        district: val('c_dist'), state: val('c_state'), pincode: val('c_pin'),
        operating_states: $$('input[name=opstate]:checked').map((x) => x.value) } });
    } else if (n === 2) {
      S.data = await api(CO + '/me/owner', { method: 'PUT', body: { owner_name: val('o_name'), designation: val('o_desig'), email: val('o_email') } });
    } else if (n === 3) {
      const gstin = norm(val('b_gstin')); const pan = norm(val('b_pan'));
      if (gstin && !RE.gstin.test(gstin)) return clientError(card, t('err.gstin')), false;
      if (pan && !RE.pan.test(pan)) return clientError(card, t('err.pan')), false;
      S.data = await api(CO + '/me/business', { method: 'PUT', body: { gstin: orNull(gstin), pan: orNull(pan),
        years_in_agri_transport: num('b_years'), goods_types: $$('input[name=goods]:checked').map((x) => x.value) } });
    } else if (n === 4) {
      S.data = await api(CO + '/me/contact', { method: 'PUT', body: { office_phone: val('k_office'), whatsapp_phone: orNull(val('k_wa')),
        email: val('k_email'), support_contact_name: val('k_sname'), support_contact_phone: val('k_sphone'), website: orNull(val('k_web')) } });
    } else if (n === 5) {
      const counts = {};
      $$('[data-count]').forEach((el) => { if (el.value !== '' && Number(el.value) > 0) counts[el.dataset.count] = Number(el.value); });
      const areas = readAreas();
      if (areas.some((a) => a.pincodes.some((p) => !RE.pin.test(p)))) return clientError(card, t('err.pin')), false;
      S.data = await api(CO + '/me/fleet', { method: 'PUT', body: { total_vehicles: num('fl_total'), vehicle_type_counts: counts,
        refrigerated_count: num('fl_fridge') || 0, service_districts: areas, accepts_interstate: $('#fl_inter').checked,
        fleet_insurance_details: orNull(val('fl_ins')) } });
    } else if (n === 8) {
      S.data = await api(CO + '/me/payout', { method: 'PUT', body: { upi_id: orNull(val('p_upi')), account_holder: orNull(val('p_holder')),
        ifsc: orNull(val('p_ifsc').toUpperCase()), account_last4: orNull(val('p_last4')) } });
    }
    return true;
  }

  // ── confirmation ──────────────────────────────────────────────────────────
  function appIdBlock(ref) {
    return '<div class="app-id"><div class="small muted">' + esc(t('done.app_id')) + '</div><div class="app-id-row"><strong id="appRef">' + esc(ref) +
      '</strong><button type="button" class="btn btn-outline" data-copy="' + esc(ref) + '">' + esc(t('done.copy')) + '</button></div></div>';
  }
  function bindCopy() {
    $$('[data-copy]').forEach((b) => b.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy); } catch (_) {
        const r = document.createRange(); r.selectNodeContents(b.previousElementSibling); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
      }
      b.textContent = t('done.copied'); announce(t('done.copied'));
    }));
  }
  function renderSubmitted() {
    const a = S.data.application; const co = c();
    app.innerHTML =
      '<section class="card done" style="margin-top:22px;"><div class="done-icon" aria-hidden="true">✔</div>' +
      '<h1>' + esc(t('done.title')) + '</h1><p>' + esc(t('done.body')) + '</p>' + appIdBlock(a.application_id) +
      '<div class="actions" style="justify-content:flex-start;"><a class="btn btn-primary" data-nav href="/logistics/application">' + esc(t('done.track')) + '</a></div></section>' +
      '<section class="card"><h2>' + esc(t('done.soon_title')) + '</h2><p>' + esc(t('done.soon_body')) + '</p>' +
      '<label class="check"><input type="checkbox" id="notifyLaunch" /> ' + esc(t('done.notify')) + '</label><div class="small" id="notifyMsg" aria-live="polite"></div></section>';
    bindCopy();
    const nb = $('#notifyLaunch');
    nb.addEventListener('change', async () => {
      if (!nb.checked) return;
      try { await api('/drivers/waitlist', { method: 'POST', body: { wants: 'driver', name: co.legal_name, phone: co.owner_mobile, district: co.district, state: co.state } });
        $('#notifyMsg').innerHTML = '<span class="ok">' + esc(t('done.notified')) + '</span>'; nb.disabled = true; }
      catch (err) { nb.checked = false; $('#notifyMsg').innerHTML = '<span class="bad">' + esc(err.message) + '</span>'; }
    });
    app.focus({ preventScroll: true });
  }

  // ── /logistics/application ───────────────────────────────────────────────
  const ACTION_LABEL = { 'company.submitted': 'Submitted', 'company.withdrawn': 'Withdrawn', 'company.decision.start_review': 'Review started',
    'company.decision.request_documents': 'Documents requested', 'company.decision.approve': 'Approved', 'company.decision.reject': 'Rejected',
    'company.decision.suspend': 'Suspended', 'company.decision.reinstate': 'Reinstated' };
  async function renderStatus() {
    document.title = 'My logistics application — Agro AI';
    if (!token()) return nav('/logistics/partner-login?next=%2Flogistics%2Fapplication');
    const [drv, comp, notes] = await Promise.all([
      api('/drivers/me').catch(() => ({ profile: null })),
      api(CO + '/me'),
      api(CO + '/me/notifications').then((r) => (r && r.notifications) || []).catch(() => []),
    ]);
    S.data = comp.application ? comp : null;
    const cards = [];
    if (drv.profile) {
      const p = drv.profile;
      cards.push('<section class="card"><h2>' + esc(t('status.driver_card')) + '</h2><p>' + badge(p.status) + '</p>' +
        (p.application_ref ? appIdBlock(p.application_ref) : '') +
        (p.status_reason ? '<div class="alert alert-warn"><strong>' + esc(t('status.reason')) + ':</strong> ' + esc(p.status_reason) + '</div>' : '') +
        (p.status === 'approved' ? '<div class="alert alert-info">' + esc(t('status.approved_note')) + '</div>' : '') +
        '<div class="actions" style="justify-content:flex-start;"><a class="btn btn-primary" href="/drive#/status">' + esc(t('status.open_driver')) + '</a></div></section>');
    }
    if (comp.application) {
      const a = comp.application;
      const actions = [];
      if (a.status === 'draft') actions.push('<a class="btn btn-primary" data-nav href="/logistics/register/company">' + esc(t('status.continue')) + '</a>');
      if (a.status === 'documents_required') actions.push('<a class="btn btn-accent" data-nav href="/logistics/register/company">' + esc(t('status.update_docs')) + '</a>');
      if (a.status === 'rejected') actions.push('<a class="btn btn-accent" data-nav href="/logistics/register/company">' + esc(t('status.reapply')) + '</a>');
      if (['pending', 'under_review', 'documents_required'].includes(a.status)) actions.push('<button class="btn btn-outline" id="withdraw">' + esc(t('status.withdraw')) + '</button>');
      const docLabel = (d) => d.doc_type.replace(/_/g, ' ') + (d.side ? ' (' + d.side + ')' : '') + (d.owner_kind === 'vehicle' ? ' — ' + vehicleLabel(d.owner_id) : '');
      const attention = (comp.documents || []).filter((d) => d.status === 'rejected');
      const docs = (comp.documents || []).map((d) => '<tr><td>' + esc(docLabel(d)) + '</td><td>' + badge(d.status === 'pending' ? 'submitted' : d.status) +
        (d.rejection_reason ? '<div class="small bad">' + esc(d.rejection_reason) + '</div>' : '') + '</td></tr>').join('');
      const timeline = (comp.timeline || []).map((e) => '<li><strong>' + esc(ACTION_LABEL[e.action] || e.action) + '</strong><div class="small muted">' + esc(new Date(e.at).toLocaleString()) + '</div>' + (e.reason ? '<div class="small">' + esc(e.reason) + '</div>' : '') + '</li>').join('');
      cards.push('<section class="card"><h2>' + esc(t('status.company_card')) + (comp.company.legal_name ? ' — ' + esc(comp.company.legal_name) : '') + '</h2><p>' + badge(a.status) + '</p>' +
        (a.status !== 'draft' ? appIdBlock(a.application_id) : '') +
        (a.status_reason && a.status !== 'draft' ? '<div class="alert alert-warn"><strong>' + esc(t('status.reason')) + ':</strong> ' + esc(a.status_reason) + '</div>' : '') +
        (a.status === 'approved' ? '<div class="alert alert-info">' + esc(t('status.approved_note')) + '</div>' : '') +
        '<div class="form-error"></div><div class="actions" style="justify-content:flex-start;">' + actions.join('') + '</div></section>' +
        (attention.length ? '<section class="card"><h2>' + esc(t('status.needs_attention')) + '</h2><ul class="plain">' + attention.map((d) => '<li class="bad">' + esc(docLabel(d)) + ': ' + esc(d.rejection_reason || '') + '</li>').join('') + '</ul></section>' : '') +
        '<section class="card"><h2>' + esc(t('status.fleet')) + '</h2><ul class="plain">' +
        (comp.vehicles || []).map((v) => '<li>' + esc(v.registration_number) + ' ' + badge(v.status === 'pending' ? 'submitted' : v.status) + (v.status_reason ? ' <span class="small bad">' + esc(v.status_reason) + '</span>' : '') + '</li>').join('') +
        (comp.drivers || []).map((d) => '<li>' + esc(d.full_name) + ' ' + badge(d.status === 'pending' ? 'submitted' : d.status) + (d.status_reason ? ' <span class="small bad">' + esc(d.status_reason) + '</span>' : '') + '</li>').join('') + '</ul></section>' +
        (docs ? '<section class="card"><h2>' + esc(t('status.documents')) + '</h2><table class="plain"><tbody>' + docs + '</tbody></table></section>' : '') +
        (timeline ? '<section class="card"><h2>' + esc(t('status.timeline')) + '</h2><ul class="timeline">' + timeline + '</ul></section>' : '') +
        '<section class="card"><button class="btn btn-danger" id="deleteCompany">' + esc(t('status.delete')) + '</button> <a class="btn btn-link" href="/delete-account">Delete my whole Agro AI account</a></section>');
    }
    if (!cards.length) {
      cards.push('<section class="card"><p>' + esc(t('status.none')) + '</p><div class="actions" style="justify-content:flex-start;">' +
        '<a class="btn btn-accent" href="/logistics/register/driver">' + esc(t('status.start_driver')) + '</a>' +
        '<a class="btn btn-primary" data-nav href="/logistics/register/company">' + esc(t('status.start_company')) + '</a></div></section>');
    }
    app.innerHTML = '<h1 style="margin-top:22px;">' + esc(t('status.title')) + '</h1>' + cards.join('') +
      '<section class="card"><h2>' + esc(t('status.notifications')) + '</h2>' + (notes.length ? '<ul class="timeline">' + notes.map((n) => '<li><strong>' + esc(n.title) + '</strong>' + (n.body ? '<div class="small">' + esc(n.body) + '</div>' : '') + '<div class="small muted">' + esc(new Date(n.at).toLocaleString()) + '</div></li>').join('') + '</ul>' : '<p class="muted">' + esc(t('status.none_yet')) + '</p>') + '</section>';
    bindCopy();
    const w = $('#withdraw');
    w && w.addEventListener('click', async () => {
      if (!confirm(t('status.withdraw_confirm'))) return;
      try { await api(CO + '/me/withdraw', { method: 'POST' }); renderStatus(); } catch (err) { showError(w.closest('.card'), err); }
    });
    const del = $('#deleteCompany');
    del && del.addEventListener('click', async () => {
      if (prompt(t('status.delete_confirm')) !== 'DELETE') return;
      try { await api(CO + '/me', { method: 'DELETE', body: { confirm: 'DELETE' } }); renderStatus(); } catch (err) { showError(del.closest('.card'), err); }
    });
    app.focus({ preventScroll: true });
  }

  render();
})();
