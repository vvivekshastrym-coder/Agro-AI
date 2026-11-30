import React, { useEffect, useState } from 'react';
import { RefreshCw, ShieldCheck, TriangleAlert } from 'lucide-react';
import { adminFetch } from '../lib/api';

type CatalogProduct = {
  id: string; title: string; category: string; brand: string; manufacturer: string; pack_size: string;
  current_price: number | null; price_status: string; verification_status: string; price_verified_at?: string | null; is_verified: boolean;
  image_url?: string | null; in_stock?: boolean | null; availability_verified_at?: string | null;
  source_url?: string | null; price_source_url?: string | null; registration_reference?: string | null;
  seller?: { name: string; license_number?: string; district?: string; state?: string; is_verified: boolean; is_active: boolean } | null;
};
type CatalogData = {
  provider_status: string;
  metrics: { total: number; by_category: Record<string, number>; verified_products: number; verified_prices: number; unverified_products: number; missing_prices: number; stale_prices: number; duplicate_groups: number; eligibility?: Record<string, number> };
  products: CatalogProduct[];
};
type CatalogInquiry = { id: string; message: string; status: string; created_at?: string | null; farmer_id: string; farmer_name?: string | null; product?: string | null; seller?: string | null };
type ProductEdit = { title: string; image_url: string };

const inputClass = 'min-w-0 rounded-lg border border-[#D6D3D1] bg-white px-3 py-2 text-sm';
const cardClass = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';

