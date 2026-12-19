import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  addToCart, fetchMartCategories, fetchMartConfig, fetchMartProduct, fetchMartProducts, mediaUrl,
  MartAccess, MartCategory, MartConfig, MartError, MartProduct,
} from "../lib/martApi";

// Agro AI Mart: browse, then cart/checkout (MartOrders.tsx) once the server enables checkout.
type Sort = "newest" | "price_asc" | "price_desc" | "name";

function Price({ p }: { p: MartProduct }) {
  return <p className="text-lg font-bold">{p.price_display}
    {p.mrp_display && <span className="ml-1 text-sm font-normal text-ink-soft line-through">{p.mrp_display}</span>}
    {p.discount_percent ? <span className="ml-1 text-sm font-normal text-forest">{p.discount_percent}% off</span> : null}
    <span className="ml-1 text-sm font-normal text-ink-soft">/ {p.pack_size || p.unit}</span></p>;
}

function Ordering({ access }: { access: MartAccess | null }) {
  const o = access?.ordering;
  return <div className="mt-3 rounded-lg bg-cream py-2 text-center text-sm font-semibold text-forest">
    {o?.enabled ? "Ordering available" : (o?.message || "Ordering opens soon")}</div>;
}

function AddToCart({ p, access }: { p: MartProduct; access: MartAccess }) {
  const [qty, setQty] = useState(Math.max(1, p.min_order_qty));
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  if (!access.ordering.enabled || p.stock_status === "out_of_stock") return null;
  const add = () => {
    setBusy(true); setMsg("");
    addToCart(p.id, qty).then(() => setMsg("added")).catch(e => setMsg((e as MartError).message)).finally(() => setBusy(false));
  };
  return <div className="mt-3 flex flex-wrap items-center gap-2">
    <input aria-label="Quantity" type="number" min={p.min_order_qty} max={999} value={qty} onChange={e => setQty(parseInt(e.target.value, 10) || p.min_order_qty)}
      className="w-20 rounded-lg border border-line px-2 py-2 text-sm" />
    <button disabled={busy} onClick={add} className="rounded-lg bg-forest px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Add to cart</button>
    {msg === "added" ? <Link to="/mart/cart" className="text-sm font-semibold text-forest underline">Added — go to cart</Link>
      : msg && <span role="status" className="text-sm text-red-700">{msg}</span>}
  </div>;
}

function Detail({ id, config, onBack }: { id: string; config: MartConfig | null; onBack: () => void }) {
  const [data, setData] = useState<{ access: MartAccess; product: MartProduct } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const ctrl = new AbortController();
    fetchMartProduct(id, ctrl.signal).then(setData).catch(e => {
      if (!ctrl.signal.aborted) setError(e instanceof MartError && e.status === 404 ? "This product is not available." : (e as Error).message);
    });
    return () => ctrl.abort();
  }, [id]);
  const back = <button onClick={onBack} className="text-sm font-semibold text-forest underline">← Back to Mart</button>;
  if (error) return <div className="flex flex-col gap-3 p-4 lg:p-8">{back}<div role="alert" className="rounded-2xl border border-line bg-white p-4 text-sm">{error}</div></div>;
  if (!data) return <div className="p-4 text-sm text-ink-soft" role="status">Loading…</div>;
  const p = data.product, s = p.seller, gc = config?.compliance.grievance_contact;
  return <div className="flex flex-col gap-4 p-4 lg:p-8">
    {back}
    <article className="rounded-2xl border border-line bg-white p-4 shadow-sm">
      {p.photos.length > 0 && <div className="flex gap-2 overflow-x-auto">{p.photos.map(ph =>
        <img key={ph.id} src={mediaUrl(ph.url)} alt={p.name} className="h-56 rounded-xl object-cover" />)}</div>}
      <h1 className="mt-3 text-xl font-semibold text-forest">{p.name}</h1>
      <p className="text-xs text-ink-soft">{[p.brand, p.category?.name].filter(Boolean).join(" · ")}</p>
      <Price p={p} />
      {p.stock_status === "out_of_stock" && <p className="text-sm text-red-700">Out of stock</p>}
      {p.claims.length > 0 && <p className="mt-1 text-xs font-semibold text-forest">Verified claim: {p.claims.join(", ")}</p>}
      {p.description && <p className="mt-2 whitespace-pre-wrap text-sm">{p.description}</p>}
      {p.attributes.length > 0 && <dl className="mt-3 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-sm">{p.attributes.map(a =>
        <div key={a.key} className="contents"><dt className="text-ink-soft">{a.label}</dt><dd>{String(a.value)}</dd></div>)}</dl>}
      <p className="mt-3 text-xs text-ink-soft">No ratings yet — only verified purchasers will be able to rate.</p>
      <Ordering access={data.access} />
      <AddToCart p={p} access={data.access} />
    </article>
    {s && <section className="rounded-2xl border border-line bg-white p-4 text-sm">
      <h2 className="font-semibold">Sold by</h2>
      <p><strong>{s.business_name}</strong> ({s.legal_name})</p>
      <p className="text-ink-soft">{s.seller_type} · {[s.city, s.district, s.state, s.pincode].filter(Boolean).join(", ")}</p>
      {s.gstin && <p className="text-ink-soft">GSTIN {s.gstin}</p>}
      <p className="text-xs text-ink-soft">Seller ID {s.seller_code}</p>
      <p className="mt-2 text-xs text-ink-soft">{p.notice}</p>
      <p className="mt-2 text-xs">Returns: {p.returns?.allowed === false ? "not accepted for this category" : p.returns?.allowed ? `within ${p.returns.window_hours} hours` : "policy to be published"}</p>
      <p className="text-xs">Grievances: {gc ? [gc.name, gc.designation, gc.email, gc.phone].filter(Boolean).join(" · ") : (config?.compliance.grievance_message || "Contact details will be published before ordering opens.")}</p>
    </section>}
  </div>;
}

