// Agro AI — Web Preview & App-Only Access Dialog
(function () {
  'use strict';

  let cachedMatrix = null;

  async function getMatrix() {
    if (cachedMatrix) return cachedMatrix;
    try {
      const res = await fetch('/api/access/features?client_platform=web');
      if (res.ok) {
        const data = await res.json();
        cachedMatrix = data.features || {};
        return cachedMatrix;
      }
    } catch {}
    return {};
  }

  function openDialog(featureKey, info) {
    let modal = document.getElementById('agroAppOnlyModal');
    if (modal) modal.remove();

    const hasVerifiedStore = Boolean(info && info.play_store_url && !info.coming_soon);
    modal = document.createElement('div');
    modal.id = 'agroAppOnlyModal';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.55);display:flex;align-items:center;justify-content:center;z-index:9999;padding:16px;';
    modal.innerHTML = `
      <div style="background:#fff;border-radius:16px;max-width:420px;width:100%;padding:22px;box-shadow:0 16px 40px rgba(0,0,0,0.2);">
        <h3 style="margin:0 0 8px;font-size:18px;color:#1B4332;">📱 Agro AI Android App</h3>
        <p style="margin:0 0 14px;font-size:13.5px;color:#4B5563;line-height:1.45;">
          This feature is available in the Agro AI Android app.
        </p>
        ${hasVerifiedStore ? `
          <a href="${info.play_store_url}" target="_blank" rel="noopener noreferrer"
             style="display:block;text-align:center;background:#2D6A4F;color:#fff;padding:11px 16px;border-radius:10px;font-weight:700;text-decoration:none;margin-bottom:10px;">
            Open on Google Play
          </a>
        ` : `
          <div style="background:#FEF3C7;color:#92400E;padding:10px 12px;border-radius:10px;font-size:12.5px;font-weight:600;margin-bottom:12px;">
            Android app coming soon — Play Store listing is not live yet.
          </div>
          <div style="display:flex;gap:8px;margin-bottom:10px;">
            <input id="waitlistContactInput" type="text" placeholder="Email or +91 phone"
                   style="flex:1;padding:9px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;">
            <button id="waitlistSubmitBtn"
                    style="background:#2D6A4F;color:#fff;border:none;border-radius:8px;padding:9px 14px;font-weight:700;font-size:12.5px;cursor:pointer;">
              Notify me at launch
            </button>
          </div>
          <div id="waitlistStatusMsg" style="font-size:12px;color:#166534;"></div>
        `}
        <button id="agroAppOnlyCloseBtn"
                style="width:100%;margin-top:8px;padding:9px;background:#F3F4F6;border:none;border-radius:8px;font-weight:600;cursor:pointer;">
          Continue on Web
        </button>
      </div>
    `;
    document.body.appendChild(modal);

    document.getElementById('agroAppOnlyCloseBtn').onclick = () => modal.remove();
    const submitBtn = document.getElementById('waitlistSubmitBtn');
    if (submitBtn) {
      submitBtn.onclick = async () => {
        const val = (document.getElementById('waitlistContactInput').value || '').trim();
        if (!val) return;
        const payload = { feature_key: featureKey };
        if (val.includes('@')) payload.email = val;
        else payload.phone = val;
        const res = await fetch('/api/access/waitlist', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const msgEl = document.getElementById('waitlistStatusMsg');
        msgEl.textContent = res.ok ? 'Added to launch waitlist!' : 'Could not register right now.';
      };
    }
  }

  window.AgroAppAccess = {
    getMatrix,
    async checkAndPrompt(featureKey) {
      const matrix = await getMatrix();
      const info = matrix[featureKey];
      if (info && !info.allowed && info.mode === 'preview_app_required') {
        openDialog(featureKey, info);
        return false;
      }
      return true;
    },
  };
})();
