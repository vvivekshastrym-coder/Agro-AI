/* Agro AI Mart — website catalogue. Uses the same API as the Android app: /api/mart/v1/*.
   Ordering shows "Ordering opens soon" until the server enables checkout; cart/orders live in mart-checkout.js.
   All text from the server is escaped before rendering. */
(function () {
  'use strict';
  var API = '/api/mart/v1';
  var app = document.getElementById('app');
  var live = document.getElementById('live');
  var state = { q: '', category: '', sort: 'newest', inStock: false, pincode: '', minPrice: '', maxPrice: '', sellerType: '', page: 1, cats: [], access: null, compliance: null };

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function get(path) {
    return fetch(API + path, { headers: { 'X-Agro-Client': 'web' }, cache: 'no-store' }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (body) {
        if (!r.ok) {
          var e = new Error((body && body.detail && body.detail.error && body.detail.error.message) || 'Something went wrong. Please try again.');
          e.status = r.status; throw e;
        }
        return body;
      });
    });
  }
  function orderingBox(access) {
    var o = (access && access.ordering) || { enabled: false, message: 'Ordering opens soon' };
    return '<div class="soon">' + esc(o.enabled ? 'Ordering available' : (o.message || 'Ordering opens soon')) + '</div>';
  }
  function priceHtml(p) {
    return '<span class="price">' + esc(p.price_display) + '</span>' +
      (p.mrp_display ? '<span class="mrp">' + esc(p.mrp_display) + '</span>' : '') +
      (p.discount_percent ? '<span class="off">' + esc(p.discount_percent) + '% off</span>' : '') +
      ' <span class="small muted">/ ' + esc(p.pack_size || p.unit) + '</span>';
  }
  function photo(p) {
    var ph = p.photos && p.photos[0];
    return ph ? '<img loading="lazy" src="' + esc(ph.url) + '" alt="' + esc(p.name) + '" width="' + esc(ph.width || 400) + '" height="' + esc(ph.height || 300) + '" />'
      : '<div class="mart-ph" aria-hidden="true"></div>';
  }
  function stockLabel(s) {
    return s === 'out_of_stock' ? '<span class="badge b-rejected">Out of stock</span>' : s === 'low_stock' ? '<span class="badge b-needs_info">Few left</span>' : '';
  }

  function renderShell() {
    app.innerHTML =
      '<h1>Agro AI Mart</h1>' +
      '<p class="muted">Farm inputs, tools and produce from sellers verified by the Agro AI team. ' +
      'Prices and stock are set by each seller and checked by our team before listing.</p>' +
      '<p><a class="btn btn-outline" href="#seller">Sell on Agro AI Mart</a></p>' +
      '<div class="mart-cats" id="cats" role="toolbar" aria-label="Categories"></div>' +
      '<form class="mart-tools" id="tools" role="search">' +
      '<input type="search" id="q" placeholder="Search products or brands" aria-label="Search products" maxlength="80" />' +
      '<input id="pin" inputmode="numeric" maxlength="6" placeholder="Delivery PIN (optional)" aria-label="Delivery PIN code" />' +
      '<input id="minPrice" type="number" min="0" step="0.01" placeholder="Min price ₹" aria-label="Minimum price" />' +
      '<input id="maxPrice" type="number" min="0" step="0.01" placeholder="Max price ₹" aria-label="Maximum price" />' +
      '<select id="sellerType" aria-label="Seller type"><option value="">All seller types</option><option value="general">General sellers</option><option value="fertilizer_only">Fertiliser-only sellers</option></select>' +
      '<select id="sort" aria-label="Sort"><option value="newest">Newest</option><option value="price_asc">Price: low to high</option>' +
      '<option value="price_desc">Price: high to low</option><option value="name">Name</option></select>' +
      '<label class="check"><input type="checkbox" id="instock" /> In stock</label>' +
      '<button class="btn btn-primary" type="submit">Search</button></form>' +
      '<div id="results" aria-busy="true"></div>';
    document.getElementById('tools').addEventListener('submit', function (e) {
      e.preventDefault();
      state.q = document.getElementById('q').value.trim();
      state.pincode = document.getElementById('pin').value.trim();
      state.minPrice = document.getElementById('minPrice').value;
      state.maxPrice = document.getElementById('maxPrice').value;
      state.sellerType = document.getElementById('sellerType').value;
      state.sort = document.getElementById('sort').value;
      state.inStock = document.getElementById('instock').checked;
      state.page = 1;
      loadProducts();
    });
    var searchTimer;
    ['q', 'pin', 'minPrice', 'maxPrice'].forEach(function (id) {
      document.getElementById(id).addEventListener('input', function () {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(function () { document.getElementById('tools').requestSubmit(); }, 350);
      });
    });
    document.getElementById('sellerType').addEventListener('change', function () { document.getElementById('tools').requestSubmit(); });
    document.getElementById('sort').addEventListener('change', function () { document.getElementById('tools').requestSubmit(); });
    document.getElementById('instock').addEventListener('change', function () { document.getElementById('tools').requestSubmit(); });
  }

  function renderCats() {
    var el = document.getElementById('cats');
    if (!el) return;
    var html = '<button type="button" data-cat="" aria-pressed="' + (!state.category) + '">All</button>';
    state.cats.forEach(function (c) {
      html += '<button type="button" data-cat="' + esc(c.slug) + '" aria-pressed="' + (state.category === c.slug) + '">' +
        esc(c.icon) + ' ' + esc(c.name) + ' <span class="small">(' + esc(c.product_count) + ')</span></button>';
    });
    el.innerHTML = html;
    Array.prototype.forEach.call(el.querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () { state.category = b.getAttribute('data-cat'); state.page = 1; renderCats(); loadProducts(); });
    });
  }

  function loadProducts() {
    var res = document.getElementById('results');
    res.setAttribute('aria-busy', 'true');
    var qs = new URLSearchParams({ sort: state.sort, page: String(state.page), page_size: '24' });
    if (state.q) qs.set('q', state.q);
    if (state.category) qs.set('category', state.category);
    if (state.inStock) qs.set('in_stock', 'true');
    if (state.pincode) qs.set('pincode', state.pincode);
    if (state.minPrice !== '') qs.set('min_price_paise', String(Math.round(Number(state.minPrice) * 100)));
    if (state.maxPrice !== '') qs.set('max_price_paise', String(Math.round(Number(state.maxPrice) * 100)));
    if (state.sellerType) qs.set('seller_type', state.sellerType);
    get('/products?' + qs.toString()).then(function (d) {
      res.setAttribute('aria-busy', 'false');
      if (!d.items.length) {
        res.innerHTML = '<div class="card"><h2>No products yet</h2><p class="muted">' +
          (state.q || state.category || state.pincode ? 'Nothing matches these filters. Try clearing the search or choosing another category.'
            : 'Sellers are being verified. Approved products will appear here — we never show placeholder products or prices.') + '</p></div>';
        live.textContent = 'No products found';
        return;
      }
      var html = '<p class="small muted">' + esc(d.total) + ' product' + (d.total === 1 ? '' : 's') + '</p><div class="mart-grid">';
      d.items.forEach(function (p) {
        html += '<button type="button" class="mart-card" data-id="' + esc(p.id) + '">' + photo(p) + '<div class="body">' +
          '<span class="name">' + esc(p.name) + '</span>' +
          (p.brand ? '<span class="small muted">' + esc(p.brand) + '</span>' : '') +
          '<span>' + priceHtml(p) + '</span>' +
          '<span class="small muted">' + esc(p.seller ? p.seller.business_name + ' · ' + p.seller.district : '') + '</span>' +
          stockLabel(p.stock_status) + '</div></button>';
      });
      html += '</div>';
      var pages = Math.ceil(d.total / d.page_size);
      if (pages > 1) {
        html += '<div class="actions">' + (state.page > 1 ? '<button class="btn btn-outline" id="prev">Previous</button>' : '') +
          '<span class="small muted">Page ' + state.page + ' of ' + pages + '</span>' +
          (state.page < pages ? '<button class="btn btn-outline" id="next">Next</button>' : '') + '</div>';
      }
      res.innerHTML = html;
      live.textContent = d.total + ' products found';
      Array.prototype.forEach.call(res.querySelectorAll('.mart-card'), function (b) {
        b.addEventListener('click', function () { location.hash = 'p/' + b.getAttribute('data-id'); });
      });
      var prev = document.getElementById('prev'), next = document.getElementById('next');
      if (prev) prev.addEventListener('click', function () { state.page--; loadProducts(); });
      if (next) next.addEventListener('click', function () { state.page++; loadProducts(); });
    }).catch(function (e) {
      res.setAttribute('aria-busy', 'false');
      res.innerHTML = '<div class="alert alert-error">' + esc(e.message) + '</div>';
    });
  }

  function renderDetail(id) {
    app.innerHTML = '<p class="muted">Loading…</p>';
    get('/products/' + encodeURIComponent(id)).then(function (d) {
      var p = d.product, s = p.seller || {}, gc = state.compliance && state.compliance.grievance_contact;
      var photos = p.photos.map(function (ph) { return '<img src="' + esc(ph.url) + '" alt="' + esc(p.name) + '" />'; }).join('');
      var attrs = p.attributes.map(function (a) { return '<dt>' + esc(a.label) + '</dt><dd>' + esc(a.value) + '</dd>'; }).join('');
      app.innerHTML =
        '<p><a href="#" id="back">← Back to Mart</a></p>' +
        '<div class="card">' + (photos ? '<div class="detail-photos">' + photos + '</div>' : '') +
        '<h1>' + esc(p.name) + '</h1>' + (p.brand ? '<p class="muted">' + esc(p.brand) + ' · ' + esc(p.category && p.category.name) + '</p>' : '') +
        '<p>' + priceHtml(p) + ' ' + stockLabel(p.stock_status) + '</p>' +
        (p.claims.length ? '<p><span class="badge b-approved">Verified claim: ' + esc(p.claims.join(', ')) + '</span></p>' : '') +
        (p.description ? '<p style="white-space:pre-wrap">' + esc(p.description) + '</p>' : '') +
        (attrs ? '<h3>Product details</h3><dl class="attrs">' + attrs + '</dl>' : '') +
        '<p class="small muted">No ratings yet — only verified purchasers will be able to rate.</p>' +
        orderingBox(d.access) + '<div id="buy"></div></div>' +
        '<div class="card"><h3>Sold by</h3><p><b>' + esc(s.business_name) + '</b> (' + esc(s.legal_name) + ')<br/>' +
        esc(s.seller_type) + ' · ' + esc([s.city, s.district, s.state, s.pincode].filter(Boolean).join(', ')) +
        (s.gstin ? '<br/>GSTIN ' + esc(s.gstin) : '') + '<br/><span class="small muted">Seller ID ' + esc(s.seller_code) + '</span></p>' +
        '<p class="small muted">' + esc(p.notice) + '</p>' +
        '<p class="small">Returns: ' + (p.returns && p.returns.allowed === false ? 'not accepted for this category' :
          p.returns && p.returns.allowed ? 'within ' + esc(p.returns.window_hours) + ' hours' : 'policy to be published') +
        ' · <a href="/mart-policies.html">Return, refund &amp; grievance policy (draft)</a></p>' +
        '<p class="small">Grievances: ' + (gc ? esc([gc.name, gc.designation, gc.email, gc.phone].filter(Boolean).join(' · ')) :
          esc((state.compliance && state.compliance.grievance_message) || 'Contact details will be published before ordering opens.')) + '</p></div>';
      document.getElementById('back').addEventListener('click', function (e) { e.preventDefault(); location.hash = ''; });
      if (window.MartCheckout) window.MartCheckout.mountBuy(document.getElementById('buy'), p, d.access);
      document.title = p.name + ' — Agro AI Mart';
      app.focus();
    }).catch(function (e) {
      app.innerHTML = '<p><a href="#">← Back to Mart</a></p><div class="card"><h2>' +
        (e.status === 404 ? 'This product is not available' : 'Could not load this product') + '</h2><p class="muted">' + esc(e.message) + '</p></div>';
    });
  }

  function route() {
    if (window.MartSeller && window.MartSeller.route()) return;
    var m = location.hash.match(/^#p\/([A-Za-z0-9\-]{1,64})$/);
    if (m) { renderDetail(m[1]); return; }
    if (window.MartCheckout && window.MartCheckout.route(app)) return;
    document.title = 'Agro AI Mart — Farm inputs, tools and produce';
    renderShell();
    renderCats();
    loadProducts();
  }

  Promise.all([get('/config'), get('/categories')]).then(function (r) {
    state.access = r[0].access; state.compliance = r[0].compliance;
    state.cats = r[1].categories;
    window.addEventListener('hashchange', route);
    route();
  }).catch(function (e) {
    app.innerHTML = '<div class="card"><h2>Agro AI Mart is not available right now</h2><p class="muted">' + esc(e.message) + '</p></div>';
  });
})();
