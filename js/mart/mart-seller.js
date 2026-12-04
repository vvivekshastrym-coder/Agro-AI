/* Seller workspace for the shared /api/mart/v1 marketplace. */
(function () {
  'use strict';
  var API = '/api/mart/v1';
  var app = document.getElementById('app');
  var state = { data: null, cats: [], products: [], mobileOnAccount: false };
  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function token() { try { return localStorage.getItem('agro_access_token') || localStorage.getItem('kisanToken') || localStorage.getItem('sb-access-token') || ''; } catch (_) { return ''; } }
  function request(path, method, body, form) {
    var headers = { 'X-Agro-Client': 'web' }, t = token();
    if (t) headers.Authorization = 'Bearer ' + t;
    if (body && !form) headers['Content-Type'] = 'application/json';
    return fetch(API + path, { method: method || 'GET', headers: headers, body: form || (body ? JSON.stringify(body) : undefined), cache: 'no-store' })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) { var e = new Error(d?.detail?.error?.message || 'Could not complete this request.'); e.status = r.status; throw e; } return d; }); });
  }
  function nav() { return '<p class="small"><a href="#">← Back to Mart</a> · <a href="#seller">Seller workspace</a></p>'; }
  function fail(e) {
    app.innerHTML = nav() + '<div class="card" role="alert"><h2>Seller workspace is unavailable</h2><p class="muted">' + esc(e.message) + '</p>' +
      (e.status === 401 ? '<a class="btn btn-primary" href="/login?next=' + encodeURIComponent('/mart.html#seller') + '">Sign in</a>' : '<button class="btn btn-outline" id="seller-retry">Try again</button>') + '</div>';
    app.querySelector('#seller-retry')?.addEventListener('click', route);
  }
  function route() {
    if (location.hash !== '#seller') return false;
    document.title = 'Seller workspace — Agro AI Mart';
    app.innerHTML = nav() + '<p class="muted">Loading seller workspace…</p>';
    request('/seller/me').then(function (d) {
      state.data = d; state.mobileOnAccount = !!d.mobile_on_account;
      if (!d.seller) return renderRegistration();
      return Promise.all([request('/seller/categories'), request('/seller/products')]).then(function (r) { state.cats = r[0].categories; state.products = r[1].products; renderDashboard(); });
    }).catch(fail);
    return true;
  }
  function renderRegistration() {
    app.innerHTML = nav() + '<div class="card"><h1>Seller application</h1><p class="muted">Apply to sell on Agro AI Mart. We verify your details and documents before any listing can be published.</p>' +
      '<form id="seller-register" class="mart-tools"><select name="seller_type" aria-label="Seller type"><option value="general">General agro seller</option><option value="fertilizer_only">Fertiliser-only seller</option></select>' +
      [['legal_name','Legal name'],['business_name','Business name'],['contact_name','Contact name'],['email','Email'],['address_line','Business address'],['village_city','Village / city'],['district','District'],['state','State'],['pincode','PIN code'],['gstin','GSTIN (if applicable)'],['pan','PAN'],['upi_id','UPI ID for future settlements']].map(function (x) { return '<label>' + x[1] + '<input name="' + x[0] + '" ' + (x[0] === 'pincode' ? 'inputmode="numeric" maxlength="6"' : '') + ' /></label>'; }).join('') +
      (!state.mobileOnAccount ? '<label>Mobile number<input name="mobile" inputmode="tel" required /></label><label>SMS code<input name="otp" inputmode="numeric" maxlength="6" /></label><button type="button" id="seller-send-otp">Send SMS code</button>' : '') +
      '<label class="check"><input type="checkbox" name="accept_seller_terms" required /> I accept the seller terms.</label><label class="check"><input type="checkbox" name="declare_information_true" required /> I confirm these details are accurate.</label>' +
      '<button class="btn btn-primary" type="submit">Create application</button><p id="seller-status" class="small" role="status"></p></form></div>';
    var form = app.querySelector('#seller-register'), status = app.querySelector('#seller-status');
    var send = app.querySelector('#seller-send-otp');
    if (send) send.addEventListener('click', function () {
      function sendSms() { request('/seller/phone/send-otp', 'POST', { phone: form.mobile.value }).then(function () { status.textContent = 'SMS code sent.'; }).catch(function (e) { status.textContent = e.message; }); }
      if (!window.AgroOtp) return sendSms();
      window.AgroOtp.use(form.mobile.value,
        function (code) { form.otp.value = code; status.textContent = 'Mobile number verified. Create your application within 10 minutes.'; },
        function (msg) { status.textContent = msg; }
      ).then(function (used) { if (!used) sendSms(); });
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault(); var f = new FormData(form), b = {};
      ['seller_type','legal_name','business_name','contact_name','email','mobile','otp','address_line','village_city','district','state','pincode','gstin','pan','upi_id'].forEach(function (k) { var v = String(f.get(k) || '').trim(); if (v) b[k] = v; });
      b.accept_seller_terms = f.has('accept_seller_terms'); b.declare_information_true = f.has('declare_information_true');
      request('/seller/register', 'POST', b).then(function () { route(); }).catch(function (err) { status.textContent = err.message; });
    });
  }
  function renderDashboard() {
    var s = state.data.seller;
    app.innerHTML = nav() + '<div class="card"><h1>Seller workspace</h1><p><b>' + esc(s.business_name) + '</b> · ' + esc(s.seller_code) + ' · <b>' + esc(s.status.replace(/_/g, ' ')) + '</b></p>' +
      (s.status_reason ? '<p role="status">Review feedback: ' + esc(s.status_reason) + '</p>' : '') +
      '<h2>Verification documents</h2><p class="small muted">Documents are private and visible to the authorised review team only.</p><form id="seller-doc" class="mart-tools"><select name="doc_type"><option value="id_proof">Identity proof</option><option value="address_proof">Address proof</option><option value="gst_certificate">GST certificate</option><option value="pan_card">PAN card</option><option value="fertilizer_licence">Fertiliser licence</option><option value="seed_licence">Seed licence</option><option value="pesticide_licence">Pesticide licence</option><option value="other_licence">Other licence</option></select><input name="file" type="file" accept="image/jpeg,image/png,image/webp,application/pdf" required /><button class="btn">Upload privately</button></form>' +
      '<ul>' + state.data.documents.map(function (d) { return '<li>' + esc(d.doc_type.replace(/_/g, ' ')) + ': ' + esc(d.status) + (d.reject_reason ? ' · ' + esc(d.reject_reason) : '') + '</li>'; }).join('') + '</ul>' +
      '<h3>Licence details</h3><form id="seller-license" class="mart-tools"><select name="licence_type"><option value="fertilizer_licence">Fertiliser dealer</option><option value="seed_licence">Seed</option><option value="pesticide_licence">Pesticide</option><option value="fssai_licence">FSSAI</option><option value="other_licence">Other</option></select><input name="licence_number" placeholder="Licence number" minlength="4" required /><input name="valid_until" type="date" aria-label="Valid until (optional)" /><select name="document_id"><option value="">Link uploaded licence document</option>' + state.data.documents.filter(function (d) { return /licence/.test(d.doc_type); }).map(function (d) { return '<option value="' + esc(d.id) + '">' + esc(d.doc_type.replace(/_/g, ' ') + ' · ' + d.status) + '</option>'; }).join('') + '</select><button class="btn btn-outline">Save licence details</button></form>' +
      '<ul>' + state.data.licences.map(function (l) { return '<li>' + esc(l.licence_type.replace(/_/g, ' ')) + ': ' + esc(l.status) + '</li>'; }).join('') + '</ul>' +
      (state.data.missing_documents.length ? '<p class="small">Still needed: ' + state.data.missing_documents.map(esc).join(', ') + '</p>' : '') +
      (s.status === 'draft' || s.status === 'needs_info' ? '<button id="seller-submit" class="btn btn-primary" type="button">Submit for review</button>' : '') + '</div>' +
      '<div class="card"><h2>Category permissions</h2><p class="small muted">Each category requires Admin approval before you can create a listing.</p>' + state.cats.map(function (c) {
        return '<div class="actions"><span>' + esc(c.icon) + ' ' + esc(c.name) + ' · ' + esc(c.permission || 'not requested') + '</span>' + (!c.permission && c.allowed_for_my_type ? '<button class="btn btn-outline" data-cat="' + esc(c.id) + '"' + (!c.publishing_enabled ? ' disabled' : '') + '>Request</button>' : '') + '</div>';
      }).join('') + '</div>' +
      '<div class="card"><h2>Your products</h2>' + (state.products.length ? state.products.map(function (p) { return '<div class="actions"><b>' + esc(p.name) + '</b> · ' + esc(p.status) + ' · ₹' + esc((p.price_paise / 100).toFixed(2)) + ' · stock ' + esc(p.stock_qty) + (p.review_reason ? '<br/>Feedback: ' + esc(p.review_reason) : '') +
        ((p.status === 'draft' || p.status === 'needs_changes') ? ' <button class="btn btn-outline" data-submit="' + esc(p.id) + '">Submit for review</button>' : '') + '</div>'; }).join('') : '<p class="muted">No products yet.</p>') +
      '<h3>Create product draft</h3><form id="seller-product" class="mart-tools"><select name="category_id" required><option value="">Approved category</option>' + state.cats.filter(function (c) { return c.permission === 'approved' && c.allowed_for_my_type && c.publishing_enabled; }).map(function (c) { return '<option value="' + esc(c.id) + '">' + esc(c.name) + '</option>'; }).join('') + '</select>' +
      '<input name="name" placeholder="Product name" minlength="3" required /><input name="brand" placeholder="Brand" /><input name="unit" placeholder="Unit (kg, packet, piece…)" value="piece" required /><input name="pack_size" placeholder="Pack size" /><input name="price" type="number" min="0.01" step="0.01" placeholder="Price ₹" required /><input name="stock_qty" type="number" min="0" value="0" placeholder="Stock" /><textarea name="description" placeholder="Description" maxlength="4000"></textarea><textarea name="attributes" placeholder="Category attributes as JSON (for example {&quot;net_quantity&quot;:&quot;1 kg&quot;})">{}</textarea><input name="photos" type="file" accept="image/jpeg,image/png,image/webp" multiple /><button class="btn btn-primary">Save draft and upload photos</button></form><p id="product-status" class="small" role="status"></p></div>';
    app.querySelector('#seller-doc')?.addEventListener('submit', function (e) { e.preventDefault(); var f = e.currentTarget, data = new FormData(f); request('/seller/me/documents', 'POST', null, data).then(route).catch(function (x) { alert(x.message); }); });
    app.querySelector('#seller-license')?.addEventListener('submit', function (e) { e.preventDefault(); var f = e.currentTarget; request('/seller/me/licences', 'POST', { licence_type: f.licence_type.value, licence_number: f.licence_number.value.trim(), valid_until: f.valid_until.value || null, document_id: f.document_id.value || null }).then(route).catch(function (x) { alert(x.message); }); });
    app.querySelector('#seller-submit')?.addEventListener('click', function () { request('/seller/me/submit', 'POST', {}).then(route).catch(function (e) { alert(e.message); }); });
    app.querySelectorAll('[data-cat]').forEach(function (b) { b.addEventListener('click', function () { request('/seller/me/categories', 'POST', { category_id: b.getAttribute('data-cat') }).then(route).catch(function (e) { alert(e.message); }); }); });
    app.querySelectorAll('[data-submit]').forEach(function (b) { b.addEventListener('click', function () { request('/seller/products/' + b.getAttribute('data-submit') + '/submit', 'POST', {}).then(route).catch(function (e) { alert(e.message); }); }); });
    app.querySelector('#seller-product')?.addEventListener('submit', function (e) {
      e.preventDefault(); var f = e.currentTarget, d = new FormData(f), attrs;
      try { attrs = JSON.parse(String(d.get('attributes') || '{}')); } catch (_) { app.querySelector('#product-status').textContent = 'Product attributes must be valid JSON.'; return; }
      var payload = { category_id: d.get('category_id'), name: d.get('name'), brand: d.get('brand') || null, description: d.get('description') || null,
        unit: d.get('unit'), pack_size: d.get('pack_size') || null, attributes: attrs, claims: [], price_paise: Math.round(Number(d.get('price')) * 100), stock_qty: Number(d.get('stock_qty')) || 0 };
      request('/seller/products', 'POST', payload).then(function (p) {
        var files = Array.from(f.photos.files || []), chain = Promise.resolve();
        files.forEach(function (file) { var fd = new FormData(); fd.set('file', file); chain = chain.then(function () { return request('/seller/products/' + p.id + '/photos', 'POST', null, fd); }); });
        return chain.then(route);
      }).catch(function (err) { app.querySelector('#product-status').textContent = err.message; });
    });
  }
  window.MartSeller = { route: route };
})();
