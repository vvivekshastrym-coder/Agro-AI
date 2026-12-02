/* Agro AI Mart (Phase 2) — website cart, checkout, orders, invoices and support.
   Same API as the Android app (/api/mart/v1). The server computes every price, total, tax and stock decision;
   this page only shows them. Online payment opens the gateway's own Checkout; success is confirmed by the
   server (signature + gateway lookup, or webhook), never by this page. All server text is escaped. */
(function () {
  'use strict';
  var API = '/api/mart/v1';
  var RZP_SRC = 'https://checkout.razorpay.com/v1/checkout.js';

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function rupees(p) {
    if (p == null) return '—';
    var r = Math.floor(p / 100), x = p % 100;
    return '₹' + r.toLocaleString('en-IN') + (x ? '.' + String(x).padStart(2, '0') : '');
  }
  // Same session as the main site (set by agroai.live sign-in: phone OTP or Google).
  function token() { try { return localStorage.getItem('agro_access_token') || localStorage.getItem('kisanToken') || localStorage.getItem('sb-access-token') || ''; } catch (e) { return ''; } }
  function newKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'k' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }
  function call(path, method, body, extraHeaders) {
    var h = { 'X-Agro-Client': 'web', 'Content-Type': 'application/json' };
    var t = token();
    if (t) h.Authorization = 'Bearer ' + t;
    Object.keys(extraHeaders || {}).forEach(function (k) { h[k] = extraHeaders[k]; });
    return fetch(API + path, { method: method || 'GET', headers: h, cache: 'no-store', body: body ? JSON.stringify(body) : undefined })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (b) {
          if (!r.ok) {
            var err = (b && b.detail && b.detail.error) || {};
            var e = new Error(err.message || (r.status === 401 ? 'Please sign in to continue.' : 'Something went wrong. Please try again.'));
            e.status = r.status; e.code = err.code; throw e;
          }
          return b;
        });
      });
  }
  function signInBox() {
    return '<div class="card"><h2>Sign in to order</h2><p class="muted">Sign in with your phone number or Google on Agro AI, then come back to this page.</p>' +
      '<a class="btn btn-primary" href="/login?next=' + encodeURIComponent('/mart.html' + location.hash) + '">Sign in</a></div>';
  }
  function fail(app, e) {
    app.innerHTML = '<p><a href="#">← Back to Mart</a></p>' + (e.status === 401 ? signInBox() :
      '<div class="card" role="alert"><h2>Could not load this page</h2><p class="muted">' + esc(e.message) + '</p></div>');
  }
  function nav() {
    return '<p class="small"><a href="#">← Mart</a> · <a href="#cart">Cart</a> · <a href="#orders">My orders</a> · <a href="#support">Help</a></p>';
  }

  // ── Add to cart (product page) ──────────────────────────────────────────
  function mountBuy(el, product, access) {
    if (!access || !access.ordering || !access.ordering.enabled || product.stock_status === 'out_of_stock') return;
    var min = product.min_order_qty || 1;
    el.innerHTML = '<div class="mart-tools"><label>Qty <input id="buyqty" type="number" min="' + esc(min) + '" max="999" value="' + esc(min) + '" style="width:80px" /></label>' +
      '<button class="btn btn-primary" id="addcart" type="button">Add to cart</button></div><p id="buymsg" class="small" role="status"></p>';
    el.querySelector('#addcart').addEventListener('click', function (ev) {
      var btn = ev.currentTarget, msg = el.querySelector('#buymsg');
      btn.disabled = true;
      call('/cart/items', 'POST', { product_id: product.id, qty: parseInt(el.querySelector('#buyqty').value, 10) || min })
        .then(function () { msg.innerHTML = 'Added. <a href="#cart">Go to cart</a>'; })
        .catch(function (e) { msg.innerHTML = e.status === 401 ? 'Please <a href="/login?next=' + encodeURIComponent('/mart.html' + location.hash) + '">sign in</a> to order.' : esc(e.message); })
        .then(function () { btn.disabled = false; });
    });
  }

  // ── Cart + checkout ─────────────────────────────────────────────────────
  var checkoutKey = null;   // one key per checkout attempt: a double-click replays, never double-orders

  function renderCart(app) {
    app.innerHTML = nav() + '<p class="muted">Loading cart…</p>';
    if (!token()) { app.innerHTML = nav() + signInBox(); return; }
    Promise.all([call('/cart'), call('/addresses')]).then(function (r) {
      var cart = r[0], addrs = r[1].addresses;
      if (!cart.items.length) { app.innerHTML = nav() + '<div class="card"><h2>Your cart is empty</h2><p class="muted">Browse the Mart and add products.</p></div>'; return; }
      var rows = cart.items.map(function (it) {
        return '<tr><td>' + esc(it.name) + (it.price_changed ? ' <span class="badge b-needs_info">price changed: now ' + esc(rupees(it.unit_price_paise)) + '</span>' : '') +
          (it.problem ? ' <span class="badge b-rejected">' + esc(it.problem.replace(/_/g, ' ')) + '</span>' : '') + '</td>' +
          '<td><input type="number" min="0" max="999" value="' + esc(it.qty) + '" data-pid="' + esc(it.product_id) + '" class="qty" style="width:64px" aria-label="Quantity" /></td>' +
          '<td style="text-align:right">' + esc(rupees(it.line_total_paise)) + '</td></tr>';
      }).join('');
      var addrOpts = addrs.map(function (a) {
        var sv = a.serviceability;
        return '<label class="check" style="display:block;margin:4px 0"><input type="radio" name="addr" value="' + esc(a.id) + '"' + (sv.serviceable ? '' : ' disabled') + ' /> ' +
          esc([a.name, a.line1, a.city, a.state, a.pincode].join(', ')) + (sv.serviceable ? '' : ' <span class="small muted">(not deliverable yet)</span>') + '</label>';
      }).join('');
      app.innerHTML = nav() +
        '<div class="card"><h2>Cart</h2><p class="small muted">Sold by ' + esc(cart.seller && cart.seller.business_name) + '. One order contains products from one seller.</p>' +
        '<table style="width:100%"><tbody>' + rows + '</tbody></table><p><b>Items: ' + esc(cart.items_total_display) + '</b></p></div>' +
        '<div class="card"><h2>Delivery address</h2>' + (addrOpts || '<p class="muted">No saved address yet.</p>') +
        '<details><summary>Add an address</summary><form id="addaddr" class="mart-tools">' +
        ['name|Full name', 'phone|Mobile number', 'line1|House / street', 'line2|Area (optional)', 'city|Village / city', 'district|District', 'state|State', 'pincode|PIN code']
          .map(function (f) { var k = f.split('|'); return '<input name="' + k[0] + '" placeholder="' + k[1] + '" aria-label="' + k[1] + '"' + (k[0] === 'line2' ? '' : ' required') + ' />'; }).join('') +
        '<button class="btn" type="submit">Save address</button></form></details></div>' +
        '<div class="card" id="quote"><p class="muted">Choose an address to see delivery charges and payment options.</p></div>';
      Array.prototype.forEach.call(app.querySelectorAll('.qty'), function (inp) {
        inp.addEventListener('change', function () {
          call('/cart/items/' + encodeURIComponent(inp.getAttribute('data-pid')), 'PATCH', { qty: parseInt(inp.value, 10) || 0 })
            .then(function () { renderCart(app); }).catch(function (e) { alert(e.message); renderCart(app); });
        });
      });
      app.querySelector('#addaddr').addEventListener('submit', function (e) {
        e.preventDefault();
        var fd = new FormData(e.target), body = {};
        fd.forEach(function (v, k) { if (v) body[k] = String(v).trim(); });
        call('/addresses', 'POST', body).then(function () { renderCart(app); }).catch(function (err) { alert(err.message); });
      });
      Array.prototype.forEach.call(app.querySelectorAll('input[name=addr]'), function (r) {
        r.addEventListener('change', function () { loadQuote(app, r.value); });
      });
    }).catch(function (e) { fail(app, e); });
  }

  function loadQuote(app, addressId) {
    var box = app.querySelector('#quote');
    box.innerHTML = '<p class="muted">Calculating…</p>';
    checkoutKey = newKey();
    call('/checkout/quote', 'POST', { address_id: addressId }).then(function (d) {
      var q = d.quote, m = q.payment_methods;
      var changes = q.price_changes.length ? '<p class="badge b-needs_info">Some prices changed since you added them. The total below uses today\'s prices.</p>' : '';
      box.innerHTML = '<h2>Order summary</h2>' + changes +
        '<p>Items ' + esc(rupees(q.items_total_paise)) + ' · Delivery ' + esc(rupees(q.delivery_fee_paise)) + (q.eta_days ? ' · arrives in about ' + esc(q.eta_days) + ' days' : '') + '</p>' +
        '<p class="price">Total ' + esc(q.total_display) + '</p><p class="small muted">Prices include GST (' + esc(rupees(q.gst_included_paise)) + ').</p>' +
        '<fieldset><legend>Payment</legend>' +
        '<label class="check"><input type="radio" name="pm" value="online"' + (m.online ? '' : ' disabled') + ' /> Pay online' + (m.online ? '' : ' (not available for this seller yet)') + '</label><br/>' +
        '<label class="check"><input type="radio" name="pm" value="pod"' + (m.pod ? '' : ' disabled') + ' /> Pay on Delivery' + (m.pod ? '' : ' (not available for this PIN or order value)') + '</label></fieldset>' +
        '<p class="small"><a href="/mart-policies.html" target="_blank" rel="noopener">Cancellation, return &amp; refund policy</a></p>' +
        '<button class="btn btn-primary" id="place" type="button" disabled>Place order</button><p id="placemsg" role="status" class="small"></p>';
      var place = box.querySelector('#place');
      Array.prototype.forEach.call(box.querySelectorAll('input[name=pm]'), function (r) { r.addEventListener('change', function () { place.disabled = false; }); });
      place.addEventListener('click', function () {
        var pm = box.querySelector('input[name=pm]:checked');
        if (!pm) return;
        place.disabled = true;
        box.querySelector('#placemsg').textContent = 'Placing your order…';
        call('/checkout', 'POST', { address_id: addressId, payment_method: pm.value, expected_total_paise: q.total_paise }, { 'Idempotency-Key': checkoutKey })
          .then(function (res) {
            if (res.payment) payOnline(res.order, res.payment);
            else location.hash = 'o/' + res.order.id;
          })
          .catch(function (e) {
            box.querySelector('#placemsg').textContent = e.message;
            if (e.code === 'PRICE_CHANGED' || e.code === 'TOTAL_CHANGED') loadQuote(app, addressId);
            else place.disabled = false;
          });
      });
    }).catch(function (e) { box.innerHTML = '<p role="alert">' + esc(e.message) + '</p>'; });
  }

  function loadScript(src) {
    return new Promise(function (ok, bad) {
      if (window.Razorpay) return ok();
      var s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = function () { bad(new Error('Payment window could not be opened.')); };
      document.head.appendChild(s);
    });
  }

  function payOnline(order, pay) {
    loadScript(RZP_SRC).then(function () {
      var rzp = new window.Razorpay({
        key: pay.key_id, order_id: pay.gateway_order_id, amount: pay.amount_paise, currency: pay.currency,
        name: 'Agro AI Mart', description: 'Order ' + order.order_number,
        handler: function (resp) {
          // The server verifies the signature AND asks the gateway before marking the order paid.
          call('/orders/' + order.id + '/payment/verify', 'POST', {
            razorpay_order_id: resp.razorpay_order_id, razorpay_payment_id: resp.razorpay_payment_id, razorpay_signature: resp.razorpay_signature,
          }).catch(function () { /* the webhook will still confirm it */ }).then(function () { location.hash = 'o/' + order.id; });
        },
        modal: { ondismiss: function () { location.hash = 'o/' + order.id; } },
      });
      rzp.open();
    }).catch(function () { location.hash = 'o/' + order.id; });
  }

  // ── Orders ──────────────────────────────────────────────────────────────
  function renderOrders(app) {
    if (!token()) { app.innerHTML = nav() + signInBox(); return; }
    app.innerHTML = nav() + '<p class="muted">Loading orders…</p>';
    call('/orders').then(function (d) {
      app.innerHTML = nav() + '<h1>My orders</h1>' + (d.orders.length ? d.orders.map(function (o) {
        return '<a class="card" style="display:block" href="#o/' + esc(o.id) + '"><b>' + esc(o.order_number) + '</b> · ' + esc(o.status_label) +
          '<br/><span class="small muted">' + esc(new Date(o.created_at).toLocaleString('en-IN')) + ' · ' + esc(o.total_display) + ' · ' + esc(o.items.length) + ' item(s)</span></a>';
      }).join('') : '<div class="card"><p class="muted">You have not placed any orders yet.</p></div>');
    }).catch(function (e) { fail(app, e); });
  }

  function renderOrder(app, id) {
    app.innerHTML = nav() + '<p class="muted">Loading order…</p>';
    call('/orders/' + encodeURIComponent(id)).then(function (d) {
      var o = d.order;
      var items = o.items.map(function (i) { return '<tr><td>' + esc(i.name) + ' × ' + esc(i.qty) + '</td><td style="text-align:right">' + esc(rupees(i.line_total_paise)) + '</td></tr>'; }).join('');
      var tl = o.timeline.map(function (e) { return '<li>' + esc(e.label) + ' <span class="small muted">' + esc(new Date(e.at).toLocaleString('en-IN')) + '</span></li>'; }).join('');
      app.innerHTML = nav() + '<div class="card"><h1>' + esc(o.order_number) + '</h1><p><b>' + esc(o.status_label) + '</b> · ' +
        esc(o.payment_method === 'pod' ? 'Pay on Delivery' : 'Online payment') + ' (' + esc(o.payment_status.replace(/_/g, ' ')) + ')</p>' +
        (o.status === 'pending_payment' ? '<p class="small">Complete payment before ' + esc(new Date(o.reservation_expires_at).toLocaleTimeString('en-IN')) + ' or the items are released.</p>' : '') +
        '<table style="width:100%"><tbody>' + items + '<tr><td>Delivery</td><td style="text-align:right">' + esc(rupees(o.delivery_fee_paise)) + '</td></tr>' +
        '<tr><td><b>Total</b> (incl. GST ' + esc(rupees(o.gst_included_paise)) + ')</td><td style="text-align:right"><b>' + esc(o.total_display) + '</b></td></tr></tbody></table>' +
        (o.delivery && o.delivery.tracking_number ? '<p>Shipped via ' + esc(o.delivery.courier) + ' · tracking ' + esc(o.delivery.tracking_number) + '</p>' : '') +
        (o.refunds.length ? '<p>Refunds: ' + o.refunds.map(function (r) { return esc(rupees(r.amount_paise)) + ' (' + esc(r.status.replace(/_/g, ' ')) + ')'; }).join(', ') + '</p>' : '') +
        '<ol class="small">' + tl + '</ol>' +
        '<div class="mart-tools">' + (o.invoice_number ? '<button class="btn" id="inv" type="button">Invoice</button>' : '') +
        (o.can_cancel ? '<button class="btn" id="cancel" type="button">Cancel order</button>' : '') +
        (o.can_return ? '<button class="btn" id="ret" type="button">Request return</button>' : '') +
        '<a class="btn" href="#support/new/' + esc(o.id) + '">Get help</a></div><div id="extra"></div></div>';
      function ask(label, path) {
        var reason = window.prompt(label);
        if (!reason || reason.trim().length < 3) return;
        call('/orders/' + o.id + path, 'POST', { reason: reason.trim() }).then(function () { renderOrder(app, id); }).catch(function (e) { alert(e.message); });
      }
      var c = app.querySelector('#cancel'); if (c) c.addEventListener('click', function () { ask('Why are you cancelling? (paid amounts are refunded)', '/cancel'); });
      var r = app.querySelector('#ret'); if (r) r.addEventListener('click', function () { ask('What is wrong with the item?', '/return'); });
      var i = app.querySelector('#inv'); if (i) i.addEventListener('click', function () { renderInvoice(app.querySelector('#extra'), o.id); });
    }).catch(function (e) { fail(app, e); });
  }

  function renderInvoice(el, orderId) {
    call('/orders/' + orderId + '/invoice').then(function (d) {
      var v = d.invoice, s = v.seller, b = v.buyer, p = v.platform || {};
      var rows = v.lines.map(function (l) {
        return '<tr><td>' + esc(l.name) + (l.hsn_code ? ' (HSN ' + esc(l.hsn_code) + ')' : '') + '</td><td>' + esc(l.qty) + '</td><td>' + esc(rupees(l.taxable_paise)) + '</td><td>' +
          esc(l.gst_rate_bps / 100) + '%</td><td>' + esc(rupees(l.cgst_paise + l.sgst_paise + l.igst_paise)) + '</td><td>' + esc(rupees(l.total_paise)) + '</td></tr>';
      }).join('');
      el.innerHTML = '<div class="card"><h2>' + esc(v.title) + ' ' + esc(v.invoice_number) + '</h2>' +
        '<p class="small">Seller: <b>' + esc(s.legal_name) + '</b>' + (s.gstin ? ', GSTIN ' + esc(s.gstin) : ' (not GST-registered)') + '<br/>' + esc(s.address) + '</p>' +
        '<p class="small">Bill to: ' + esc([b.name, b.line1, b.city, b.state, b.pincode].filter(Boolean).join(', ')) + '</p>' +
        '<table style="width:100%" class="small"><thead><tr><th>Item</th><th>Qty</th><th>Taxable</th><th>GST</th><th>Tax (' + (v.supply_type === 'intra' ? 'CGST+SGST' : 'IGST') + ')</th><th>Total</th></tr></thead><tbody>' + rows + '</tbody></table>' +
        '<p>Delivery ' + esc(rupees(v.totals.delivery_fee_paise)) + ' · <b>Grand total ' + esc(rupees(v.totals.grand_total_paise)) + '</b></p>' +
        '<p class="small muted">Marketplace: ' + esc(p.platform_legal_name || '') + (p.platform_gstin ? ', GSTIN ' + esc(p.platform_gstin) : '') + '. ' + esc(p.invoice_footer || '') + '</p>' +
        '<button class="btn" type="button" onclick="window.print()">Print</button></div>';
    }).catch(function (e) { el.innerHTML = '<p role="alert">' + esc(e.message) + '</p>'; });
  }

  // ── Support ─────────────────────────────────────────────────────────────
  function renderSupport(app, orderId, ticketId) {
    if (!token()) { app.innerHTML = nav() + signInBox(); return; }
    if (ticketId) {
      call('/support/tickets/' + encodeURIComponent(ticketId)).then(function (d) {
        var t = d.ticket;
        app.innerHTML = nav() + '<div class="card"><h1>' + esc(t.ticket_number) + ' — ' + esc(t.subject) + '</h1><p class="small">' + esc(t.status.replace(/_/g, ' ')) + '</p>' +
          t.messages.map(function (m) { return '<p><b>' + (m.author === 'admin' ? 'Agro AI support' : 'You') + '</b> <span class="small muted">' + esc(new Date(m.at).toLocaleString('en-IN')) + '</span><br/><span style="white-space:pre-wrap">' + esc(m.body) + '</span></p>'; }).join('') +
          (t.status === 'closed' ? '' : '<form id="msg"><textarea name="m" rows="3" style="width:100%" required maxlength="3000" aria-label="Your reply"></textarea><button class="btn btn-primary" type="submit">Send</button></form>') + '</div>';
        var f = app.querySelector('#msg');
        if (f) f.addEventListener('submit', function (e) {
          e.preventDefault();
          call('/support/tickets/' + t.id + '/messages', 'POST', { message: f.m.value }).then(function () { renderSupport(app, null, t.id); }).catch(function (err) { alert(err.message); });
        });
      }).catch(function (e) { fail(app, e); });
      return;
    }
    call('/support/tickets').then(function (d) {
      app.innerHTML = nav() + '<h1>Help &amp; support</h1>' +
        '<div class="card"><h2>New request</h2><form id="tk"><select name="topic" aria-label="Topic"><option value="order">Order</option><option value="payment">Payment</option>' +
        '<option value="return">Return / refund</option><option value="product">Product</option><option value="other">Other</option></select>' +
        '<input name="subject" placeholder="Subject" required minlength="3" maxlength="150" style="width:100%" aria-label="Subject" />' +
        '<textarea name="message" rows="4" placeholder="Tell us what happened" required minlength="5" maxlength="3000" style="width:100%" aria-label="Message"></textarea>' +
        '<button class="btn btn-primary" type="submit">Send</button></form></div>' +
        d.tickets.map(function (t) { return '<a class="card" style="display:block" href="#support/t/' + esc(t.id) + '"><b>' + esc(t.ticket_number) + '</b> · ' + esc(t.subject) + ' <span class="small muted">' + esc(t.status.replace(/_/g, ' ')) + '</span></a>'; }).join('');
      var f = app.querySelector('#tk');
      f.addEventListener('submit', function (e) {
        e.preventDefault();
        var body = { topic: f.topic.value, subject: f.subject.value.trim(), message: f.message.value.trim() };
        if (orderId) body.order_id = orderId;
        call('/support/tickets', 'POST', body).then(function (r) { location.hash = 'support/t/' + r.ticket.id; }).catch(function (err) { alert(err.message); });
      });
    }).catch(function (e) { fail(app, e); });
  }

  function route(app) {
    var h = location.hash, m;
    if (h === '#cart') { document.title = 'Cart — Agro AI Mart'; renderCart(app); return true; }
    if (h === '#orders') { document.title = 'My orders — Agro AI Mart'; renderOrders(app); return true; }
    if ((m = h.match(/^#o\/([A-Za-z0-9\-]{1,64})$/))) { renderOrder(app, m[1]); return true; }
    if (h === '#support') { renderSupport(app); return true; }
    if ((m = h.match(/^#support\/new\/([A-Za-z0-9\-]{1,64})$/))) { renderSupport(app, m[1]); return true; }
    if ((m = h.match(/^#support\/t\/([A-Za-z0-9\-]{1,64})$/))) { renderSupport(app, null, m[1]); return true; }
    return false;
  }

  window.MartCheckout = { route: route, mountBuy: mountBuy };
})();
