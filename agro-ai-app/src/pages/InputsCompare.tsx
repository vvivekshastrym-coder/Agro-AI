import { useEffect, useMemo, useState } from "react";
import { fetchInputProducts, InputProduct } from "../lib/inputsApi";

const CATEGORIES = ["All", "Seed", "Fertilizer", "Pesticide"] as const;

export default function InputsCompare() {
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [brand, setBrand] = useState("");
  const [crop, setCrop] = useState("");
  const [location, setLocation] = useState("");
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [sort, setSort] = useState<"price" | "relevance">("price");
  const [applied, setApplied] = useState({ query: "", brand: "", crop: "", location: "", minPrice: "", maxPrice: "" });
  const [products, setProducts] = useState<InputProduct[]>([]);
  const [selected, setSelected] = useState<InputProduct[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [timedOut, setTimedOut] = useState(false);
  const [refreshCount, setRefreshCount] = useState(0);
  const filtersKey = JSON.stringify({ category, ...applied, sort, refreshCount });

  useEffect(() => {
    const controller = new AbortController();
    let didTimeout = false;
    const timer = window.setTimeout(() => { didTimeout = true; setTimedOut(true); controller.abort(); }, 10000);
    setLoading(true); setTimedOut(false); setError(""); setProducts([]); setPage(1); setTotal(0);
    fetchInputProducts({ category: category || undefined, query: applied.query, brand: applied.brand, crop: applied.crop, location: applied.location, min_price: applied.minPrice ? Number(applied.minPrice) : undefined, max_price: applied.maxPrice ? Number(applied.maxPrice) : undefined, sort, page: 1, page_size: 20 }, controller.signal)
      .then(result => { setProducts(result.products); setTotal(result.total); })
      .catch((err: Error) => { if (didTimeout) setError("Product data is taking longer than expected."); else if (!controller.signal.aborted) setError(err.message); })
      .finally(() => { window.clearTimeout(timer); if (!controller.signal.aborted || didTimeout) setLoading(false); });
    return () => { window.clearTimeout(timer); controller.abort(); };
  // filtersKey includes all query state used by this request.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtersKey]);

  const comparisonProducts = useMemo(() => selected.slice(0, 4), [selected]);
  const applyFilters = () => { setApplied({ query: query.trim(), brand: brand.trim(), crop: crop.trim(), location: location.trim(), minPrice, maxPrice }); setRefreshCount(value => value + 1); };
  const toggleCompare = (product: InputProduct) => setSelected(current => current.some(item => item.product_id === product.product_id)
    ? current.filter(item => item.product_id !== product.product_id)
    : current.length < 4 ? [...current, product] : current);

  const loadMore = async () => {
    const nextPage = page + 1;
    setLoadingMore(true); setError("");
    try {
      const result = await fetchInputProducts({ category: category || undefined, query: applied.query, brand: applied.brand, crop: applied.crop, location: applied.location, min_price: applied.minPrice ? Number(applied.minPrice) : undefined, max_price: applied.maxPrice ? Number(applied.maxPrice) : undefined, sort, page: nextPage, page_size: 20 });
      setProducts(current => [...current, ...result.products]); setPage(nextPage); setTotal(result.total);
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to load more products."); }
    finally { setLoadingMore(false); }
  };

  return <div className="flex flex-col gap-4 p-4 lg:p-8">
    <div><div className="text-xs text-ink-soft">Farm inputs</div><h1 className="text-xl font-semibold text-forest">Inputs Compare</h1><p className="text-sm text-ink-soft">Compare products with reviewed identity and recent price evidence.</p></div>
    <div className="flex gap-2 overflow-x-auto">{CATEGORIES.map(item => <button key={item} onClick={() => setCategory(item === "All" ? "" : item)} className={`shrink-0 rounded-full border px-4 py-2 text-sm ${category === (item === "All" ? "" : item) ? "border-forest bg-forest text-white" : "border-line bg-white text-ink"}`}>{item}</button>)}</div>
    <section className="grid gap-2 rounded-2xl border border-line bg-white p-3 sm:grid-cols-2 lg:grid-cols-3">
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Search product or manufacturer" placeholder="Product or manufacturer" value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === "Enter" && applyFilters()} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Filter by brand" placeholder="Brand" value={brand} onChange={e => setBrand(e.target.value)} onKeyDown={e => e.key === "Enter" && applyFilters()} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Filter by crop" placeholder="Crop" value={crop} onChange={e => setCrop(e.target.value)} onKeyDown={e => e.key === "Enter" && applyFilters()} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Filter by seller location" placeholder="District or state" value={location} onChange={e => setLocation(e.target.value)} onKeyDown={e => e.key === "Enter" && applyFilters()} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" type="number" min="0" aria-label="Minimum pack price" placeholder="Min price ₹" value={minPrice} onChange={e => setMinPrice(e.target.value)} />
      <input className="rounded-lg border border-line px-3 py-2 text-sm" type="number" min="0" aria-label="Maximum pack price" placeholder="Max price ₹" value={maxPrice} onChange={e => setMaxPrice(e.target.value)} />
      <select className="rounded-lg border border-line px-3 py-2 text-sm" aria-label="Sort products" value={sort} onChange={e => setSort(e.target.value as "price" | "relevance")}><option value="price">Price per unit</option><option value="relevance">Product name</option></select>
      <button onClick={applyFilters} className="rounded-lg bg-forest px-4 py-2 text-sm font-semibold text-white">Search</button>
    </section>
    {comparisonProducts.length > 1 && <section className="overflow-x-auto rounded-2xl border border-line bg-white p-4" aria-label="Selected product comparison"><div className="mb-2 flex items-center justify-between"><h2 className="font-semibold">Compare ({comparisonProducts.length})</h2><button className="text-xs text-forest underline" onClick={() => setSelected([])}>Clear</button></div><div className="grid gap-2 sm:grid-cols-2">{comparisonProducts.map(p => <div key={p.product_id} className="rounded-lg bg-cream p-3 text-sm"><strong>{p.title}</strong><p>{p.pack_size} · ₹{p.current_price.toLocaleString("en-IN")}</p><p>₹{p.price_per_unit?.toLocaleString("en-IN") ?? "—"} / {p.unit || "unit"}</p></div>)}</div></section>}
    {loading && <div role="status" className="rounded-2xl border border-line bg-white p-5 text-sm text-ink-soft">Loading verified products…</div>}
    {timedOut && <div role="alert" className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm">Product data is taking longer than expected. Please retry.<button onClick={applyFilters} className="ml-2 font-semibold underline">Retry</button></div>}
    {!loading && error && !timedOut && <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm">Unable to load agricultural products. {error}<button onClick={applyFilters} className="ml-2 font-semibold underline">Retry</button></div>}
    {!loading && !error && !products.length && <div role="status" className="rounded-2xl border border-line bg-white p-5 text-sm text-ink-soft">No verified products are currently available for this category or location. Please check again later.</div>}
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{products.map(p => <article key={p.product_id} className="rounded-2xl border border-line bg-white p-4 shadow-sm">
      <div className="flex justify-between gap-2"><h2 className="font-semibold text-forest">{p.title}</h2><label className="shrink-0 text-xs"><input type="checkbox" checked={selected.some(item => item.product_id === p.product_id)} onChange={() => toggleCompare(p)} disabled={!selected.some(item => item.product_id === p.product_id) && selected.length >= 4}/> Compare</label></div>
      <p className="mt-1 text-xs text-ink-soft">{p.brand} · {p.manufacturer} · {p.pack_size}</p>
      <p className="my-3 text-xl font-bold">₹{p.current_price.toLocaleString("en-IN")} <span className="text-sm font-normal">/ pack</span></p>
      {p.price_per_unit != null && <p className="text-sm">₹{p.price_per_unit.toLocaleString("en-IN")} / {p.unit}</p>}
      <p className="mt-2 text-xs text-ink-soft">Seller: {p.seller_name} · {p.seller?.district || ""}{p.seller?.state ? `, ${p.seller.state}` : ""}</p>
      <p className="text-xs text-ink-soft">Availability: {p.in_stock === true ? "In stock" : p.in_stock === false ? "Out of stock" : "Not provided"}</p>
      <p className="text-xs text-ink-soft">Price verified: {p.price_verified_at ? new Date(p.price_verified_at).toLocaleString() : "Unknown"}</p>
      {p.price_source_url?.startsWith("https://") && <a className="mt-2 inline-block text-xs text-forest underline" href={p.price_source_url} target="_blank" rel="noopener noreferrer">{p.metadata?.data_source || "Price source"}</a>}
      {p.category === "Pesticide" && <p className="mt-1 text-xs text-ink-soft">Registration: {p.registration_reference}</p>}
    </article>)}</div>
    {!loading && products.length < total && <button disabled={loadingMore} onClick={() => void loadMore()} className="rounded-lg border border-forest px-4 py-2 text-sm font-semibold text-forest">{loadingMore ? "Loading…" : "Load more"}</button>}
  </div>;
}
