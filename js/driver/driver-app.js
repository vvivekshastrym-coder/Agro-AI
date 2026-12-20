// Agro AI — Drive with Agro AI: landing, registration wizard and status page.
// Framework-free so the same file runs on agroai.live/drive and inside the Capacitor app.
// The server enforces every rule; checks here are only for faster feedback.
(function () {
  'use strict';
  const t = window.AgroDriverI18n.t;
  const API = (window.AGRO_API_BASE || '') + '/api';
  const app = document.getElementById('app');
  const live = document.getElementById('live');
  const MAX_MB = 5;
  const isNative = Boolean(window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform());

  const S = { config: null, data: null, step: 1, editingVehicle: null, areas: null, otpCooldownUntil: 0 };

  // ── utilities ─────────────────────────────────────────────────────────────
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const announce = (msg) => { live.textContent = ''; setTimeout(() => { live.textContent = msg; }, 30); };
  // Same session as the main site (agroToken is set by agroai.live sign-in, Google or phone OTP).
  // A farmer signed in on the main site keeps the token in the saved session (agroAiSession); read it too so the form opens
  // directly instead of detouring through /login. Ignored once the server has rejected the token on this page.
  let rejected = false;
  const mainSiteToken = () => { try { if (rejected) return ''; const s = JSON.parse(localStorage.getItem('agroAiSession') || 'null'); return (s && s.signedIn && !s.isGuest && s.token) ? s.token : ''; } catch (_) { return ''; } };
  const token = () => { try { return localStorage.getItem('agro_access_token') || localStorage.getItem('agroToken') || localStorage.getItem('sb-access-token') || mainSiteToken(); } catch (_) { return ''; } };
  const setToken = (v) => { try { localStorage.setItem('agro_access_token', v); } catch (_) {} };
  const clearToken = () => { rejected = true; try { ['agro_access_token', 'sb-access-token', 'agroToken'].forEach((k) => localStorage.removeItem(k)); } catch (_) {} };
  try { const lang = localStorage.getItem('agroAiLang'); if (lang) window.AgroDriverI18n.use(lang); } catch (_) {}
  // Served at /logistics/register/driver too: open the wizard there.
  if (!location.hash && /^\/logistics\/register\/driver\/?$/.test(location.pathname)) history.replaceState(null, '', location.pathname + '#/apply');

  class ApiError extends Error {
    constructor(status, payload) {
      const e = (payload && payload.detail && (payload.detail.error || payload.detail)) || {};
      super(typeof e === 'string' ? e : (e.message || t('err.generic')));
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
    try { res = await fetch(API + path, { method: opts.method || 'GET', headers, body, cache: 'no-store' }); }
    catch (_) { throw new ApiError(0, { detail: { error: { message: t('err.network') } } }); }
    let data = null;
    try { data = await res.json(); } catch (_) {}
    if (res.status === 401) { clearToken(); S.authFailed = true; }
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
  function busy(btn, on) { if (btn) { btn.disabled = on; btn.setAttribute('aria-busy', on ? 'true' : 'false'); } }
  const statusLabel = (s) => t('status.' + s);
  const badge = (s) => '<span class="badge b-' + esc(s) + '">' + esc(statusLabel(s) || s) + '</span>';
  const options = (items, selected, placeholder) =>
    (placeholder ? '<option value="">' + esc(placeholder) + '</option>' : '') +
    items.map((it) => { const v = typeof it === 'string' ? it : it.key; const l = typeof it === 'string' ? it : it.label;
      return '<option value="' + esc(v) + '"' + (v === selected ? ' selected' : '') + '>' + esc(l) + '</option>'; }).join('');
  const val = (id) => { const el = document.getElementById(id); return el ? el.value.trim() : ''; };
  const orNull = (v) => (v === '' ? null : v);

  // ── routing ───────────────────────────────────────────────────────────────
  function go(route) { if (location.hash !== route) location.hash = route; else render(); }
  window.addEventListener('hashchange', render);

  function renderNav() {
    const nav = document.getElementById('topNav');
    if (!token()) { nav.innerHTML = '<a href="#/signin">' + esc(t('nav.signin')) + '</a>'; return; }
    nav.innerHTML = '<a href="#/status">' + esc(t('nav.status')) + '</a> <button type="button" id="signOut">' + esc(t('nav.signout')) + '</button>';
    $('#signOut').addEventListener('click', () => { clearToken(); try { localStorage.removeItem('agroAiSession'); } catch (_) {} S.data = null; go('#/'); });
  }

  async function ensureConfig() { if (!S.config) S.config = await api('/drivers/config'); return S.config; }
  async function loadMe() { S.data = await api('/drivers/me'); return S.data; }

  async function render() {
    renderNav();
    const route = location.hash || '#/';
    try {
      await ensureConfig();
      if (route.startsWith('#/signin')) return renderSignin();
      if (route.startsWith('#/apply') || route.startsWith('#/status') || route.startsWith('#/submitted')) {
        if (!token()) { S.returnTo = route; return go('#/signin'); }
        await loadMe();
        if (!S.data.profile) {
          if (route.startsWith('#/status')) return renderLanding();
          S.data = await api('/drivers/me/start', { method: 'POST' });
        }
        if (route.startsWith('#/submitted')) return renderSubmitted();
        return route.startsWith('#/apply') ? renderWizard() : renderStatus();
      }
      return renderLanding();
    } catch (err) {
      if (err.status === 401) return go('#/signin');
      app.innerHTML = errorBox(err) + '<button class="btn btn-outline" id="retry">Retry</button>';
      $('#retry').addEventListener('click', render);
    }
  }

  // ── landing ───────────────────────────────────────────────────────────────
  function renderLanding() {
    const docs = t('landing.docs'); const faq = t('landing.faq');
    const hasApp = token() && S.data && S.data.profile;
    app.innerHTML =
      '<section class="hero"><span class="pill">' + esc(t('landing.pill')) + '</span>' +
      '<h1>' + esc(t('landing.title')) + '</h1><p>' + esc(t('landing.lead')) + '</p>' +
      '<p class="muted small">' + esc(t('landing.app_note')) + '</p>' +
      '<a class="btn btn-accent" href="#/apply">' + esc(hasApp ? t('landing.cta_continue') : t('landing.cta')) + '</a></section>' +
      '<section class="card"><h2>' + esc(t('landing.steps_title')) + '</h2><ol class="steps-list">' +
      ['landing.step1', 'landing.step2', 'landing.step3', 'landing.step4'].map((k) => '<li>' + esc(t(k)) + '</li>').join('') + '</ol></section>' +
      '<section class="card"><h2>' + esc(t('landing.docs_title')) + '</h2><ul class="plain">' + docs.map((d) => '<li>' + esc(d) + '</li>').join('') + '</ul></section>' +
      '<section class="card"><h2>' + esc(t('landing.faq_title')) + '</h2>' +
      faq.map(([q, a]) => '<details><summary>' + esc(q) + '</summary><p>' + esc(a) + '</p></details>').join('') + '</section>' +
      '<p><a class="btn btn-primary btn-block" href="#/apply">' + esc(t('landing.cta')) + '</a></p>';
    app.focus({ preventScroll: true });
  }

  // ── sign in (phone OTP) ───────────────────────────────────────────────────
  function renderSignin() {
    if (token() && !S.authFailed) return go('#/apply');
    // On the web, drivers sign in on the main login screen (Driver variant); the app keeps this form.
    if (!isNative) {
      try { ['agro_access_token', 'sb-access-token', 'agroToken'].forEach((k) => localStorage.removeItem(k)); } catch (_) {}
      const next = /^#\/status/.test(S.returnTo || '') ? '/logistics/application' : '';
      const query = '?as=driver&reason=signin' + (next ? '&next=' + encodeURIComponent(next) : '');
      return location.replace('/login' + query);
    }
    app.innerHTML =
      '<section class="card"><h2>' + esc(t('signin.title')) + '</h2><p class="muted">' + esc(t('signin.lead')) + '</p>' +
      '<div class="form-error" aria-live="assertive"></div>' +
      '<div role="tablist" aria-label="Verification method" style="display:grid;grid-template-columns:1fr 1fr;gap:6px;background:#F5EFE0;padding:4px;border-radius:12px;margin:12px 0;">' +
      '<button type="button" role="tab" id="si_tab_mob" aria-selected="true" class="btn btn-primary" style="margin:0;">Verify with Mobile (OTP)</button>' +
      '<button type="button" role="tab" id="si_tab_eml" aria-selected="false" class="btn btn-outline" style="margin:0;">Verify with Email (OTP)</button></div>' +
      '<div id="si_mob_panel"><label for="si_phone">' + esc(t('signin.phone')) + '</label><input id="si_phone" type="tel" inputmode="numeric" autocomplete="tel-national" maxlength="15" placeholder="98765 43210" />' +
      '<div class="actions"><button class="btn btn-primary" id="si_send">' + esc(t('signin.send')) + '</button></div></div>' +
      '<div id="si_eml_panel" hidden><label for="si_email">Email address</label><input id="si_email" type="email" autocomplete="email" maxlength="254" placeholder="you@example.com" />' +
      '<div class="actions"><button class="btn btn-primary" id="si_send_eml">Send OTP</button></div></div>' +
      '<div id="si_codeBox" hidden><label for="si_code">' + esc(t('signin.code')) + '</label>' +
      '<input id="si_code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" />' +
      '<div class="actions"><button class="btn btn-primary" id="si_verify">' + esc(t('signin.verify')) + '</button></div>' +
      '<p class="hint" id="si_cool"></p></div>' +
      '<p class="muted small" style="margin-top:16px;">' + esc(t('signin.google')) + '</p></section>';
    const card = $('.card', app);
    let siMode = 'mobile';
    const switchSiTab = (m) => {
      siMode = m;
      $('#si_mob_panel').hidden = m !== 'mobile';
      $('#si_eml_panel').hidden = m !== 'email';
      $('#si_codeBox').hidden = true;
      $('#si_tab_mob').className = m === 'mobile' ? 'btn btn-primary' : 'btn btn-outline';
      $('#si_tab_eml').className = m === 'email' ? 'btn btn-primary' : 'btn btn-outline';
      $('#si_tab_mob').setAttribute('aria-selected', String(m === 'mobile'));
      $('#si_tab_eml').setAttribute('aria-selected', String(m === 'email'));
      $('.form-error', card).innerHTML = '';
    };
    $('#si_tab_mob').addEventListener('click', () => switchSiTab('mobile'));
    $('#si_tab_eml').addEventListener('click', () => switchSiTab('email'));
    $('#si_send').addEventListener('click', async (e) => {
      busy(e.target, true);
      try {
        if (window.AgroOtp && await window.AgroOtp.use(val('si_phone'),
          (code) => { $('#si_codeBox').hidden = false; $('#si_code').value = code; $('#si_verify').click(); },
          (msg) => showError(card, new Error(msg)))) return;
        await api('/auth/phone-otp/send', { method: 'POST', body: { phone: val('si_phone'), role: 'driver' } });
        $('#si_codeBox').hidden = false; $('#si_code').focus(); $('.form-error', card).innerHTML = '';
        cooldown('#si_cool');
      } catch (err) {
        if (err.status >= 500) {
          $('.form-error', card).innerHTML = '<div class="alert alert-error" role="alert">We couldn\'t send an SMS right now. Verify with your email instead. <button type="button" class="btn btn-outline" id="si_fallback_eml" style="margin-top:8px;">Verify with Email (OTP)</button></div>';
          $('#si_fallback_eml').addEventListener('click', () => { switchSiTab('email'); $('#si_email').focus(); });
        } else { showError(card, err); }
      } finally { busy(e.target, false); }
    });
    $('#si_send_eml').addEventListener('click', async (e) => {
      busy(e.target, true);
      try {
        await api('/auth/email-otp/send', { method: 'POST', body: { email: val('si_email'), role: 'driver' } });
        $('#si_codeBox').hidden = false; $('#si_code').focus(); $('.form-error', card).innerHTML = '';
        cooldown('#si_cool');
      } catch (err) { showError(card, err); } finally { busy(e.target, false); }
    });
    $('#si_verify').addEventListener('click', async (e) => {
      busy(e.target, true);
      try {
        const r = siMode === 'email'
          ? await api('/auth/email-otp/verify', { method: 'POST', body: { email: val('si_email'), otp: val('si_code'), role: 'driver' } })
          : await api('/auth/phone-otp/verify', { method: 'POST', body: { phone: val('si_phone'), otp: val('si_code'), role: 'driver' } });
        setToken(r.access_token);
        try { localStorage.setItem('agroToken', r.access_token); } catch (_) {}
        go('#/apply');
      } catch (err) { showError(card, err); } finally { busy(e.target, false); }
    });
  }
  function cooldown(sel) {
    S.otpCooldownUntil = Date.now() + 60000;
    const tick = () => { const el = $(sel); if (!el) return; const s = Math.ceil((S.otpCooldownUntil - Date.now()) / 1000);
      el.textContent = s > 0 ? t('signin.resend_in', { s }) : ''; if (s > 0) setTimeout(tick, 1000); };
    tick();
  }

  // ── documents ─────────────────────────────────────────────────────────────
  function findDoc(type, vehicleId, side) {
    const docs = (S.data && S.data.documents) || [];
    for (let i = docs.length - 1; i >= 0; i--) {
      const d = docs[i];
      if (d.doc_type === type && (d.vehicle_id || null) === (vehicleId || null) && (!side || d.side === side)) return d;
    }
    return null;
  }
  function docRow(label, type, opts = {}) {
    const d = findDoc(type, opts.vehicleId, opts.side);
    const photoOnly = type === 'profile_photo' || type === 'vehicle_photo';
    const id = 'up_' + type + '_' + (opts.vehicleId || 'x') + '_' + (opts.side || 'x');
    const st = d ? '<span class="badge b-' + esc(d.status) + '">' + esc(d.status === 'pending' ? 'Uploaded' : d.status === 'approved' ? 'Verified' : 'Rejected') + '</span>' : '<span class="muted small">' + esc(t('doc.none')) + '</span>';
    const reason = d && d.status === 'rejected' && d.rejection_reason ? '<div class="small bad">' + esc(d.rejection_reason) + '</div>' : '';
    return '<div class="doc"><div><div class="doc-name">' + esc(label) + (opts.optional ? ' <span class="opt muted small">' + esc(t('f.optional')) + '</span>' : '') + '</div>' + st + reason + '<div class="small" id="' + id + '_msg" aria-live="polite"></div></div>' +
      '<div class="doc-actions">' +
      (d ? '<button type="button" class="btn btn-link" data-view="' + esc(d.id) + '">' + esc(t('doc.view')) + '</button>' : '') +
      (isNative && window.Capacitor.Plugins && window.Capacitor.Plugins.Camera ? '<button type="button" class="btn btn-outline" data-camera="' + id + '">' + esc(t('doc.camera')) + '</button>' : '') +
      '<label class="btn btn-outline" for="' + id + '" style="margin:0;">' + esc(d ? t('doc.replace') : t('doc.upload')) + '</label>' +
      '<input class="sr-only" type="file" id="' + id + '" accept="' + (photoOnly ? 'image/jpeg,image/png,image/webp' : 'image/jpeg,image/png,image/webp,application/pdf') + '"' +
      ' data-type="' + esc(type) + '" data-vehicle="' + esc(opts.vehicleId || '') + '" data-side="' + esc(opts.side || '') + '"' +
      (opts.expiryField ? ' data-expiry-field="' + esc(opts.expiryField) + '"' : '') + (opts.last4Field ? ' data-last4-field="' + esc(opts.last4Field) + '"' : '') + ' />' +
      '</div></div>';
  }
  function bindDocs(root) {
    $$('input[type=file][data-type]', root).forEach((input) => input.addEventListener('change', () => {
      const f = input.files && input.files[0]; if (f) uploadFile(input, f);
    }));
    $$('[data-view]', root).forEach((b) => b.addEventListener('click', () => viewDoc(b.getAttribute('data-view'))));
    $$('[data-camera]', root).forEach((b) => b.addEventListener('click', async () => {
      const input = document.getElementById(b.getAttribute('data-camera'));
      try {
        const photo = await window.Capacitor.Plugins.Camera.getPhoto({ quality: 85, resultType: 'base64', source: 'CAMERA', correctOrientation: true });
        const bytes = Uint8Array.from(atob(photo.base64String), (c) => c.charCodeAt(0));
        uploadFile(input, new File([bytes], 'camera.' + (photo.format || 'jpeg'), { type: 'image/' + (photo.format || 'jpeg') }));
      } catch (_) { /* user cancelled */ }
    }));
  }
  async function uploadFile(input, file) {
    const msg = document.getElementById(input.id + '_msg');
    if (file.size > MAX_MB * 1024 * 1024) { msg.innerHTML = '<span class="bad">' + esc(t('doc.too_big')) + '</span>'; return; }
    msg.textContent = t('doc.uploading');
    const fd = new FormData();
    fd.append('file', file); fd.append('doc_type', input.dataset.type);
    if (input.dataset.vehicle) fd.append('vehicle_id', input.dataset.vehicle);
    if (input.dataset.side) fd.append('side', input.dataset.side);
    if (input.dataset.expiryField && val(input.dataset.expiryField)) fd.append('expiry_date', val(input.dataset.expiryField));
    if (input.dataset.last4Field && val(input.dataset.last4Field)) fd.append('last4', val(input.dataset.last4Field));
    try {
      const r = await api('/drivers/me/documents', { method: 'POST', body: fd });
      S.data = r.application; announce(t('wizard.saved'));
      renderWizard(true);
    } catch (err) { msg.innerHTML = '<span class="bad">' + esc(err.message) + '</span>'; input.value = ''; }
  }
  async function viewDoc(id) {
    const w = window.open('', '_blank', 'noopener');
    try {
      const r = await api('/drivers/me/documents/' + encodeURIComponent(id) + '/view');
      if (w) w.location.href = r.url; else window.open(r.url, '_blank', 'noopener');
    } catch (err) { if (w) w.close(); alert(err.message); }
  }

  // ── wizard ────────────────────────────────────────────────────────────────
  function firstIncompleteStep() {
    const miss = (S.data.checklist || []).filter((i) => !i.done);
    return miss.length ? Math.min.apply(null, miss.map((i) => i.step)) : 6;
  }
  function renderWizard(keepStep) {
    const p = S.data.profile;
    if (!p.editable) return go('#/status');
    if (!keepStep && !S._wizardInit) { S.step = firstIncompleteStep(); S._wizardInit = true; }
    const bars = [1, 2, 3, 4, 5, 6].map((n) => '<span class="' + (n < S.step ? 'done' : n === S.step ? 'now' : '') + '"></span>').join('');
    const statusNote = p.status === 'needs_info' || p.status === 'rejected'
      ? '<div class="alert alert-warn"><strong>' + esc(t('status.reason')) + ':</strong> ' + esc(p.status_reason || '') + '</div>' : '';
    app.innerHTML = '<h1>' + esc(t('wizard.title')) + '</h1>' + statusNote +
      '<div class="progress" aria-hidden="true">' + bars + '</div>' +
      '<p class="muted small">' + esc(t('wizard.step_of', { n: S.step })) + ' · <strong>' + esc(t('step.' + S.step)) + '</strong></p>' +
      '<section class="card" id="stepCard"><div class="form-error"></div>' + stepHtml(S.step) + '</section>' +
      '<div class="actions">' + (S.step > 1 ? '<button class="btn btn-outline" id="wzBack">' + esc(t('wizard.back')) + '</button>' : '<span></span>') +
      (S.step < 6 ? '<button class="btn btn-primary" id="wzNext">' + esc(t('wizard.next')) + '</button>' : '') + '</div>';
    bindStep(S.step);
    bindDocs(app);
    $('#wzBack') && $('#wzBack').addEventListener('click', () => saveAndMove(-1));
    $('#wzNext') && $('#wzNext').addEventListener('click', () => saveAndMove(1));
    if (!keepStep) { const h = $('h1', app); if (h) { h.tabIndex = -1; h.focus(); } }
  }
  async function saveAndMove(delta) {
    const card = $('#stepCard');
    const btn = delta > 0 ? $('#wzNext') : $('#wzBack');
    busy(btn, true);
    try {
      await saveStep(S.step);
      S.step = Math.min(6, Math.max(1, S.step + delta));
      S.editingVehicle = null;
      renderWizard(true); window.scrollTo(0, 0); announce(t('wizard.saved'));
      const h = $('h1', app); if (h) { h.tabIndex = -1; h.focus(); }
    } catch (err) { showError(card, err); }  // stay on the step; never drop what the driver typed
    finally { busy(btn, false); }
  }

  function stepHtml(n) {
    const p = S.data.profile; const c = S.config;
    if (n === 1) {
      const langs = c.languages.map((l) => '<label><input type="checkbox" name="lang" value="' + esc(l) + '"' + ((p.languages || []).includes(l) ? ' checked' : '') + '/> ' + esc(l) + '</label>').join('');
      const lockedAttr = p.identity_locked ? ' readonly aria-readonly="true"' : '';
      return '<h2>' + esc(t('step.1')) + '</h2>' +
        '<label for="full_name">' + esc(t('f.full_name')) + '</label><input id="full_name" type="text" autocomplete="name" maxlength="120" value="' + esc(p.full_name) + '"' + lockedAttr + ' />' +
        '<label>' + esc(t('f.phone')) + '</label>' + phoneBlock(p) +
        '<div class="row"><div><label for="dob">' + esc(t('f.dob')) + '</label><input id="dob" type="date" value="' + esc(p.date_of_birth) + '"' + lockedAttr + ' /></div>' +
        '<div><label for="gender">' + esc(t('f.gender')) + ' <span class="opt">' + esc(t('f.optional')) + '</span></label><select id="gender">' +
        options([{ key: 'female', label: 'Female' }, { key: 'male', label: 'Male' }, { key: 'other', label: 'Other' }, { key: 'prefer_not_to_say', label: 'Prefer not to say' }], p.gender, '—') + '</select></div></div>' +
        '<label for="address_line">' + esc(t('f.address')) + '</label><input id="address_line" type="text" autocomplete="street-address" maxlength="300" value="' + esc(p.address_line) + '" />' +
        '<label for="village">' + esc(t('f.village')) + '</label><input id="village" type="text" maxlength="120" value="' + esc(p.village_or_area) + '" />' +
        '<div class="row"><div><label for="state">' + esc(t('f.state')) + '</label><select id="state">' + options(c.states, p.state || 'Karnataka') + '</select></div>' +
        '<div><label for="district">' + esc(t('f.district')) + '</label><input id="district" type="text" maxlength="80" value="' + esc(p.district) + '" /></div>' +
        '<div><label for="pincode">' + esc(t('f.pincode')) + '</label><input id="pincode" type="text" inputmode="numeric" maxlength="6" value="' + esc(p.pincode) + '" /></div></div>' +
        '<label>' + esc(t('f.languages')) + '</label><div class="checks">' + langs + '</div>' +
        '<div class="row"><div><label for="experience">' + esc(t('f.experience')) + '</label><input id="experience" type="number" min="0" max="60" value="' + esc(p.experience_years) + '" /></div>' +
        '<div><label for="alt_phone">' + esc(t('f.alt_phone')) + ' <span class="opt">' + esc(t('f.optional')) + '</span></label><input id="alt_phone" type="tel" inputmode="numeric" maxlength="14" value="' + esc((p.alt_phone || '').replace('+91', '')) + '" /></div></div>' +
        '<h3 style="margin-top:18px;">' + esc(t('f.photo')) + '</h3>' + docRow(t('f.photo'), 'profile_photo');
    }
    if (n === 2) {
      const classes = (p.licence_class || []);
      return '<h2>' + esc(t('step.2')) + '</h2>' +
        '<label for="lic_no">' + esc(t('f.licence_number')) + '</label><input id="lic_no" type="text" maxlength="30" autocapitalize="characters" placeholder="KA01 20110012345" value="' + esc(p.licence_number) + '"' + (p.identity_locked && p.licence_number ? ' readonly' : '') + ' />' +
        '<label>' + esc(t('f.licence_class')) + '</label><div class="checks">' + c.licence_classes.map((k) => '<label><input type="checkbox" name="lic_class" value="' + k + '"' + (classes.includes(k) ? ' checked' : '') + '/> ' + k + '</label>').join('') + '</div>' +
        '<label for="lic_exp">' + esc(t('f.licence_expiry')) + '</label><input id="lic_exp" type="date" value="' + esc(p.licence_expiry) + '" />' +
        docRow(t('f.dl_front'), 'driving_licence', { side: 'front', expiryField: 'lic_exp' }) +
        docRow(t('f.dl_back'), 'driving_licence', { side: 'back' });
    }
    if (n === 3) return vehiclesHtml();
    if (n === 4) return serviceHtml();
    if (n === 5) {
      const pay = S.data.payout || {};
      return '<h2>' + esc(t('step.5')) + '</h2>' +
        '<p class="hint">' + esc(t('f.aadhaar_hint')) + '</p>' +
        docRow(t('f.aadhaar_doc'), 'aadhaar_masked', { last4Field: 'aadhaar_last4' }) +
        '<label for="aadhaar_last4">' + esc(t('f.aadhaar_last4')) + '</label><input id="aadhaar_last4" type="text" inputmode="numeric" maxlength="4" value="' + esc(p.aadhaar_last4) + '" />' +
        docRow(t('f.pan'), 'pan', { optional: true }) +
        '<h3 style="margin-top:18px;">Payout</h3><p class="hint">' + esc(t('f.payout_hint')) + '</p>' +
        '<label for="upi">' + esc(t('f.upi')) + '</label><input id="upi" type="text" maxlength="80" placeholder="name@bank" value="' + esc(pay.upi_id) + '" />' +
        '<label for="holder">' + esc(t('f.holder')) + '</label><input id="holder" type="text" maxlength="120" value="' + esc(pay.account_holder_name) + '" />' +
        '<div class="row"><div><label for="ifsc">' + esc(t('f.ifsc')) + '</label><input id="ifsc" type="text" maxlength="11" autocapitalize="characters" value="' + esc(pay.ifsc) + '" /></div>' +
        '<div><label for="acc_last4">' + esc(t('f.acc_last4')) + '</label><input id="acc_last4" type="text" inputmode="numeric" maxlength="4" value="' + esc(pay.account_last4) + '" /></div></div>' +
        docRow(t('f.bank_proof'), 'bank_proof', { optional: true });
    }
    // step 6
    const missing = (S.data.checklist || []).filter((i) => !i.done && i.key !== 'consent');
    const phoneGateBanner = (!p.phone || !p.phone_verified)
      ? '<div class="alert alert-error" role="alert"><strong>Verify your mobile number to submit.</strong> Your application progress is saved. Verify your mobile number in Step 1 (Personal details) once SMS is available.</div>'
      : '';
    return '<h2>' + esc(t('step.6')) + '</h2>' + phoneGateBanner +
      (missing.length
        ? '<div class="alert alert-warn">' + esc(t('consent.missing')) + '<ul class="plain">' + missing.map((m) => '<li><button type="button" class="btn btn-link" data-goto="' + m.step + '">' + esc(m.label) + '</button>' + (m.detail ? ' — ' + esc(m.detail) : '') + '</li>').join('') + '</ul></div>'
        : '<div class="alert alert-info">' + esc(t('consent.ready')) + '</div>') +
      '<h3>' + esc(t('consent.title')) + '</h3>' +
      ['declaration', 'terms', 'privacy', 'background'].map((k) => '<label class="check" style="margin:10px 0;"><input type="checkbox" id="c_' + k + '"' + (p.terms_accepted ? ' checked' : '') + ' /> <span>' + esc(t('consent.' + k)) +
        (k === 'terms' ? ' <a href="/terms" target="_blank" rel="noopener">Terms</a>' : k === 'privacy' ? ' <a href="/privacy" target="_blank" rel="noopener">Privacy Policy</a>' : '') + '</span></label>').join('') +
      '<button class="btn btn-accent btn-block" id="submitApp"' + (missing.length ? ' disabled' : '') + '>' + esc(t('consent.submit')) + '</button>';
  }

  function phoneBlock(p) {
    if (p.phone && p.phone_verified) return '<p><strong>' + esc(p.phone) + '</strong> <span class="badge b-approved">' + esc(t('f.phone_verified')) + '</span></p>';
    return '<div class="row"><div><input id="v_phone" type="tel" inputmode="numeric" maxlength="14" aria-label="' + esc(t('f.phone')) + '" value="' + esc((p.phone || '').replace('+91', '')) + '" /></div>' +
      '<div><button type="button" class="btn btn-outline" id="v_send">' + esc(t('f.phone_verify')) + '</button></div></div>' +
      '<div id="v_codeBox" hidden><label for="v_code">' + esc(t('signin.code')) + '</label><div class="row"><div><input id="v_code" type="text" inputmode="numeric" maxlength="6" autocomplete="one-time-code" /></div>' +
      '<div><button type="button" class="btn btn-primary" id="v_verify">' + esc(t('signin.verify')) + '</button></div></div><p class="hint" id="v_cool"></p></div>';
  }

  function vehiclesHtml() {
    const vs = S.data.vehicles || [];
    const list = vs.map((v) => {
      const type = S.config.vehicle_types.find((x) => x.key === v.vehicle_type) || { label: v.vehicle_type, requires_fitness: true, requires_permit: true };
      if (S.editingVehicle === v.id) return '<div class="vehicle">' + vehicleForm(v) + '</div>';
      return '<div class="vehicle"><div class="row" style="align-items:center;"><div><h3>' + esc(v.registration_number) + '</h3><div class="muted small">' + esc(type.label) + ' · ' + esc(v.make_model) + ' · ' + esc(v.capacity_kg) + ' kg</div>' +
        (v.status === 'rejected' ? '<div class="small bad">' + esc(v.status_reason || '') + '</div>' : '') + '</div>' +
        '<div style="text-align:right;"><button type="button" class="btn btn-link" data-edit-vehicle="' + esc(v.id) + '">' + esc(t('f.edit_vehicle')) + '</button> <button type="button" class="btn btn-link bad" data-del-vehicle="' + esc(v.id) + '">' + esc(t('f.remove_vehicle')) + '</button></div></div>' +
        docRow('RC', 'rc', { vehicleId: v.id }) +
        docRow('Insurance', 'insurance', { vehicleId: v.id }) +
        (type.requires_fitness ? docRow('Fitness certificate', 'fitness', { vehicleId: v.id }) : '') +
        (type.requires_permit ? docRow('Permit', 'permit', { vehicleId: v.id }) : '') +
        ['front', 'back', 'side', 'loading'].map((side) => docRow(t('doc.photo_' + side), 'vehicle_photo', { vehicleId: v.id, side })).join('') + '</div>';
    }).join('');
    const adding = S.editingVehicle === 'new' || vs.length === 0;
    return '<h2>' + esc(t('step.3')) + '</h2>' + list +
      (adding ? '<div class="vehicle">' + vehicleForm(null) + '</div>' : '<button type="button" class="btn btn-outline" id="addVehicle">+ ' + esc(t('f.add_vehicle')) + '</button>');
  }
  function vehicleForm(v) {
    v = v || {};
    const c = S.config;
    const fid = (k) => 'vf_' + k;
    return '<div id="vehicleForm" data-id="' + esc(v.id || '') + '">' +
      '<div class="row"><div><label for="' + fid('type') + '">' + esc(t('f.vehicle_type')) + '</label><select id="' + fid('type') + '">' + options(c.vehicle_types, v.vehicle_type, '—') + '</select></div>' +
      '<div><label for="' + fid('reg') + '">' + esc(t('f.reg')) + '</label><input id="' + fid('reg') + '" type="text" maxlength="16" autocapitalize="characters" placeholder="KA01AB1234" value="' + esc(v.registration_number) + '" /></div></div>' +
      '<div class="row"><div><label for="' + fid('mm') + '">' + esc(t('f.make_model')) + '</label><input id="' + fid('mm') + '" type="text" maxlength="80" value="' + esc(v.make_model) + '" /></div>' +
      '<div><label for="' + fid('year') + '">' + esc(t('f.year')) + '</label><input id="' + fid('year') + '" type="number" min="1990" max="' + (new Date().getFullYear() + 1) + '" value="' + esc(v.year) + '" /></div></div>' +
      '<div class="row"><div><label for="' + fid('cap') + '">' + esc(t('f.capacity')) + '</label><input id="' + fid('cap') + '" type="number" min="1" max="60000" value="' + esc(v.capacity_kg) + '" /></div>' +
      '<div><label for="' + fid('body') + '">' + esc(t('f.body')) + '</label><select id="' + fid('body') + '">' + options(c.body_types.map((b) => ({ key: b, label: b[0].toUpperCase() + b.slice(1) })), v.body_type, '—') + '</select></div></div>' +
      '<label class="check" style="margin-top:10px;"><input type="checkbox" id="' + fid('fridge') + '"' + (v.has_refrigeration ? ' checked' : '') + ' /> ' + esc(t('f.fridge')) + '</label>' +
      '<div class="row"><div><label for="' + fid('ins') + '">' + esc(t('f.ins_exp')) + '</label><input id="' + fid('ins') + '" type="date" value="' + esc(v.insurance_expiry) + '" /></div>' +
      '<div id="' + fid('fitWrap') + '"><label for="' + fid('fit') + '">' + esc(t('f.fit_exp')) + '</label><input id="' + fid('fit') + '" type="date" value="' + esc(v.fitness_expiry) + '" /></div>' +
      '<div id="' + fid('perWrap') + '"><label for="' + fid('per') + '">' + esc(t('f.permit_exp')) + '</label><input id="' + fid('per') + '" type="date" value="' + esc(v.permit_expiry) + '" /></div></div>' +
      '<div class="actions"><button type="button" class="btn btn-primary" id="saveVehicle">' + esc(t('f.save_vehicle')) + '</button>' +
      ((S.data.vehicles || []).length ? '<button type="button" class="btn btn-link" id="cancelVehicle">Cancel</button>' : '') + '</div></div>';
  }
  function syncVehicleTypeFields() {
    const sel = document.getElementById('vf_type'); if (!sel) return;
    const type = S.config.vehicle_types.find((x) => x.key === sel.value);
    document.getElementById('vf_fitWrap').hidden = !!type && !type.requires_fitness;
    document.getElementById('vf_perWrap').hidden = !!type && !type.requires_permit;
  }

  function serviceHtml() {
    if (!S.areas) S.areas = (S.data.service_areas && S.data.service_areas.length) ? S.data.service_areas.map((a) => Object.assign({}, a))
      : [{ state: S.data.profile.state || 'Karnataka', district: S.data.profile.district || '', pincodes: S.data.profile.pincode ? [S.data.profile.pincode] : [], accepts_intercity: false, max_km_per_trip: null }];
    const goods = S.data.goods || [];
    return '<h2>' + esc(t('step.4')) + '</h2>' +
      S.areas.map((a, i) => '<div class="vehicle" data-area="' + i + '">' +
        '<div class="row"><div><label for="a_state_' + i + '">' + esc(t('f.area_state')) + '</label><select id="a_state_' + i + '">' + options(S.config.states, a.state) + '</select></div>' +
        '<div><label for="a_dist_' + i + '">' + esc(t('f.area_district')) + '</label><input id="a_dist_' + i + '" type="text" maxlength="80" value="' + esc(a.district) + '" /></div></div>' +
        '<label for="a_pins_' + i + '">' + esc(t('f.area_pins')) + '</label><input id="a_pins_' + i + '" type="text" inputmode="numeric" value="' + esc((a.pincodes || []).join(', ')) + '" />' +
        '<div class="row"><div><label class="check" style="margin-top:12px;"><input type="checkbox" id="a_ic_' + i + '"' + (a.accepts_intercity ? ' checked' : '') + ' /> ' + esc(t('f.intercity')) + '</label></div>' +
        '<div><label for="a_km_' + i + '">' + esc(t('f.max_km')) + ' <span class="opt">' + esc(t('f.optional')) + '</span></label><input id="a_km_' + i + '" type="number" min="1" max="3000" value="' + esc(a.max_km_per_trip) + '" /></div></div>' +
        (S.areas.length > 1 ? '<button type="button" class="btn btn-link bad" data-remove-area="' + i + '">Remove</button>' : '') + '</div>').join('') +
      '<button type="button" class="btn btn-outline" id="addArea">+ ' + esc(t('f.add_area')) + '</button>' +
      '<div class="coming-soon" style="margin-top:14px;" aria-disabled="true">🗺️ ' + esc(t('f.map_soon')) + '</div>' +
      '<label style="margin-top:16px;">' + esc(t('f.goods')) + '</label><div class="checks">' +
      S.config.goods_types.map((g) => '<label><input type="checkbox" name="goods" value="' + esc(g.key) + '"' + (goods.includes(g.key) ? ' checked' : '') + ' /> ' + esc(g.label) + (g.restricted ? ' <span class="small muted">(' + esc(t('f.restricted')) + ')</span>' : '') + '</label>').join('') + '</div>';
  }
  function readAreas() {
    return S.areas.map((a, i) => ({
      state: val('a_state_' + i), district: val('a_dist_' + i),
      pincodes: val('a_pins_' + i).split(/[\s,]+/).filter(Boolean),
      accepts_intercity: document.getElementById('a_ic_' + i).checked,
      max_km_per_trip: val('a_km_' + i) ? parseInt(val('a_km_' + i), 10) : null
    }));
  }

  function bindStep(n) {
    if (n === 1) {
      const send = $('#v_send');
      if (send) {
        send.addEventListener('click', async () => {
          busy(send, true);
          try {
            if (window.AgroOtp && await window.AgroOtp.use(val('v_phone'),
              (code) => { $('#v_codeBox').hidden = false; $('#v_code').value = code; $('#v_verify').click(); },
              (msg) => showError($('#stepCard'), new Error(msg)))) return;
            await api('/drivers/me/phone/send-otp', { method: 'POST', body: { phone: val('v_phone') } }); $('#v_codeBox').hidden = false; $('#v_code').focus(); cooldown('#v_cool');
          } catch (err) {
            if (err.status >= 500) {
              showError($('#stepCard'), new Error('SMS verification is temporarily unavailable right now. Your progress is saved — continue filling out the remaining steps and verify your mobile number before final submission.'));
            } else { showError($('#stepCard'), err); }
          } finally { busy(send, false); }
        });
        $('#v_verify').addEventListener('click', async (e) => {
          busy(e.target, true);
          try { S.data = await api('/drivers/me/phone/verify', { method: 'POST', body: { phone: val('v_phone'), otp: val('v_code') } }); renderWizard(true); }
          catch (err) { showError($('#stepCard'), err); } finally { busy(e.target, false); }
        });
      }
    }
    if (n === 3) {
      const add = $('#addVehicle'); if (add) add.addEventListener('click', () => { S.editingVehicle = 'new'; renderWizard(true); });
      $$('[data-edit-vehicle]').forEach((b) => b.addEventListener('click', () => { S.editingVehicle = b.getAttribute('data-edit-vehicle'); renderWizard(true); }));
      $$('[data-del-vehicle]').forEach((b) => b.addEventListener('click', async () => {
        if (!confirm(t('f.remove_vehicle') + '?')) return;
        try { S.data = await api('/drivers/me/vehicles/' + encodeURIComponent(b.getAttribute('data-del-vehicle')), { method: 'DELETE' }); renderWizard(true); }
        catch (err) { showError($('#stepCard'), err); }
      }));
      const sel = $('#vf_type'); if (sel) { sel.addEventListener('change', syncVehicleTypeFields); syncVehicleTypeFields(); }
      const cancel = $('#cancelVehicle'); if (cancel) cancel.addEventListener('click', () => { S.editingVehicle = null; renderWizard(true); });
      const save = $('#saveVehicle');
      if (save) save.addEventListener('click', async () => {
        busy(save, true);
        try { await saveVehicleForm(); S.editingVehicle = null; renderWizard(true); announce(t('wizard.saved')); }
        catch (err) { showError($('#stepCard'), err); } finally { busy(save, false); }
      });
    }
    if (n === 4) {
      $('#addArea').addEventListener('click', () => { S.areas = readAreas(); S.areas.push({ state: S.areas[0].state, district: '', pincodes: [], accepts_intercity: false }); renderWizard(true); });
      $$('[data-remove-area]').forEach((b) => b.addEventListener('click', () => { S.areas = readAreas(); S.areas.splice(+b.getAttribute('data-remove-area'), 1); renderWizard(true); }));
    }
    if (n === 6) {
      $$('[data-goto]').forEach((b) => b.addEventListener('click', () => { S.step = +b.getAttribute('data-goto'); renderWizard(true); }));
      const submit = $('#submitApp');
      submit && submit.addEventListener('click', async () => {
        busy(submit, true);
        try {
          const ticks = ['declaration', 'terms', 'privacy', 'background'].map((k) => document.getElementById('c_' + k).checked);
          await api('/drivers/me/consent', { method: 'POST', body: { declaration_true: ticks[0], accept_terms: ticks[1], accept_privacy: ticks[2], background_check: ticks[3], consent_version: S.config.consent_version } });
          S.data = await api('/drivers/me/submit', { method: 'POST' });
          S._wizardInit = false; go('#/submitted');
        } catch (err) { showError($('#stepCard'), err); busy(submit, false); }
      });
    }
  }

  async function saveVehicleForm() {
    const form = $('#vehicleForm'); if (!form) return;
    const id = form.dataset.id;
    const body = {
      vehicle_type: val('vf_type'), registration_number: val('vf_reg'), make_model: val('vf_mm'),
      year: parseInt(val('vf_year'), 10) || null, capacity_kg: parseInt(val('vf_cap'), 10) || null,
      body_type: val('vf_body'), has_refrigeration: $('#vf_fridge').checked,
      insurance_expiry: val('vf_ins'), fitness_expiry: orNull(val('vf_fit')), permit_expiry: orNull(val('vf_per'))
    };
    const type = S.config.vehicle_types.find((x) => x.key === body.vehicle_type);
    if (type && !type.requires_fitness) body.fitness_expiry = null;
    if (type && !type.requires_permit) body.permit_expiry = null;
    S.data = id ? await api('/drivers/me/vehicles/' + encodeURIComponent(id), { method: 'PUT', body })
                : await api('/drivers/me/vehicles', { method: 'POST', body });
  }

  async function saveStep(n) {
    const p = S.data.profile;
    if (n === 1) {
      const body = {
        gender: orNull(val('gender')), address_line: orNull(val('address_line')), village_or_area: orNull(val('village')),
        state: orNull(val('state')), district: orNull(val('district')), pincode: orNull(val('pincode')),
        languages: $$('input[name=lang]:checked').map((x) => x.value),
        experience_years: val('experience') ? parseInt(val('experience'), 10) : null,
        alt_phone: orNull(val('alt_phone'))
      };
      if (!p.identity_locked) { body.full_name = orNull(val('full_name')); body.date_of_birth = orNull(val('dob')); }
      S.data = await api('/drivers/me/profile', { method: 'PATCH', body });
    } else if (n === 2) {
      if (val('lic_no') || val('lic_exp')) {
        S.data = await api('/drivers/me/licence', { method: 'PUT', body: {
          licence_number: val('lic_no'), licence_class: $$('input[name=lic_class]:checked').map((x) => x.value), licence_expiry: val('lic_exp') } });
      }
    } else if (n === 3) {
      if ($('#vehicleForm') && (val('vf_reg') || val('vf_type'))) await saveVehicleForm();
    } else if (n === 4) {
      const areas = readAreas().filter((a) => a.district);
      const goods = $$('input[name=goods]:checked').map((x) => x.value);
      if (areas.length && goods.length) { S.data = await api('/drivers/me/service', { method: 'PUT', body: { areas, goods } }); S.areas = null; }
      else if (areas.length || goods.length) { const e = new Error('Add at least one district and one goods type.'); e.status = 422; throw e; }
    } else if (n === 5) {
      S.data = await api('/drivers/me/identity-payout', { method: 'PUT', body: {
        aadhaar_last4: orNull(val('aadhaar_last4')), upi_id: orNull(val('upi')), account_holder_name: orNull(val('holder')),
        ifsc: orNull(val('ifsc').toUpperCase()), account_last4: orNull(val('acc_last4')) } });
    }
  }

  // ── confirmation (after submit) ───────────────────────────────────────────
  function appIdBlock(ref) {
    if (!ref) return '';
    return '<div class="app-id"><div class="small muted">' + esc(t('done.app_id')) + '</div>' +
      '<div class="app-id-row"><strong id="appRef">' + esc(ref) + '</strong>' +
      '<button type="button" class="btn btn-outline" id="copyRef">' + esc(t('done.copy')) + '</button></div></div>';
  }
  function bindCopy() {
    const b = $('#copyRef'); if (!b) return;
    b.addEventListener('click', async () => {
      const ref = $('#appRef').textContent;
      try { await navigator.clipboard.writeText(ref); } catch (_) {
        const r = document.createRange(); r.selectNodeContents($('#appRef')); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
      }
      b.textContent = t('done.copied'); announce(t('done.copied'));
    });
  }
  function renderSubmitted() {
    const p = S.data.profile;
    if (p.status === 'draft') return go('#/apply');
    app.innerHTML =
      '<section class="card done" style="margin-top:22px;"><div class="done-icon" aria-hidden="true">✔</div>' +
      '<h1>' + esc(t('done.title')) + '</h1><p>' + esc(t('done.body')) + '</p>' + appIdBlock(p.application_ref) +
      '<div class="actions" style="justify-content:flex-start;"><a class="btn btn-primary" href="/logistics/application">' + esc(t('done.track')) + '</a></div></section>' +
      '<section class="card"><h2>' + esc(t('done.soon_title')) + '</h2><p>' + esc(t('done.soon_body')) + '</p>' +
      '<label class="check"><input type="checkbox" id="notifyLaunch" /> ' + esc(t('status.notify')) + '</label><div class="small" id="notifyMsg" aria-live="polite"></div></section>';
    bindCopy();
    const nb = $('#notifyLaunch');
    nb.addEventListener('change', async () => {
      if (!nb.checked) return;
      try {
        await api('/drivers/waitlist', { method: 'POST', body: { wants: 'driver', district: p.district, state: p.state } });
        $('#notifyMsg').innerHTML = '<span class="ok">' + esc(t('status.notified')) + '</span>'; nb.disabled = true;
      } catch (err) { nb.checked = false; $('#notifyMsg').innerHTML = '<span class="bad">' + esc(err.message) + '</span>'; }
    });
    app.focus({ preventScroll: true });
  }

  // ── status page ───────────────────────────────────────────────────────────
  async function renderStatus() {
    const d = S.data; const p = d.profile;
    let notes = [];
    try { notes = (await api('/drivers/me/notifications')).notifications; } catch (_) {}
    const checklist = (d.checklist || []).map((i) => '<li><span class="' + (i.done ? 'ok' : 'bad') + '" aria-hidden="true">' + (i.done ? '✔' : '✖') + '</span><span>' + esc(i.label) + (i.detail ? '<div class="small bad">' + esc(i.detail) + '</div>' : '') + '<span class="sr-only">' + (i.done ? ' done' : ' missing') + '</span></span></li>').join('');
    const docStatus = (d.documents || []).filter((x) => x.status === 'rejected').map((x) => '<li class="bad">' + esc(x.doc_type.replace(/_/g, ' ')) + (x.side ? ' (' + esc(x.side) + ')' : '') + ': ' + esc(x.rejection_reason || '') + '</li>').join('');
    const timeline = (d.timeline || []).map((e) => '<li><strong>' + esc(timelineLabel(e.action)) + '</strong><div class="small muted">' + esc(new Date(e.at).toLocaleString()) + '</div>' + (e.reason ? '<div class="small">' + esc(e.reason) + '</div>' : '') + '</li>').join('');
    const actions = [];
    if (p.status === 'draft') actions.push('<a class="btn btn-primary" href="#/apply">' + esc(t('status.continue')) + '</a>');
    if (p.status === 'needs_info' || p.status === 'rejected') actions.push('<a class="btn btn-accent" href="#/apply">' + esc(t('status.fix')) + '</a>');
    if (['submitted', 'under_review', 'needs_info'].includes(p.status)) actions.push('<button class="btn btn-outline" id="withdraw">' + esc(t('status.withdraw')) + '</button>');
    app.innerHTML = '<h1>' + esc(t('status.title')) + '</h1>' +
      '<section class="card"><p>' + badge(p.status) + '</p>' + appIdBlock(p.application_ref) +
      (p.status_reason ? '<div class="alert alert-warn"><strong>' + esc(t('status.reason')) + ':</strong> ' + esc(p.status_reason) + '</div>' : '') +
      (p.status === 'approved' ? '<div class="alert alert-info">' + esc(t('status.approved_note')) + '</div>' : '') +
      '<div class="form-error"></div><div class="actions" style="justify-content:flex-start;">' + actions.join('') + '</div>' +
      (p.status !== 'draft' ? '<p style="margin-top:12px;"><button class="btn btn-link" id="notifyMe">🔔 ' + esc(t('status.notify')) + '</button></p>' : '') + '</section>' +
      (docStatus ? '<section class="card"><h2>Needs attention</h2><ul class="plain">' + docStatus + '</ul></section>' : '') +
      '<section class="card"><h2>' + esc(t('status.notifications')) + '</h2>' + (notes.length ? '<ul class="timeline">' + notes.map((n) => '<li><strong>' + esc(n.title) + '</strong>' + (n.body ? '<div class="small">' + esc(n.body) + '</div>' : '') + '<div class="small muted">' + esc(new Date(n.at).toLocaleString()) + '</div></li>').join('') + '</ul>' : '<p class="muted">' + esc(t('status.none_yet')) + '</p>') + '</section>' +
      '<section class="card"><h2>' + esc(t('status.checklist')) + '</h2><ul class="checklist">' + checklist + '</ul></section>' +
      (timeline ? '<section class="card"><h2>' + esc(t('status.timeline')) + '</h2><ul class="timeline">' + timeline + '</ul></section>' : '') +
      '<section class="card"><button class="btn btn-danger" id="deleteDriver">' + esc(t('status.delete')) + '</button> <a class="btn btn-link" href="/delete-account">' + esc(t('status.delete_account')) + '</a></section>';
    bindCopy();
    const card = $('.card', app);
    const w = $('#withdraw');
    w && w.addEventListener('click', async () => {
      if (!confirm(t('status.withdraw_confirm'))) return;
      try { S.data = await api('/drivers/me/withdraw', { method: 'POST' }); await loadMe(); renderStatus(); } catch (err) { showError(card, err); }
    });
    const nm = $('#notifyMe');
    nm && nm.addEventListener('click', async () => {
      try { await api('/drivers/waitlist', { method: 'POST', body: { wants: 'driver', district: p.district, state: p.state } }); nm.outerHTML = '<span class="ok">✔ ' + esc(t('status.notified')) + '</span>'; }
      catch (err) { showError(card, err); }
    });
    $('#deleteDriver').addEventListener('click', async () => {
      const typed = prompt(t('status.delete_confirm'));
      if (typed !== 'DELETE') return;
      try { await api('/drivers/me', { method: 'DELETE', body: { confirm: 'DELETE' } }); S.data = null; S._wizardInit = false; go('#/'); }
      catch (err) { showError(card, err); }
    });
    app.focus({ preventScroll: true });
  }
  function timelineLabel(action) {
    const map = { 'driver.submitted': 'Submitted', 'driver.withdrawn': 'Withdrawn', 'driver.decision.start_review': 'Review started',
      'driver.decision.approve': 'Approved', 'driver.decision.reject': 'Not approved', 'driver.decision.needs_info': 'More information requested',
      'driver.decision.suspend': 'Suspended', 'driver.decision.reinstate': 'Reinstated', 'system.expiry_needs_info': 'Document expired' };
    return map[action] || action;
  }

  render();
})();
