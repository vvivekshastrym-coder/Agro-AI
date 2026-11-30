// Agro AI — web vs app feature access (client side).
// UI convenience only: the backend enforces app-only APIs (backend/app/auth/feature_access.py).
// Platform is detected from the Capacitor native runtime, never from screen width.
(function () {
  'use strict';

  const isNativeApp = Boolean(
    (window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform()) ||
    window.location.protocol === 'capacitor:'
  );

  // mode: full | basic | limited | preview | information | redirect | blocked
  const FEATURE_ACCESS = {
    agroGPT:          { web: 'basic',       app: 'full' },
    cropDiagnosis:    { web: 'limited',     app: 'full' },
    weather:          { web: 'full',        app: 'full' },
    mandi:            { web: 'full',        app: 'full' },
    googleMaps:       { web: 'blocked',     app: 'full' },
    logisticsBooking: { web: 'redirect',    app: 'full' },
    liveTracking:     { web: 'blocked',     app: 'full' },
    digitalTwin:      { web: 'preview',     app: 'full' },
    droneOperations:  { web: 'information', app: 'full' }
  };

  // App views that need the mobile app on the web (view id -> feature)
  const APP_ONLY_VIEWS = {
    logistics: { feature: 'logisticsBooking' }
  };

  // Server switch (admin-controlled, no deploy): logistics_booking_enabled + Play Store link.
  // Until it loads, booking is treated as OFF so nothing un-launched is ever shown.
  let logisticsConfig = { logistics_booking_enabled: false, play_store_url: null };
  try {
    fetch('/api/drivers/config', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((cfg) => { if (cfg) logisticsConfig = cfg; })
      .catch(() => {});
  } catch (_) {}

  function accessFor(feature) {
    const f = FEATURE_ACCESS[feature];
    return f ? (isNativeApp ? f.app : f.web) : 'blocked';
  }

  function needsApp(view) {
    const v = APP_ONLY_VIEWS[view];
    if (!v) return null;
    // Booking renders only inside the app AND only once the server switch is on.
    if (v.feature === 'logisticsBooking') return (isNativeApp && logisticsConfig.logistics_booking_enabled) ? null : v;
    if (isNativeApp) return null;
    const mode = accessFor(v.feature);
    return (mode === 'redirect' || mode === 'blocked') ? v : null;
  }

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function token() {
    try { return localStorage.getItem('agro_access_token') || localStorage.getItem('sb-access-token') || ''; } catch (_) { return ''; }
  }

  async function joinWaitlist(btn, msg) {
    const tk = token();
    if (!tk) {
      msg.textContent = 'Please sign in first so we can notify you on your phone.';
      return;
    }
    btn.disabled = true;
    try {
      const res = await fetch('/api/drivers/waitlist', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + tk },
        body: JSON.stringify({ wants: 'farmer_booking' })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error((data.detail && data.detail.error && data.detail.error.message) || 'Could not save. Please try again.');
      msg.textContent = data.message || "Done. We'll notify you at launch.";
      btn.textContent = '✔ You will be notified';
    } catch (e) {
      msg.textContent = e.message;
      btn.disabled = false;
    }
  }

  function showAppUpgrade(view) {
    const host = document.getElementById('appOnlyBody');
    if (!APP_ONLY_VIEWS[view] || !host) return;
    const url = logisticsConfig.play_store_url;
    const launched = Boolean(logisticsConfig.logistics_booking_enabled);
    host.innerHTML =
      '<div style="text-align:center;font-size:44px;" aria-hidden="true">🚛</div>' +
      '<h2 class="display" style="text-align:center;margin:8px 0 6px;">Booking transport is available in the Agro AI app</h2>' +
      '<p class="muted" style="text-align:center;margin:0 0 16px;">' +
        (launched
          ? 'Book verified drivers for your produce, inputs and equipment from the Agro AI app.'
          : 'Transport booking is launching in the Agro AI app. Drivers are being registered and verified now.') +
      '</p>' +
      (url ? '<a class="btn btn-primary btn-block" href="' + esc(url) + '" target="_blank" rel="noopener">Get the Agro AI app</a>' : '') +
      '<button type="button" class="btn btn-outline btn-block" id="logisticsNotifyBtn" style="margin-top:10px;">🔔 Notify me at launch</button>' +
      '<p class="muted" id="logisticsNotifyMsg" role="status" style="text-align:center;font-size:12.5px;margin-top:8px;"></p>' +
      '<p class="muted" style="text-align:center;font-size:13px;margin-top:14px;">Own a vehicle? <a href="/drive" style="color:var(--forest);font-weight:600;">Drive with Agro AI →</a></p>' +
      '<button type="button" class="btn btn-outline btn-block" id="logisticsBackHome" style="margin-top:14px;">Back to Home</button>';
    const btn = document.getElementById('logisticsNotifyBtn');
    const msg = document.getElementById('logisticsNotifyMsg');
    btn.addEventListener('click', () => joinWaitlist(btn, msg));
    document.getElementById('logisticsBackHome').addEventListener('click', () => { if (typeof window.go === 'function') window.go('home'); });
  }

  window.AgroFeatureAccess = {
    isNativeApp, FEATURE_ACCESS, accessFor, needsApp, showAppUpgrade,
    get logisticsConfig() { return logisticsConfig; }
  };
})();
