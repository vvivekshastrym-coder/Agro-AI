/* MSG91 OTP widget. Used only when the server reports it as configured; otherwise pages keep
   their own SMS code flow. After the widget verifies a number, the server checks the token and
   returns a one-time code that the page submits to its usual verify endpoint. */
(function () {
  'use strict';
  var SOURCES = ['https://verify.msg91.com/otp-provider.js', 'https://verify.phone91.com/otp-provider.js'];
  var loading = null;

  function url(path) {
    return typeof window._resolveBackendUrl === 'function' ? window._resolveBackendUrl(path) : path;
  }
  function config() {
    if (window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform()) return Promise.resolve(null);
    var ask = window._origFetch || window.fetch.bind(window);
    return ask(url('/api/auth/otp-config'), { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (d) { return d.widget || null; })
      .catch(function () { return null; });
  }
  function load(i) {
    if (typeof window.initSendOTP === 'function') return Promise.resolve();
    if (loading) return loading;
    loading = new Promise(function (resolve, reject) {
      (function attempt(n) {
        if (n >= SOURCES.length) { loading = null; return reject(new Error('load')); }
        var s = document.createElement('script');
        s.src = SOURCES[n]; s.async = true;
        s.onload = function () { if (typeof window.initSendOTP === 'function') resolve(); else attempt(n + 1); };
        s.onerror = function () { attempt(n + 1); };
        document.head.appendChild(s);
      })(i || 0);
    });
    return loading;
  }
  function exchange(phone, accessToken) {
    var ask = window._origFetch || window.fetch.bind(window);
    return ask(url('/api/auth/phone-otp/widget-exchange'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone: '+91' + phone, access_token: accessToken })
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok || !d.otp) throw new Error((d.detail && d.detail.error && d.detail.error.message) || 'Could not verify this number. Please try again.');
        return d.otp;
      });
    });
  }
  /* Resolves false when the widget is off, so the caller continues with its own SMS flow.
     Resolves true once the widget takes over; onCode or onError is called later. It does not wait
     for the popup, so a closed popup never leaves the page's button stuck. */
  function use(rawPhone, onCode, onError) {
    return config().then(function (widget) {
      if (!widget) return false;
      var phone = String(rawPhone || '').replace(/\D/g, '').slice(-10);
      if (!/^[6-9]\d{9}$/.test(phone)) { onError('Enter a valid 10-digit Indian mobile number.'); return true; }
      load().then(function () {
        window.initSendOTP({
          widgetId: widget.widget_id,
          tokenAuth: widget.token_auth,
          identifier: '91' + phone,
          success: function (data) {
            var token = typeof data === 'string' ? data : data && (data.message || data['access-token'] || data.accessToken || data.token);
            if (!token) return onError('Could not verify this number. Please try again or verify with your email instead.');
            exchange(phone, token).then(onCode, function (e) { onError(e.message); });
          },
          failure: function () { onError('Verification was not completed. Please try again or verify with your email instead.'); }
        });
      }).catch(function () { onError('Could not open verification. Check your connection or content blocker and try again.'); });
      return true;
    });
  }
  window.AgroOtp = { use: use };
})();