export default function Mart() {
  const [config, setConfig] = useState<MartConfig | null>(null);
  const [categories, setCategories] = useState<MartCategory[]>([]);
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [pincode, setPincode] = useState("");
  const [sort, setSort] = useState<Sort>("newest");
  const [inStock, setInStock] = useState(false);
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [sellerType, setSellerType] = useState<"" | "general" | "fertilizer_only">("");
  const [applied, setApplied] = useState({ q: "", pincode: "", minPrice: "", maxPrice: "" });
  const [items, setItems] = useState<MartProduct[]>([]);
  const [access, setAccess] = useState<MartAccess | null>(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([fetchMartConfig(ctrl.signal), fetchMartCategories(ctrl.signal)])
      .then(([cfg, cats]) => { setConfig(cfg); setCategories(Array.isArray(cats?.categories) ? cats.categories : []); })
      .catch(e => { if (!ctrl.signal.aborted) setError((e as Error).message); });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setPage(1);
      setApplied({ q: query.trim(), pincode: pincode.trim(), minPrice, maxPrice });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [query, pincode, minPrice, maxPrice]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true); setError("");
    fetchMartProducts({ q: applied.q, category, sort, in_stock: inStock, pincode: applied.pincode,
      min_price_paise: applied.minPrice ? Math.round(Number(applied.minPrice) * 100) : undefined,
      max_price_paise: applied.maxPrice ? Math.round(Number(applied.maxPrice) * 100) : undefined,
      seller_type: sellerType || undefined, page, page_size: 24 }, ctrl.signal)
      .then(r => { const got = Array.isArray(r?.items) ? r.items : []; setItems(cur => (page === 1 ? got : [...cur, ...got])); setTotal(Number(r?.total) || 0); setAccess(r?.access); })
      .catch(e => { if (!ctrl.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!ctrl.signal.aborted) setLoading(false); });
    return () => ctrl.abort();
  }, [applied, category, sort, inStock, sellerType, page]);

  if (selected) return <Detail id={selected} config={config} onBack={() => setSelected(null)} />;
  const apply = () => { setPage(1); setApplied({ q: query.trim(), pincode: pincode.trim(), minPrice, maxPrice }); };

  return <div className="flex flex-col gap-4 p-4 lg:p-8">
    <div><div className="text-xs text-ink-soft">Marketplace</div><h1 className="text-xl font-semibold text-forest">Agro AI Mart</h1>
      <p className="text-sm text-ink-soft">Farm inputs, tools and produce from sellers verified by the Agro AI team.</p>
      <div className="mt-2 flex gap-3 text-sm font-semibold text-forest"><Link to="/mart/seller">Seller workspace / Apply</Link>{access?.ordering.enabled && <><Link to="/mart/cart">Cart</Link><Link to="/mart/orders">My orders</Link><Link to="/mart/help">Help</Link></>}</div>
    </div>
    <div className="flex gap-2 overflow-x-auto">
      <button onClick={() => { setCategory(""); setPage(1); }} className={`shrink-0 rounded-full border px-4 py-2 text-sm ${category === "" ? "border-forest bg-forest text-white" : "border-line bg-white text-ink"}`}>All</button>
      {categories.map(c => <button key={c.id} onClick={() => { setCategory(c.slug); setPage(1); }}
        className={`shrink-0 rounded-full border px-4 py-2 text-sm ${category === c.slug ? "border-forest bg-forest text-white" : "border-line bg-white text-ink"}`}>{c.icon} {c.name} ({c.product_count})</button>)}
    </div>
    <section className="grid gap-2 rounded-2xl border border-line bg-white p-3 sm:grid-cols-2 lg:grid-cols-4">
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Search products" placeholder="Search products or brands" maxLength={80} value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === "Enter" && apply()} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Delivery PIN code" placeholder="Delivery PIN (optional)" inputMode="numeric" maxLength={6} value={pincode} onChange={e => setPincode(e.target.value.replace(/\D/g, ""))} onKeyDown={e => e.key === "Enter" && apply()} />
      <select className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Sort products" value={sort} onChange={e => { setSort(e.target.value as Sort); setPage(1); }}>
        <option value="newest">Newest</option><option value="price_asc">Price: low to high</option><option value="price_desc">Price: high to low</option><option value="name">Name</option></select>
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Minimum price" placeholder="Min price ₹" type="number" min="0" step="0.01" value={minPrice} onChange={e => setMinPrice(e.target.value)} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Maximum price" placeholder="Max price ₹" type="number" min="0" step="0.01" value={maxPrice} onChange={e => setMaxPrice(e.target.value)} />
      <select className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Seller type" value={sellerType} onChange={e => { setSellerType(e.target.value as typeof sellerType); setPage(1); }}>
        <option value="">All seller types</option><option value="general">General sellers</option><option value="fertilizer_only">Fertiliser-only sellers</option></select>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={inStock} onChange={e => { setInStock(e.target.checked); setPage(1); }} /> In stock only</label>
      <button onClick={apply} className="rounded-lg bg-forest px-4 py-2 text-sm font-semibold text-white">Search</button>
    </section>
    {error && <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm">{error}</div>}
    {loading && page === 1 && <div role="status" aria-label="Loading products" className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[1, 2, 3, 4].map(i => <div key={i} className="h-48 animate-pulse rounded-2xl border border-line bg-white" />)}</div>}
    {!loading && !error && items.length === 0 && <div role="status" className="rounded-2xl border border-line bg-white p-5 text-sm text-ink-soft">
      {applied.q || category || applied.pincode ? "Nothing matches these filters yet." : "Sellers are being verified. Approved products will appear here — we never show placeholder products or prices."}</div>}
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{items.map(p => {
      const ph = p.photos[0];
      return <button key={p.id} onClick={() => setSelected(p.id)} className="flex flex-col overflow-hidden rounded-2xl border border-line bg-white text-left shadow-sm">
        {ph ? <img src={mediaUrl(ph.url)} alt={p.name} loading="lazy" className="aspect-[4/3] w-full object-cover" /> : <div className="aspect-[4/3] w-full bg-cream" />}
        <div className="p-3"><div className="text-sm font-semibold">{p.name}</div>
          {p.brand && <div className="text-xs text-ink-soft">{p.brand}</div>}
          <Price p={p} />
          <div className="text-xs text-ink-soft">{p.seller?.business_name} · {p.seller?.district}</div>
          {p.stock_status === "out_of_stock" && <div className="text-xs text-red-700">Out of stock</div>}
        </div></button>;
    })}</div>
    {items.length > 0 && items.length < total && <button disabled={loading} onClick={() => setPage(p => p + 1)} className="rounded-lg border border-forest px-4 py-2 text-sm font-semibold text-forest">{loading ? "Loading…" : "Load more"}</button>}
    {items.length > 0 && <Ordering access={access} />}
  </div>;
}