export const InputsCatalog: React.FC = () => {
  const [data, setData] = useState<CatalogData | null>(null);
  const [inquiries, setInquiries] = useState<CatalogInquiry[]>([]);
  const [productEdits, setProductEdits] = useState<Record<string, ProductEdit>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState({ title: '', category: 'Fertilizer', brand: '', manufacturer: '', pack_size: '', pack_size_value: '', unit: 'kg', image_url: '', source_url: '', registration_reference: '', suitable_crops: '', seller_name: '', seller_type: 'Authorized dealer', license_number: '', district: '', state: 'Karnataka' });
  const [reviewEvidence, setReviewEvidence] = useState<Record<string, { current_price: string; price_source_url: string; seller_active: boolean; in_stock: string }>>({});

  const load = async () => {
    setBusy(true);
    try {
      const res = await adminFetch('/api/admin/inputs-catalog');
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail || 'Unable to load input catalog.');
      setData(body);
      setProductEdits(prev => Object.fromEntries(body.products.map((p: CatalogProduct) => [p.id, prev[p.id] || { title: p.title, image_url: p.image_url || '' }])));
      setReviewEvidence(prev => Object.fromEntries(body.products.map((p: CatalogProduct) => [p.id, {
        current_price: prev[p.id]?.current_price || '',
        price_source_url: prev[p.id]?.price_source_url || p.price_source_url || '',
        seller_active: prev[p.id]?.seller_active ?? Boolean(p.seller?.is_active),
        in_stock: prev[p.id]?.in_stock ?? (p.in_stock === true ? 'true' : p.in_stock === false ? 'false' : ''),
      }])));
    } catch (e: any) { setNotice(e.message || 'Unable to load input catalog.'); }
    finally { setBusy(false); }
  };
  const loadInquiries = async () => {
    try {
      const res = await adminFetch('/api/admin/inputs-catalog/inquiries');
      const body = await res.json();
      if (res.ok) setInquiries(body.inquiries || []);
    } catch { /* Catalog review remains usable if no inquiries exist yet. */ }
  };
  useEffect(() => { void load(); void loadInquiries(); }, []);

  const submitDraft = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setNotice('');
    try {
      const body = { ...draft, image_url: draft.image_url || null, pack_size_value: draft.pack_size_value ? Number(draft.pack_size_value) : null, suitable_crops: draft.suitable_crops.split(",").map(crop => crop.trim()).filter(Boolean) };
      const res = await adminFetch('/api/admin/inputs-catalog/products', { method: 'POST', body: JSON.stringify(body) });
      const payload = await res.json();
      if (!res.ok) throw new Error(typeof payload?.detail === 'string' ? payload.detail : 'Unable to save draft.');
      setNotice(payload.message || 'Draft saved for review.');
      setDraft({ title: '', category: 'Fertilizer', brand: '', manufacturer: '', pack_size: '', pack_size_value: '', unit: 'kg', image_url: '', source_url: '', registration_reference: '', suitable_crops: '', seller_name: '', seller_type: 'Authorized dealer', license_number: '', district: '', state: 'Karnataka' });
      await load();
    } catch (e: any) { setNotice(e.message || 'Unable to save draft.'); }
    finally { setBusy(false); }
  };

  const review = async (product: CatalogProduct, approve: boolean) => {
    const evidence = reviewEvidence[product.id] || { current_price: '', price_source_url: '', seller_active: false, in_stock: '' };
    setBusy(true); setNotice('');
    try {
      const priceReady = Boolean(evidence.current_price && evidence.price_source_url);
      const body = {
        product_verified: approve,
        seller_verified: approve,
        seller_active: evidence.seller_active,
        title: productEdits[product.id]?.title || product.title,
        image_url: productEdits[product.id]?.image_url ?? product.image_url ?? '',
        ...(evidence.in_stock !== '' ? { in_stock: evidence.in_stock === 'true' } : {}),
        price_status: approve && priceReady && evidence.seller_active ? 'verified_current' : 'unverified',
        ...(approve && priceReady && evidence.seller_active ? { current_price: Number(evidence.current_price), price_source_url: evidence.price_source_url } : {}),
        ...(product.registration_reference ? { registration_reference: product.registration_reference } : {}),
      };
      const res = await adminFetch(`/api/admin/inputs-catalog/products/${encodeURIComponent(product.id)}/review`, { method: 'PATCH', body: JSON.stringify(body) });
      const payload = await res.json();
      if (!res.ok) throw new Error(typeof payload?.detail === 'string' ? payload.detail : 'Unable to review product.');
      setNotice(approve ? (priceReady ? 'Product, seller, and price approved.' : 'Product and seller approved; no current price will be shown until price evidence is entered.') : 'Product listing rejected and hidden.');
      await load();
    } catch (e: any) { setNotice(e.message || 'Unable to review product.'); }
    finally { setBusy(false); }
  };

  const metrics = data?.metrics;
  const metricCards = [
    ['Product records', metrics?.total ?? 0], ['Verified products', metrics?.verified_products ?? 0],
    ['Verified current prices', metrics?.verified_prices ?? 0], ['Unverified records', metrics?.unverified_products ?? 0],
    ['Missing prices', metrics?.missing_prices ?? 0], ['Stale prices', metrics?.stale_prices ?? 0],
    ['Duplicate groups', metrics?.duplicate_groups ?? 0],
    ['Visible to farmers', metrics?.eligibility?.visible_to_farmers ?? 0],
    ['Verified + active sellers', metrics?.eligibility?.verified_active_sellers ?? 0],
    ['Available with fresh check', metrics?.eligibility?.available_with_recent_check ?? 0],
  ];

  return <main className="h-full overflow-y-auto p-5 md:p-8">
    <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div><p className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">Super Admin</p><h1 className="mt-1 text-2xl font-bold text-[#081C15]">Inputs Data Management</h1><p className="mt-1 text-sm text-[#6B7280]">Review product identity, seller credentials, and current price evidence separately.</p></div>
      <button onClick={() => void load()} disabled={busy} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm"><RefreshCw size={15} /> Refresh</button>
    </header>
    {notice && <p role="status" className="mb-4 rounded-lg bg-[#ECFDF3] p-3 text-sm text-[#166534]">{notice}</p>}
    <section className={`${cardClass} mb-5 flex gap-3 border-amber-300 bg-amber-50`}><TriangleAlert size={20} className="shrink-0 text-amber-700"/><p className="text-sm text-amber-950">{data?.provider_status || 'Checking product source status…'} Farmer listings only include approved product records and HTTPS price evidence verified within the last 7 days.</p></section>
    <section className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{metricCards.map(([label, value]) => <article className={cardClass} key={label}><p className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">{label}</p><p className="mt-3 text-2xl font-bold text-[#081C15]">{value}</p></article>)}</section>
    <section className={`${cardClass} mb-6`}><h2 className="mb-3 font-semibold">Product category coverage</h2><p className="text-sm text-[#4B5563]">{Object.entries(data?.metrics.by_category || {}).map(([key, value]) => `${key}: ${value}`).join(' · ') || 'No product records have been submitted.'}</p><p className="mt-2 text-xs text-[#6B7280]">No live manufacturer, dealer, or marketplace feeds are configured in this deployment.</p></section>
    <form onSubmit={submitDraft} className={`${cardClass} mb-6`}><h2 className="mb-1 font-semibold">Add a product record for review</h2><p className="mb-4 text-xs text-[#6B7280]">Drafts remain hidden from farmers until a Super Admin reviews the product, seller, and price evidence.</p>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        <input className={inputClass} required placeholder="Product name" value={draft.title} onChange={e=>setDraft({...draft,title:e.target.value})}/>
        <select className={inputClass} value={draft.category} onChange={e=>setDraft({...draft,category:e.target.value})}><option>Seed</option><option>Fertilizer</option><option>Pesticide</option></select>
        <input className={inputClass} required placeholder="Brand" value={draft.brand} onChange={e=>setDraft({...draft,brand:e.target.value})}/>
        <input className={inputClass} required placeholder="Manufacturer" value={draft.manufacturer} onChange={e=>setDraft({...draft,manufacturer:e.target.value})}/>
        <input className={inputClass} placeholder="Suitable crops, comma separated" value={draft.suitable_crops} onChange={e=>setDraft({...draft,suitable_crops:e.target.value})}/>
        <input className={inputClass} type="url" pattern="https://.*" placeholder="HTTPS product image URL (optional)" value={draft.image_url} onChange={e=>setDraft({...draft,image_url:e.target.value})}/>
        <input className={inputClass} required placeholder="Pack size, e.g. 1 kg" value={draft.pack_size} onChange={e=>setDraft({...draft,pack_size:e.target.value})}/>
        <div className="flex gap-2"><input className={`${inputClass} w-full`} type="number" min="0.001" step="any" placeholder="Pack quantity" value={draft.pack_size_value} onChange={e=>setDraft({...draft,pack_size_value:e.target.value})}/><select className={inputClass} value={draft.unit} onChange={e=>setDraft({...draft,unit:e.target.value})}><option>kg</option><option>g</option><option>litre</option><option>ml</option><option>pack</option></select></div>
        <input className={inputClass} required type="url" pattern="https://.*" placeholder="HTTPS product source URL" value={draft.source_url} onChange={e=>setDraft({...draft,source_url:e.target.value})}/>
        {draft.category === 'Pesticide' && <input className={inputClass} required placeholder="Registration reference" value={draft.registration_reference} onChange={e=>setDraft({...draft,registration_reference:e.target.value})}/>}
        <input className={inputClass} required placeholder="Seller name" value={draft.seller_name} onChange={e=>setDraft({...draft,seller_name:e.target.value})}/>
        <input className={inputClass} required placeholder="Seller type" value={draft.seller_type} onChange={e=>setDraft({...draft,seller_type:e.target.value})}/>
        <input className={inputClass} required placeholder="Seller licence number" value={draft.license_number} onChange={e=>setDraft({...draft,license_number:e.target.value})}/>
        <input className={inputClass} required placeholder="District" value={draft.district} onChange={e=>setDraft({...draft,district:e.target.value})}/>
        <input className={inputClass} required placeholder="State" value={draft.state} onChange={e=>setDraft({...draft,state:e.target.value})}/>
      </div>
      <button disabled={busy} className="mt-3 rounded-lg bg-[#1B4332] px-4 py-2 text-sm font-semibold text-white">Save draft</button>
    </form>
    <section className={cardClass}><h2 className="mb-3 font-semibold">Product review queue</h2>{data?.products.length ? <div className="space-y-3">{data.products.map(p=><article className="rounded-xl border p-4" key={p.id}>
      <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="font-semibold">{p.title} <span className="text-xs font-normal text-[#6B7280]">· {p.category}</span></h3><p className="text-sm text-[#4B5563]">{p.brand} · {p.manufacturer} · {p.pack_size}</p><p className="text-xs text-[#6B7280]">Seller: {p.seller?.name || 'Missing'} · Licence: {p.seller?.license_number || 'Missing'} · {p.seller?.district || ''}, {p.seller?.state || ''}</p><p className="mt-1 text-xs">Product: {p.verification_status} · Price: {p.price_status} · Registration: {p.registration_reference || 'not recorded'}</p><a className="text-xs text-blue-700 underline" href={p.source_url?.startsWith('https://') ? p.source_url : '#'} target="_blank" rel="noopener noreferrer">Product source</a></div><ShieldCheck size={18} className={p.is_verified ? 'text-green-700' : 'text-amber-700'}/></div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2"><input className={inputClass} placeholder="Product name" value={productEdits[p.id]?.title || ''} onChange={e=>setProductEdits({...productEdits,[p.id]:{...(productEdits[p.id]||{image_url:''}),title:e.target.value}})}/><input className={inputClass} type="url" pattern="https://.*" placeholder="HTTPS product image URL (blank removes image)" value={productEdits[p.id]?.image_url || ''} onChange={e=>setProductEdits({...productEdits,[p.id]:{...(productEdits[p.id]||{title:p.title}),image_url:e.target.value}})}/><input className={inputClass} type="number" min="0.01" step="0.01" placeholder="Verified price" value={reviewEvidence[p.id]?.current_price || ''} onChange={e=>setReviewEvidence({...reviewEvidence,[p.id]:{...(reviewEvidence[p.id]||{price_source_url:'',seller_active:false,in_stock:''}),current_price:e.target.value}})}/><input className={inputClass} type="url" pattern="https://.*" placeholder="HTTPS price evidence URL" value={reviewEvidence[p.id]?.price_source_url || p.price_source_url || ''} onChange={e=>setReviewEvidence({...reviewEvidence,[p.id]:{...(reviewEvidence[p.id]||{current_price:'',seller_active:false,in_stock:''}),price_source_url:e.target.value}})}/><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={reviewEvidence[p.id]?.seller_active ?? false} onChange={e=>setReviewEvidence({...reviewEvidence,[p.id]:{...(reviewEvidence[p.id]||{current_price:'',price_source_url:'',in_stock:''}),seller_active:e.target.checked}})}/> Seller is currently active</label><select className={inputClass} value={reviewEvidence[p.id]?.in_stock ?? ''} onChange={e=>setReviewEvidence({...reviewEvidence,[p.id]:{...(reviewEvidence[p.id]||{current_price:'',price_source_url:'',seller_active:false}),in_stock:e.target.value}})}><option value="">Availability not verified</option><option value="true">Available (checked today)</option><option value="false">Unavailable</option></select><button disabled={busy} onClick={()=>void review(p,true)} className="rounded-lg bg-[#1B4332] px-3 py-2 text-xs font-semibold text-white">{p.is_verified ? 'Update review' : 'Approve'}</button><button disabled={busy} onClick={()=>void review(p,false)} className="rounded-lg border border-red-300 px-3 py-2 text-xs font-semibold text-red-700">Reject</button></div>
    </article>)}</div> : <p className="text-sm text-[#6B7280]">No product records to review.</p>}</section>
    <section className={`${cardClass} mt-6`}><div className="mb-3 flex items-center justify-between"><h2 className="font-semibold">Farmer product inquiries</h2><button onClick={() => void loadInquiries()} className="text-sm text-[#1B4332] underline">Refresh inquiries</button></div>{inquiries.length ? <div className="space-y-2">{inquiries.map(item=><article key={item.id} className="rounded-lg border p-3 text-sm"><p className="font-medium">{item.product || 'Product'} · {item.seller || 'Seller'}</p><p className="text-[#4B5563]">{item.message}</p><p className="mt-1 text-xs text-[#6B7280]">{item.farmer_name || item.farmer_id} · {item.status} · {item.created_at ? new Date(item.created_at).toLocaleString() : 'Time unavailable'}</p></article>)}</div> : <p className="text-sm text-[#6B7280]">No farmer inquiries have been received.</p>}</section>
  </main>;
};
