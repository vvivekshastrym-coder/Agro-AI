import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Eye, FileText, Image as ImageIcon, PackagePlus, RefreshCw, ShieldAlert, XCircle } from 'lucide-react';
import { adminFetch } from '../lib/api';
import { AnalyticsPanel, DeliveriesLogisticsPanel, DisputesPanel, SettlementsPanel } from './MartPhase3Panels';

// Agro AI Mart marketplace console — Phase 1 (sellers, permissions, products, photos) + Phase 2 (orders, refunds, support, delivery).
// Every action is authorised server-side (/api/admin/mart/v1). This page only renders what the server allows;
// private documents and photos open through 5-minute signed links. Gateway keys are never shown here.

type Json = Record<string, any>;
const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const input = 'w-full rounded-lg border border-[#E7E5E4] px-3 py-2 text-sm focus:border-[#1F4D2B] focus:outline-none';
const btn = 'inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50';
const API = '/api/admin/mart/v1';
const TABS = [
  ['overview', 'Overview'], ['sellers', 'Seller applications'], ['permissions', 'Category permissions'],
  ['queue', 'Product queue'], ['catalogue', 'Catalogue'], ['orders', 'Orders'],
  ['settlements', 'Settlements'], ['disputes', 'Disputes'], ['deliveries', 'Deliveries'], ['analytics', 'Analytics'],
  ['support', 'Support'], ['delivery', 'Delivery & payments'],
  ['categories', 'Categories'], ['settings', 'Settings'], ['audit', 'Audit log'],
] as const;
type Tab = typeof TABS[number][0];

const rupees = (p?: number | null) => (p == null ? '—' : `₹${(p / 100).toLocaleString('en-IN', { minimumFractionDigits: p % 100 ? 2 : 0 })}`);
const fmt = (s?: string | null) => (s ? new Date(s).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—');

async function call(url: string, method = 'GET', body?: unknown): Promise<Json> {
  const res = await adminFetch(`${API}${url}`, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || (typeof data?.detail === 'string' ? data.detail : '') || `Request failed (${res.status})`);
  return data;
}

const Badge: React.FC<{ s: string }> = ({ s }) => {
  const tone = ['approved', 'verified'].includes(s) ? 'bg-emerald-50 text-emerald-700'
    : ['rejected', 'suspended', 'revoked'].includes(s) ? 'bg-red-50 text-red-700'
    : ['needs_info', 'needs_changes'].includes(s) ? 'bg-amber-50 text-amber-800' : 'bg-stone-100 text-stone-700';
  return <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{s.replace(/_/g, ' ')}</span>;
};

const Empty: React.FC<{ text: string }> = ({ text }) => <p className="py-6 text-center text-sm text-[#6B7280]">{text}</p>;

export const MartMarketplace: React.FC = () => {
  const [tab, setTab] = useState<Tab>('overview');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const run = useCallback(async (fn: () => Promise<unknown>, ok?: string) => {
    setError(''); setNotice('');
    try { await fn(); if (ok) setNotice(ok); } catch (e: any) { setError(e.message || 'Something went wrong.'); }
  }, []);
  return (
    <div className="space-y-4">
      <div className={card}>
        <h1 className="text-xl font-bold text-[#1B4332]">Agro AI Mart — Marketplace</h1>
        <p className="mt-1 text-sm text-[#6B7280]">Three separate approvals: seller → category permission → each product. Ordering stays off until Super Admin switches checkout on.
          Marketplace approval is a quality check, not legal authorisation.</p>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {TABS.map(([id, label]) => (
            <button key={id} onClick={() => setTab(id)} className={`rounded-full px-3 py-1 text-xs font-semibold ${tab === id ? 'bg-[#1F4D2B] text-white' : 'border border-[#E7E5E4] text-[#1F4D2B]'}`}>{label}</button>
          ))}
        </div>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-800">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</div>}
      {tab === 'overview' && <Overview run={run} />}
      {tab === 'sellers' && <Sellers run={run} />}
      {tab === 'permissions' && <Permissions run={run} />}
      {tab === 'queue' && <Products run={run} queue />}
      {tab === 'catalogue' && <Products run={run} />}
      {tab === 'orders' && <Orders run={run} />}
      {tab === 'settlements' && <SettlementsPanel run={run} />}
      {tab === 'disputes' && <DisputesPanel run={run} />}
      {tab === 'deliveries' && <DeliveriesLogisticsPanel run={run} />}
      {tab === 'analytics' && <AnalyticsPanel run={run} />}
      {tab === 'support' && <Support run={run} />}
      {tab === 'delivery' && <Delivery run={run} />}
      {tab === 'categories' && <Categories run={run} />}
      {tab === 'settings' && <Settings run={run} />}
      {tab === 'audit' && <Audit run={run} />}
    </div>
  );
};

type RunFn = (fn: () => Promise<unknown>, ok?: string) => Promise<void>;

const Overview: React.FC<{ run: RunFn }> = ({ run }) => {
  const [d, setD] = useState<Json | null>(null);
  useEffect(() => { void run(async () => setD(await call('/overview'))); }, [run]);
  if (!d) return <div className={card}>Loading…</div>;
  const block = (title: string, m: Json) => (
    <div className={card}><div className="text-xs font-semibold uppercase text-[#6B7280]">{title}</div>
      {Object.keys(m).length === 0 ? <p className="mt-2 text-sm text-[#6B7280]">None yet.</p> :
        <ul className="mt-2 space-y-1 text-sm">{Object.entries(m).map(([k, v]) => <li key={k} className="flex justify-between"><Badge s={k} /><b>{String(v)}</b></li>)}</ul>}
    </div>);
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {block('Sellers', d.sellers)}{block('Category permissions', d.category_permissions)}{block('Products', d.products)}
      <div className={card}><div className="text-xs font-semibold uppercase text-[#6B7280]">Customer-visible products</div><div className="mt-2 text-3xl font-bold">{d.customer_visible_products}</div></div>
      <div className={card}><div className="text-xs font-semibold uppercase text-[#6B7280]">Photos awaiting review</div><div className="mt-2 text-3xl font-bold">{d.photos_pending}</div></div>
      <div className={card}><div className="text-xs font-semibold uppercase text-[#6B7280]">Flags</div>
        <ul className="mt-2 text-sm"><li>Web: <b>{d.settings.mart_web_mode}</b></li><li>App: <b>{d.settings.mart_app_mode}</b></li>
          <li>Checkout: <b>{d.settings.mart_checkout_enabled ? 'on' : 'off (Phase 2)'}</b></li></ul></div>
    </div>
  );
};

const openSigned = async (url: string) => {
  const r = await call(url);
  const href = r.url.startsWith('/api/') ? r.url : r.url;
  window.open(href, '_blank', 'noopener,noreferrer');
};

const Sellers: React.FC<{ run: RunFn }> = ({ run }) => {
  const [status, setStatus] = useState('submitted');
  const [items, setItems] = useState<Json[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const load = useCallback(() => run(async () => setItems((await call(`/sellers?status=${status}`)).items)), [run, status]);
  useEffect(() => { void load(); }, [load]);
  if (sel) return <SellerDetail id={sel} run={run} onBack={() => { setSel(null); void load(); }} />;
  return (
    <div className={card}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {['submitted', 'under_review', 'needs_info', 'approved', 'rejected', 'suspended'].map(s =>
          <button key={s} onClick={() => setStatus(s)} className={`rounded-full px-3 py-1 text-xs ${status === s ? 'bg-[#1F4D2B] text-white' : 'border'}`}>{s.replace('_', ' ')}</button>)}
        <button onClick={() => void load()} className="ml-auto"><RefreshCw size={14} /></button>
      </div>
      {items.length === 0 ? <Empty text="No seller applications in this status." /> : (
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr className="border-b text-left"><th className="py-2 pr-3">Seller</th><th className="pr-3">Type</th><th className="pr-3">Area</th><th className="pr-3">Submitted</th><th className="pr-3">Status</th><th /></tr></thead>
          <tbody>{items.map(s => (
            <tr key={s.id} className="border-b last:border-0">
              <td className="py-2 pr-3"><div className="font-semibold">{s.business_name}</div><div className="text-xs text-[#6B7280]">{s.seller_code}</div></td>
              <td className="pr-3">{s.seller_type_label}</td><td className="pr-3">{s.district}, {s.state} {s.pincode}</td>
              <td className="pr-3">{fmt(s.submitted_at)}</td><td className="pr-3"><Badge s={s.status} /></td>
              <td><button onClick={() => setSel(s.id)} className={`${btn} border border-[#1F4D2B] text-[#1F4D2B]`}>Open</button></td>
            </tr>))}</tbody></table></div>)}
    </div>
  );
};

const SellerDetail: React.FC<{ id: string; run: RunFn; onBack: () => void }> = ({ id, run, onBack }) => {
  const [d, setD] = useState<Json | null>(null);
  const [reason, setReason] = useState('');
  const load = useCallback(() => run(async () => setD(await call(`/sellers/${id}`))), [run, id]);
  useEffect(() => { void load(); }, [load]);
  if (!d) return <div className={card}>Loading…</div>;
  const s = d.seller;
  const decide = (decision: string) => run(async () => { await call(`/sellers/${id}/decision`, 'POST', { decision, reason: reason || null }); await load(); }, `Seller: ${decision.replace('_', ' ')} done.`);
  const docDecision = (docId: string, status: string) => run(async () => { await call(`/documents/${docId}/decision`, 'POST', { status, reason: reason || null }); await load(); });
  const licDecision = (licId: string, status: string) => run(async () => { await call(`/licences/${licId}/decision`, 'POST', { status, reason: reason || null }); await load(); });
  return (
    <div className="space-y-4">
      <button onClick={onBack} className="text-sm font-semibold text-[#1F4D2B] underline">← Back</button>
      <div className={card}>
        <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-bold">{s.business_name}</h2><Badge s={s.status} /><span className="text-xs text-[#6B7280]">{s.seller_code} · {s.seller_type_label}</span></div>
        <dl className="mt-3 grid gap-2 text-sm md:grid-cols-2">
          {[['Legal name', s.legal_name], ['Contact', s.contact_name], ['Mobile (OTP verified)', s.mobile], ['Email', s.email],
            ['Address', `${s.address_line}, ${s.village_city}, ${s.district}, ${s.state} ${s.pincode}`], ['GSTIN', s.gstin],
            ['PAN', s.pan_masked], ['UPI', s.upi_masked], ['Bank', s.bank_account_masked ? `${s.bank_account_masked} · ${s.bank_ifsc}` : null]]
            .map(([k, v]) => <div key={k as string}><dt className="text-xs text-[#6B7280]">{k}</dt><dd className="font-medium">{(v as string) || '—'}</dd></div>)}
        </dl>
        {s.status_reason && <p className="mt-2 text-sm text-amber-800">Reason on file: {s.status_reason}</p>}
      </div>
      <div className={card}>
        <h3 className="font-semibold">Documents</h3>
        {d.documents.length === 0 ? <Empty text="No documents uploaded." /> : d.documents.map((doc: Json) => (
          <div key={doc.id} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border p-2 text-sm">
            <FileText size={14} /><b>{doc.doc_type.replace(/_/g, ' ')}</b><Badge s={doc.status} />
            <div className="ml-auto flex gap-1.5">
              <button onClick={() => void run(() => openSigned(`/documents/${doc.id}/signed-url`))} className={`${btn} border`}><Eye size={12} />View</button>
              <button onClick={() => void docDecision(doc.id, 'verified')} className={`${btn} bg-emerald-600 text-white`}><CheckCircle2 size={12} />Verify</button>
              <button onClick={() => void docDecision(doc.id, 'rejected')} className={`${btn} bg-red-600 text-white`}><XCircle size={12} />Reject</button>
            </div>
          </div>))}
        <h3 className="mt-4 font-semibold">Licences</h3>
        {d.licences.length === 0 ? <Empty text="No licences added." /> : d.licences.map((l: Json) => (
          <div key={l.id} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border p-2 text-sm">
            <ShieldAlert size={14} /><b>{l.licence_type.replace(/_/g, ' ')}</b> {l.licence_number} · valid until {l.valid_until || '—'} <Badge s={l.status} />
            {!l.document_id && <span className="text-xs text-red-700">no document linked</span>}
            <div className="ml-auto flex gap-1.5">
              <button onClick={() => void licDecision(l.id, 'verified')} className={`${btn} bg-emerald-600 text-white`}>Verify</button>
              <button onClick={() => void licDecision(l.id, 'rejected')} className={`${btn} bg-red-600 text-white`}>Reject</button>
            </div>
          </div>))}
        {d.missing_documents.length > 0 && <p className="mt-2 text-sm text-amber-800">Missing: {d.missing_documents.join(', ')}</p>}
      </div>
      <div className={card}>
        <h3 className="font-semibold">Decision</h3>
        <textarea className={`${input} mt-2`} rows={2} placeholder="Reason (required for needs info / reject / suspend; shown to the seller)" value={reason} onChange={e => setReason(e.target.value)} />
        <div className="mt-2 flex flex-wrap gap-2">
          {[['start_review', 'Start review', 'border'], ['approve', 'Approve seller', 'bg-emerald-600 text-white'], ['needs_info', 'Needs info', 'bg-amber-500 text-white'],
            ['reject', 'Reject', 'bg-red-600 text-white'], ['suspend', 'Suspend', 'bg-red-700 text-white'], ['reinstate', 'Reinstate', 'border']]
            .map(([k, l, c]) => <button key={k} onClick={() => void decide(k)} className={`${btn} ${c}`}>{l}</button>)}
        </div>
        <h3 className="mt-4 font-semibold">History</h3>
        <ul className="mt-1 text-xs text-[#6B7280]">{d.history.map((h: Json, i: number) => <li key={i}>{fmt(h.at)} — {h.from || 'new'} → <b>{h.to}</b> ({h.actor_type}){h.reason ? `: ${h.reason}` : ''}</li>)}</ul>
      </div>
    </div>
  );
};

const Permissions: React.FC<{ run: RunFn }> = ({ run }) => {
  const [status, setStatus] = useState('requested');
  const [items, setItems] = useState<Json[]>([]);
  const [reason, setReason] = useState('');
  const load = useCallback(() => run(async () => setItems((await call(`/category-permissions?status=${status}`)).items)), [run, status]);
  useEffect(() => { void load(); }, [load]);
  const decide = (id: string, decision: string) => run(async () => { await call(`/category-permissions/${id}/decision`, 'POST', { decision, reason: reason || null }); await load(); }, 'Saved.');
  return (
    <div className={card}>
      <div className="mb-3 flex flex-wrap gap-2">{['requested', 'approved', 'rejected', 'revoked', 'all'].map(s =>
        <button key={s} onClick={() => setStatus(s)} className={`rounded-full px-3 py-1 text-xs ${status === s ? 'bg-[#1F4D2B] text-white' : 'border'}`}>{s}</button>)}</div>
      <input className={input} placeholder="Reason (required to reject or revoke)" value={reason} onChange={e => setReason(e.target.value)} />
      {items.length === 0 ? <Empty text="Nothing here." /> : items.map(p => (
        <div key={p.id} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border p-3 text-sm">
          <div><b>{p.seller?.business_name}</b> <span className="text-xs text-[#6B7280]">{p.seller?.seller_code} · seller {p.seller?.status}</span>
            <div>wants <b>{p.category?.name}</b> {p.category?.regulated && <span className="rounded bg-amber-50 px-1 text-xs text-amber-800">regulated</span>}
              {!p.licence_ok && <span className="ml-1 text-xs text-red-700">missing licence: {p.missing_licences.join(', ')}</span>}</div></div>
          <Badge s={p.status} />
          <div className="ml-auto flex gap-1.5">
            {p.status === 'requested' && <><button onClick={() => void decide(p.id, 'approve')} className={`${btn} bg-emerald-600 text-white`}>Approve</button>
              <button onClick={() => void decide(p.id, 'reject')} className={`${btn} bg-red-600 text-white`}>Reject</button></>}
            {p.status === 'approved' && <button onClick={() => void decide(p.id, 'revoke')} className={`${btn} bg-red-700 text-white`}>Revoke</button>}
          </div>
        </div>))}
    </div>
  );
};

const Products: React.FC<{ run: RunFn; queue?: boolean }> = ({ run, queue }) => {
  const [status, setStatus] = useState('approved');
  const [q, setQ] = useState('');
  const [items, setItems] = useState<Json[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const load = useCallback(() => run(async () => {
    const qs = queue ? 'queue=true' : `status=${status}${q ? `&q=${encodeURIComponent(q)}` : ''}`;
    setItems((await call(`/products?${qs}`)).items);
  }), [run, queue, status, q]);
  useEffect(() => { void load(); }, [load]);
  if (sel) return <ProductDetail id={sel} run={run} onBack={() => { setSel(null); void load(); }} />;
  if (creating) return <AdminCreateProduct run={run} onDone={() => { setCreating(false); void load(); }} />;
  return (
    <div className={card}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {!queue && ['approved', 'suspended', 'needs_changes', 'rejected', 'draft', 'archived'].map(s =>
          <button key={s} onClick={() => setStatus(s)} className={`rounded-full px-3 py-1 text-xs ${status === s ? 'bg-[#1F4D2B] text-white' : 'border'}`}>{s.replace('_', ' ')}</button>)}
        {!queue && <input className="rounded-lg border px-2 py-1 text-xs" placeholder="Search name / code" value={q} onChange={e => setQ(e.target.value)} />}
        <button onClick={() => setCreating(true)} className={`${btn} ml-auto bg-[#1F4D2B] text-white`}><PackagePlus size={12} />Create product for a seller</button>
      </div>
      {items.length === 0 ? <Empty text={queue ? 'No products waiting for review.' : 'No products in this status.'} /> : (
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr className="border-b text-left"><th className="py-2 pr-3">Product</th><th className="pr-3">Seller</th><th className="pr-3">Price</th><th className="pr-3">Stock</th><th className="pr-3">Status</th><th className="pr-3">Customers</th><th /></tr></thead>
          <tbody>{items.map(p => (
            <tr key={p.id} className="border-b last:border-0">
              <td className="py-2 pr-3"><div className="font-semibold">{p.name}</div><div className="text-xs text-[#6B7280]">{p.product_code} · {p.category?.name} · {p.source}</div></td>
              <td className="pr-3">{p.seller_name}<div className="text-xs text-[#6B7280]">{p.seller_code}</div></td>
              <td className="pr-3">{rupees(p.price_paise)}</td><td className="pr-3">{p.stock_qty} {p.unit}</td>
              <td className="pr-3"><Badge s={p.status} /></td>
              <td className="pr-3">{p.customer_visible ? <span className="text-emerald-700">visible</span> : <span className="text-xs text-[#6B7280]">{p.hidden_reasons.join(', ')}</span>}</td>
              <td><button onClick={() => setSel(p.id)} className={`${btn} border border-[#1F4D2B] text-[#1F4D2B]`}>Open</button></td>
            </tr>))}</tbody></table></div>)}
    </div>
  );
};

const ProductDetail: React.FC<{ id: string; run: RunFn; onBack: () => void }> = ({ id, run, onBack }) => {
  const [d, setD] = useState<Json | null>(null);
  const [preview, setPreview] = useState<Json | null>(null);
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState('');
  const [mrpOk, setMrpOk] = useState(false);
  const [claimsOk, setClaimsOk] = useState(false);
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const load = useCallback(() => run(async () => {
    const detail = await call(`/products/${id}`);
    setD(detail);
    setPreview(await call(`/products/${id}/preview`));
    const urls: Record<string, string> = {};
    for (const ph of detail.photos) { try { urls[ph.id] = (await call(`/photos/${ph.id}/signed-url`)).url; } catch { /* storage unavailable */ } }
    setThumbs(urls);
  }), [run, id]);
  useEffect(() => { void load(); }, [load]);
  if (!d) return <div className={card}>Loading…</div>;
  const decide = (decision: string) => run(async () => {
    await call(`/products/${id}/decision`, 'POST', { decision, reason: reason || null, checklist: checks, mrp_verified: mrpOk, claims_evidence_verified: claimsOk });
    await load();
  }, `Product: ${decision.replace('_', ' ')} done.`);
  const photoDecision = (pid: string, status: string) => run(async () => { await call(`/photos/${pid}/decision`, 'POST', { status, reason: reason || null }); await load(); });
  return (
    <div className="space-y-4">
      <button onClick={onBack} className="text-sm font-semibold text-[#1F4D2B] underline">← Back</button>
      <div className={card}>
        <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-bold">{d.name}</h2><Badge s={d.status} />
          <span className="text-xs text-[#6B7280]">{d.product_code} · v{d.version} · {d.source === 'admin' ? 'admin-created' : 'seller-submitted'}</span></div>
        <p className="mt-1 text-sm">{d.brand && <b>{d.brand} · </b>}{d.category?.name} · {d.seller?.business_name} ({d.seller?.seller_code}, seller {d.seller?.status})</p>
        <p className="mt-2 whitespace-pre-wrap text-sm text-[#374151]">{d.description || 'No description.'}</p>
        <div className="mt-3 grid gap-2 text-sm md:grid-cols-4">
          <div><div className="text-xs text-[#6B7280]">Price</div><b>{rupees(d.price_paise)}</b> / {d.pack_size || d.unit}</div>
          <div><div className="text-xs text-[#6B7280]">MRP</div><b>{rupees(d.mrp_paise)}</b> {d.mrp_verified ? '(verified)' : d.mrp_paise ? '(not verified — hidden)' : ''}</div>
          <div><div className="text-xs text-[#6B7280]">Stock</div><b>{d.stock_qty}</b> · updated {fmt(d.stock_updated_at)}</div>
          <div><div className="text-xs text-[#6B7280]">Claims</div>{d.claims.length ? d.claims.join(', ') : 'none'} {d.claims.length > 0 && (d.claims_verified ? '(verified)' : '(unverified — hidden)')}</div>
        </div>
        <h3 className="mt-4 font-semibold">Category fields</h3>
        <ul className="mt-1 grid gap-1 text-sm md:grid-cols-2">{(d.category_admin?.schema || []).map((f: Json) =>
          <li key={f.key}><span className="text-[#6B7280]">{f.label}{f.required ? ' *' : ''}:</span> {String(d.attributes[f.key] ?? '—')}</li>)}</ul>
        {d.publish_blockers.length > 0 && <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900"><b>Blocks publishing:</b><ul className="list-disc pl-5">{d.publish_blockers.map((b: Json) => <li key={b.code}>{b.message}</li>)}</ul></div>}
      </div>
      <div className={card}>
        <h3 className="flex items-center gap-1 font-semibold"><ImageIcon size={15} />Photos ({d.photos.length}/8)</h3>
        {d.photos.length === 0 ? <Empty text="No photos uploaded." /> : <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-4">{d.photos.map((ph: Json) => (
          <div key={ph.id} className="rounded-lg border p-2 text-xs">
            {thumbs[ph.id] ? <img src={thumbs[ph.id]} alt="Product upload under review" className="h-32 w-full rounded object-cover" /> : <div className="flex h-32 items-center justify-center bg-stone-50">preview unavailable</div>}
            <div className="mt-1 flex items-center gap-1"><Badge s={ph.status} />{ph.is_primary && <b>primary</b>}</div>
            <div>{ph.width}×{ph.height} · {(ph.size_bytes / 1024).toFixed(0)} KB</div>
            <div className="mt-1 flex gap-1"><button onClick={() => void photoDecision(ph.id, 'verified')} className={`${btn} bg-emerald-600 text-white`}>Approve</button>
              <button onClick={() => void photoDecision(ph.id, 'rejected')} className={`${btn} bg-red-600 text-white`}>Reject</button></div>
          </div>))}</div>}
      </div>
      <div className={card}>
        <h3 className="font-semibold">Approval checklist {d.source === 'admin' && <span className="text-xs text-[#6B7280]">(admin-created — a different reviewer must approve)</span>}</h3>
        {d.checklist.map((c: Json) => <label key={c.key} className="mt-1 flex items-center gap-2 text-sm"><input type="checkbox" checked={!!checks[c.key]} onChange={e => setChecks({ ...checks, [c.key]: e.target.checked })} />{c.label}</label>)}
        {d.mrp_paise && <label className="mt-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={mrpOk} onChange={e => setMrpOk(e.target.checked)} />MRP checked against the pack/evidence (shows MRP & discount to customers)</label>}
        {d.claims.length > 0 && <label className="mt-1 flex items-center gap-2 text-sm"><input type="checkbox" checked={claimsOk} onChange={e => setClaimsOk(e.target.checked)} />Claim evidence reviewed ({d.claims.join(', ')})</label>}
        <textarea className={`${input} mt-2`} rows={2} placeholder="Reason (required for needs changes / reject / suspend)" value={reason} onChange={e => setReason(e.target.value)} />
        {!d.can_approve_self && <p className="mt-1 text-xs text-red-700">You created this product or own this seller account — you cannot approve it.</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          {[['start_review', 'Start review', 'border'], ['approve', 'Approve & publish', 'bg-emerald-600 text-white'], ['needs_changes', 'Needs changes', 'bg-amber-500 text-white'],
            ['reject', 'Reject', 'bg-red-600 text-white'], ['suspend', 'Suspend (hide now)', 'bg-red-700 text-white'], ['reinstate', 'Reinstate', 'border']]
            .map(([k, l, c]) => <button key={k} onClick={() => void decide(k)} className={`${btn} ${c}`}>{l}</button>)}
        </div>
      </div>
      {preview && <div className={card}>
        <h3 className="font-semibold">Customer card preview {preview.customer_visible ? <span className="text-emerald-700">(live)</span> : <span className="text-xs text-[#6B7280]">(hidden: {preview.hidden_reasons.join(', ')})</span>}</h3>
        <div className="mt-2 w-60 rounded-xl border p-3 text-sm">
          <div className="flex h-32 items-center justify-center rounded bg-stone-50 text-xs text-[#6B7280]">{preview.card.photos.length ? 'approved photo' : 'no approved photo'}</div>
          <div className="mt-2 font-semibold">{preview.card.name}</div><div className="text-xs text-[#6B7280]">{preview.card.seller?.business_name} · {preview.card.seller?.district}</div>
          <div className="mt-1"><b>{preview.card.price_display}</b> {preview.card.mrp_display && <s className="text-xs text-[#6B7280]">{preview.card.mrp_display}</s>} {preview.card.discount_percent ? <span className="text-xs text-emerald-700">{preview.card.discount_percent}% off</span> : null}</div>
          <div className="mt-2 rounded bg-stone-100 py-1 text-center text-xs font-semibold">Ordering opens soon</div>
        </div>
      </div>}
      <div className="grid gap-4 md:grid-cols-2">
        <div className={card}><h3 className="font-semibold">Price history</h3>{d.price_history.length === 0 ? <Empty text="No price changes." /> :
          <ul className="mt-1 text-xs">{d.price_history.map((h: Json, i: number) => <li key={i}>{fmt(h.at)} — {rupees(h.old)} → <b>{rupees(h.new)}</b> (MRP {rupees(h.new_mrp)}) by {h.actor_type}</li>)}</ul>}</div>
        <div className={card}><h3 className="font-semibold">Inventory history</h3>{d.inventory_history.length === 0 ? <Empty text="No stock changes." /> :
          <ul className="mt-1 text-xs">{d.inventory_history.map((h: Json, i: number) => <li key={i}>{fmt(h.at)} — {h.old ?? '—'} → <b>{h.new}</b> by {h.actor_type}</li>)}</ul>}</div>
      </div>
      <div className={card}><h3 className="font-semibold">Approval history</h3>
        <ul className="mt-1 text-xs">{d.approvals.map((a: Json, i: number) => <li key={i}>{fmt(a.at)} — v{a.version} {a.from || 'new'} → <b>{a.to}</b> ({a.decision}, {a.actor_role || a.actor_type}){a.reason ? `: ${a.reason}` : ''}</li>)}</ul></div>
    </div>
  );
};

const AdminCreateProduct: React.FC<{ run: RunFn; onDone: () => void }> = ({ run, onDone }) => {
  const [sellers, setSellers] = useState<Json[]>([]);
  const [cats, setCats] = useState<Json[]>([]);
  const [f, setF] = useState<Json>({ seller_id: '', category_id: '', name: '', brand: '', description: '', unit: 'piece', pack_size: '', price: '', mrp: '', stock_qty: '0' });
  const [attrs, setAttrs] = useState<Json>({});
  useEffect(() => { void run(async () => {
    setSellers((await call('/sellers?status=approved&limit=200')).items);
    setCats((await call('/categories')).categories.filter((c: Json) => c.is_active));
  }); }, [run]);
  const cat = cats.find(c => c.id === f.category_id);
  const save = () => run(async () => {
    const toPaise = (v: string) => (v ? Math.round(parseFloat(v) * 100) : null);
    await call('/products', 'POST', {
      seller_id: f.seller_id, category_id: f.category_id, name: f.name, brand: f.brand || null, description: f.description || null,
      unit: f.unit, pack_size: f.pack_size || null, attributes: Object.fromEntries(Object.entries(attrs).filter(([, v]) => v !== '')),
      price_paise: toPaise(f.price), mrp_paise: toPaise(f.mrp), stock_qty: parseInt(f.stock_qty || '0', 10),
    });
    onDone();
  }, 'Product created and sent to the review queue. Upload photos from the product page; another reviewer must approve it.');
  const fld = (k: string, label: string, type = 'text') => <label className="text-sm">{label}<input type={type} className={input} value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} /></label>;
  return (
    <div className={card}>
      <button onClick={onDone} className="text-sm font-semibold text-[#1F4D2B] underline">← Cancel</button>
      <h2 className="mt-2 text-lg font-bold">Create a product for an approved seller</h2>
      <p className="text-xs text-[#6B7280]">The seller must hold an approved permission for the category. The product goes to the review queue and must pass the checklist, approved by someone else.</p>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <label className="text-sm">Seller<select className={input} value={f.seller_id} onChange={e => setF({ ...f, seller_id: e.target.value })}><option value="">Choose…</option>{sellers.map(s => <option key={s.id} value={s.id}>{s.business_name} ({s.seller_code})</option>)}</select></label>
        <label className="text-sm">Category<select className={input} value={f.category_id} onChange={e => { setF({ ...f, category_id: e.target.value }); setAttrs({}); }}><option value="">Choose…</option>{cats.map(c => <option key={c.id} value={c.id}>{c.name}{c.regulated ? ' (regulated)' : ''}</option>)}</select></label>
        {fld('name', 'Product name')}{fld('brand', 'Brand')}{fld('unit', 'Unit (kg, piece, bag…)')}{fld('pack_size', 'Pack size')}
        {fld('price', 'Selling price (₹)', 'number')}{fld('mrp', 'MRP (₹, optional)', 'number')}{fld('stock_qty', 'Stock', 'number')}
        <label className="text-sm md:col-span-2">Description<textarea className={input} rows={3} value={f.description} onChange={e => setF({ ...f, description: e.target.value })} /></label>
        {(cat?.schema || []).map((s: Json) => (
          <label key={s.key} className="text-sm">{s.label}{s.required ? ' *' : ''}
            {s.type === 'select' ? <select className={input} value={attrs[s.key] || ''} onChange={e => setAttrs({ ...attrs, [s.key]: e.target.value })}><option value="">—</option>{s.options.map((o: string) => <option key={o}>{o}</option>)}</select>
              : <input type={s.type === 'date' ? 'date' : 'text'} className={input} value={attrs[s.key] || ''} onChange={e => setAttrs({ ...attrs, [s.key]: e.target.value })} />}
          </label>))}
      </div>
      <button onClick={() => void save()} className={`${btn} mt-4 bg-[#1F4D2B] text-white`}>Create & send to review</button>
    </div>
  );
};

const Categories: React.FC<{ run: RunFn }> = ({ run }) => {
  const [cats, setCats] = useState<Json[]>([]);
  const [form, setForm] = useState<Json>({ slug: '', name: '', icon: '🛒', regulated: false, field_set: 'common', required_documents: '', allowed: 'general', sort_order: 100 });
  const load = useCallback(() => run(async () => setCats((await call('/categories')).categories)), [run]);
  useEffect(() => { void load(); }, [load]);
  const patch = (id: string, body: Json, ok: string) => run(async () => { await call(`/categories/${id}`, 'PATCH', body); await load(); }, ok);
  const enableRegulated = (c: Json) => {
    if (!window.confirm(`Enable publishing in "${c.name}"? Sellers still need verified, unexpired licences (${c.required_documents.join(', ')}). Marketplace approval is NOT legal authorisation.`)) return;
    void patch(c.id, { publishing_enabled: true, confirm_regulated_publishing: true }, 'Publishing enabled.');
  };
  const create = () => run(async () => {
    await call('/categories', 'POST', {
      slug: form.slug, name: form.name, icon: form.icon, regulated: form.regulated, field_set: form.field_set, sort_order: Number(form.sort_order),
      allowed_seller_types: String(form.allowed).split(',').map((s: string) => s.trim()).filter(Boolean),
      required_documents: String(form.required_documents).split(',').map((s: string) => s.trim()).filter(Boolean),
    });
    await load();
  }, 'Category created.');
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="text-xs text-[#6B7280]">Only Super Admin can change categories. Regulated categories (fertilisers, seeds, pesticides) stay blocked until enabled here, and products still need a seller licence check.</p>
        {cats.length === 0 ? <Empty text="No categories." /> : (
          <div className="overflow-x-auto"><table className="mt-2 w-full text-sm">
            <thead><tr className="border-b text-left"><th className="py-2 pr-3">Category</th><th className="pr-3">Field set</th><th className="pr-3">Sellers</th><th className="pr-3">Licences</th><th className="pr-3">GST / HSN / commission bps / return hours</th><th className="pr-3">Publishing</th><th className="pr-3">Active</th></tr></thead>
            <tbody>{cats.map(c => (
              <tr key={c.id} className="border-b last:border-0">
                <td className="py-2 pr-3">{c.icon} <b>{c.name}</b> <span className="text-xs text-[#6B7280]">/{c.slug}</span>{c.regulated && <span className="ml-1 rounded bg-amber-50 px-1 text-xs text-amber-800">regulated</span>}</td>
                <td className="pr-3">{c.field_set}{c.stale_stock_hours ? ` · stock ${c.stale_stock_hours}h` : ''}</td>
                <td className="pr-3">{c.allowed_seller_types.join(', ')}</td><td className="pr-3">{c.required_documents.join(', ') || '—'}</td>
                <td className="pr-3"><div className="flex gap-1">
                  <select className={`${input} w-20`} value={c.gst_rate_bps ?? ''} onChange={e => void patch(c.id, { gst_rate_bps: Number(e.target.value) }, 'GST rate saved.')}>
                    <option value="" disabled>GST</option>{[0, 25, 300, 500, 1200, 1800, 2800].map(r => <option key={r} value={r}>{r / 100}%</option>)}</select>
                  <input className={`${input} w-20`} placeholder="HSN" defaultValue={c.hsn_code || ''} onBlur={e => { if (e.target.value && e.target.value !== c.hsn_code) void patch(c.id, { hsn_code: e.target.value }, 'HSN saved.'); }} />
                  <input className={`${input} w-20`} type="number" placeholder="global" defaultValue={c.commission_bps ?? ''} onBlur={e => { if (e.target.value !== '' && Number(e.target.value) !== c.commission_bps) void patch(c.id, { commission_bps: Number(e.target.value) }, 'Commission saved.'); }} />
                  <input className={`${input} w-20`} type="number" placeholder="no returns" defaultValue={c.returns_allowed ? (c.return_window_hours ?? 0) : ''} onBlur={e => void patch(c.id, e.target.value === '' ? { returns_allowed: false } : { returns_allowed: true, return_window_hours: Number(e.target.value) }, 'Return policy saved.')} />
                </div></td>
                <td className="pr-3">{c.publishing_enabled ? <button onClick={() => void patch(c.id, { publishing_enabled: false }, 'Publishing disabled.')} className={`${btn} bg-emerald-50 text-emerald-700`}>On — turn off</button>
                  : <button onClick={() => (c.regulated ? enableRegulated(c) : void patch(c.id, { publishing_enabled: true }, 'Publishing enabled.'))} className={`${btn} bg-red-50 text-red-700`}>Blocked — enable</button>}</td>
                <td className="pr-3"><button onClick={() => void patch(c.id, { is_active: !c.is_active }, 'Saved.')} className={`${btn} border`}>{c.is_active ? 'Active' : 'Inactive'}</button></td>
              </tr>))}</tbody></table></div>)}
      </div>
      <div className={card}>
        <h3 className="font-semibold">New category</h3>
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          <input className={input} placeholder="slug (e.g. sprayers)" value={form.slug} onChange={e => setForm({ ...form, slug: e.target.value })} />
          <input className={input} placeholder="Name" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />
          <input className={input} placeholder="Icon" value={form.icon} onChange={e => setForm({ ...form, icon: e.target.value })} />
          <select className={input} value={form.field_set} onChange={e => setForm({ ...form, field_set: e.target.value })}><option value="common">common</option><option value="fertiliser">fertiliser</option><option value="fresh_produce">fresh produce</option></select>
          <input className={input} placeholder="Seller types: general, fertilizer_only" value={form.allowed} onChange={e => setForm({ ...form, allowed: e.target.value })} />
          <input className={input} placeholder="Licences (e.g. seed_licence)" value={form.required_documents} onChange={e => setForm({ ...form, required_documents: e.target.value })} />
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.regulated} onChange={e => setForm({ ...form, regulated: e.target.checked })} />Regulated (starts blocked)</label>
        </div>
        <button onClick={() => void create()} className={`${btn} mt-3 bg-[#1F4D2B] text-white`}>Create category</button>
      </div>
    </div>
  );
};

const Settings: React.FC<{ run: RunFn }> = ({ run }) => {
  const [s, setS] = useState<Json | null>(null);
  const [editable, setEditable] = useState(false);
  const [gc, setGc] = useState<Json>({ name: '', designation: '', email: '', phone: '', address: '' });
  const [inv, setInv] = useState<Json>({});
  const load = useCallback(() => run(async () => { const r = await call('/settings'); setS(r.settings); setEditable(r.editable); if (r.settings.grievance_contact) setGc(r.settings.grievance_contact); if (r.settings.invoice_settings) setInv(r.settings.invoice_settings); }), [run]);
  useEffect(() => { void load(); }, [load]);
  if (!s) return <div className={card}>Loading…</div>;
  const save = (body: Json) => run(async () => { await call('/settings', 'PATCH', body); await load(); }, 'Settings saved.');
  return (
    <div className={card}>
      {!editable && <p className="mb-2 text-sm text-amber-800">Read-only: only Super Admin can change Mart settings.</p>}
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">Website mode<select disabled={!editable} className={input} value={s.mart_web_mode} onChange={e => void save({ mart_web_mode: e.target.value })}><option value="full">full (current behaviour)</option><option value="preview_app_required">preview — ordering in app only</option></select></label>
        <label className="text-sm">Android app mode<select disabled={!editable} className={input} value={s.mart_app_mode} onChange={e => void save({ mart_app_mode: e.target.value })}><option value="full">full</option><option value="disabled">disabled</option></select></label>
        <label className="text-sm">Fresh-produce stock window (hours)<input disabled={!editable} type="number" className={input} defaultValue={s.fresh_stock_window_hours} onBlur={e => void save({ fresh_stock_window_hours: parseInt(e.target.value, 10) })} /></label>
        <label className="text-sm">Price must be re-confirmed every (days)<input disabled={!editable} type="number" className={input} defaultValue={s.price_confirm_days} onBlur={e => void save({ price_confirm_days: parseInt(e.target.value, 10) })} /></label>
        <label className="flex items-center gap-2 text-sm"><input disabled={!editable} type="checkbox" checked={!!s.mart_checkout_enabled} onChange={e => void save({ mart_checkout_enabled: e.target.checked })} />Checkout enabled (needs legal review, grievance contact and invoice settings)</label>
        <label className="text-sm">Platform commission (basis points, 100 = 1%)<input disabled={!editable} type="number" className={input} defaultValue={s.commission_bps} onBlur={e => void save({ commission_bps: parseInt(e.target.value, 10) })} /></label>
        <label className="text-sm">Pay on Delivery order limit (paise, 0 = off)<input disabled={!editable} type="number" className={input} defaultValue={s.pod_max_order_paise} onBlur={e => void save({ pod_max_order_paise: parseInt(e.target.value, 10) })} /></label>
        <label className="text-sm">Cancel and refund if the seller does not accept within (hours, 0 = no limit)<input disabled={!editable} type="number" min={0} max={720} className={input} defaultValue={s.seller_accept_hours} onBlur={e => void save({ seller_accept_hours: parseInt(e.target.value, 10) })} /></label>
        <label className="text-sm">Unpaid order stock hold (minutes)<input disabled={!editable} type="number" className={input} defaultValue={s.reservation_minutes} onBlur={e => void save({ reservation_minutes: parseInt(e.target.value, 10) })} /></label>
        <label className="text-sm">Customers may cancel until<select disabled={!editable} className={input} value={s.customer_cancel_until} onChange={e => void save({ customer_cancel_until: e.target.value })}><option value="confirmed">order placed</option><option value="accepted">seller accepted</option></select></label>
        <label className="flex items-center gap-2 text-sm"><input disabled={!editable} type="checkbox" checked={!!s.split_settlement_enabled} onChange={e => void save({ split_settlement_enabled: e.target.checked })} />Gateway split settlement on (online payment needs it — confirm with your CA/lawyer first)</label>
        <label className="flex items-center gap-2 text-sm"><input disabled={!editable} type="checkbox" checked={!!s.policies_legal_review_done} onChange={e => void save({ policies_legal_review_done: e.target.checked })} />Policies have completed legal review</label>
      </div>
      <h3 className="mt-4 font-semibold">Grievance officer (published on product pages)</h3>
      <div className="mt-2 grid gap-2 md:grid-cols-3">{['name', 'designation', 'email', 'phone', 'address'].map(k =>
        <input key={k} disabled={!editable} className={input} placeholder={k} value={gc[k] || ''} onChange={e => setGc({ ...gc, [k]: e.target.value })} />)}</div>
      {editable && <button onClick={() => void save({ grievance_contact: Object.values(gc).some(Boolean) ? gc : null })} className={`${btn} mt-2 bg-[#1F4D2B] text-white`}>Save grievance contact</button>}
      <h3 className="mt-4 font-semibold">Invoice settings (printed on every invoice)</h3>
      <div className="mt-2 grid gap-2 md:grid-cols-2">{['platform_legal_name', 'platform_gstin', 'platform_address', 'invoice_footer'].map(k =>
        <input key={k} disabled={!editable} className={input} placeholder={k.replace(/_/g, ' ')} value={inv[k] || ''} onChange={e => setInv({ ...inv, [k]: e.target.value })} />)}</div>
      {editable && <button onClick={() => void save({ invoice_settings: inv.platform_legal_name ? Object.fromEntries(Object.entries(inv).filter(([, v]) => v)) : null })} className={`${btn} mt-2 bg-[#1F4D2B] text-white`}>Save invoice settings</button>}
    </div>
  );
};

const Audit: React.FC<{ run: RunFn }> = ({ run }) => {
  const [items, setItems] = useState<Json[]>([]);
  const [action, setAction] = useState('');
  const load = useCallback(() => run(async () => setItems((await call(`/audit?limit=200${action ? `&action=${encodeURIComponent(action)}` : ''}`)).items)), [run, action]);
  useEffect(() => { void load(); }, [load]);
  return (
    <div className={card}>
      <input className={`${input} mb-3`} placeholder="Filter by action prefix (e.g. product., seller.approve)" value={action} onChange={e => setAction(e.target.value)} />
      {items.length === 0 ? <Empty text="No audit entries." /> : (
        <div className="overflow-x-auto"><table className="w-full text-xs">
          <thead><tr className="border-b text-left"><th className="py-2 pr-3">When</th><th className="pr-3">Actor</th><th className="pr-3">Action</th><th className="pr-3">Entity</th><th>Details</th></tr></thead>
          <tbody>{items.map(e => (
            <tr key={e.id} className="border-b align-top last:border-0">
              <td className="py-1 pr-3">{fmt(e.at)}</td><td className="pr-3">{e.actor_type}{e.actor_role ? ` (${e.actor_role})` : ''}</td>
              <td className="pr-3 font-semibold">{e.action}</td><td className="pr-3">{e.entity} {e.entity_id?.slice(0, 8)}</td>
              <td className="max-w-md break-words">{JSON.stringify(e.details)}</td>
            </tr>))}</tbody></table></div>)}
    </div>
  );
};

// ─── Phase 2: orders, refunds, returns ───────────────────────────────────────
const ORDER_STATUSES = ['', 'pending_payment', 'confirmed', 'accepted', 'packed', 'shipped', 'delivered', 'return_requested', 'returned', 'cancelled', 'expired'];

const Orders: React.FC<{ run: RunFn }> = ({ run }) => {
  const [status, setStatus] = useState('');
  const [q, setQ] = useState('');
  const [rows, setRows] = useState<Json[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(() => run(async () => {
    const p = new URLSearchParams(); if (status) p.set('status', status); if (q) p.set('q', q);
    setRows((await call(`/orders?${p}`)).orders);
  }), [run, status, q]);
  useEffect(() => { void load(); }, [load]);
  if (open) return <OrderDetail id={open} run={run} onBack={() => { setOpen(null); void load(); }} />;
  return (
    <div className={card}>
      <div className="mb-3 flex flex-wrap gap-2">
        <select className={`${input} w-48`} value={status} onChange={e => setStatus(e.target.value)}>{ORDER_STATUSES.map(s => <option key={s} value={s}>{s ? s.replace(/_/g, ' ') : 'All statuses'}</option>)}</select>
        <input className={`${input} w-56`} placeholder="Order number" value={q} onChange={e => setQ(e.target.value)} />
        <button onClick={() => void load()} className={`${btn} border`}><RefreshCw size={14} />Refresh</button>
      </div>
      {rows.length === 0 ? <Empty text="No orders yet." /> : (
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr className="border-b text-left"><th className="py-2 pr-3">Order</th><th className="pr-3">Placed</th><th className="pr-3">Seller</th><th className="pr-3">Total</th><th className="pr-3">Payment</th><th className="pr-3">Status</th><th /></tr></thead>
          <tbody>{rows.map(o => (
            <tr key={o.id} className="border-b last:border-0">
              <td className="py-2 pr-3 font-semibold">{o.order_number}{o.is_test && <span className="ml-1 text-xs text-amber-700">test</span>}</td>
              <td className="pr-3">{fmt(o.created_at)}</td><td className="pr-3">{o.seller?.business_name}</td>
              <td className="pr-3">{rupees(o.total_paise)}</td><td className="pr-3">{o.payment_method} · {o.payment_status.replace(/_/g, ' ')}</td>
              <td className="pr-3"><Badge s={o.status} /></td>
              <td><button onClick={() => setOpen(o.id)} className={`${btn} border`}><Eye size={14} />Open</button></td>
            </tr>))}</tbody></table></div>)}
    </div>
  );
};

const OrderDetail: React.FC<{ id: string; run: RunFn; onBack: () => void }> = ({ id, run, onBack }) => {
  const [o, setO] = useState<Json | null>(null);
  const [reason, setReason] = useState('');
  const [amount, setAmount] = useState('');
  const load = useCallback(() => run(async () => setO((await call(`/orders/${id}`)).order)), [run, id]);
  useEffect(() => { void load(); }, [load]);
  if (!o) return <div className={card}>Loading…</div>;
  const act = (url: string, body: Json, ok: string) => run(async () => { setO((await call(`/orders/${id}${url}`, 'POST', body)).order); }, ok);
  const paise = amount ? Math.round(Number(amount) * 100) : undefined;
  const decide = (refundId: string, what: 'approve' | 'reject', body: Json = {}) =>
    run(async () => { setO((await call(`/refunds/${refundId}/${what}`, 'POST', body)).order); }, what === 'approve' ? 'Refund approved.' : 'Refund rejected.');
  const verb = o.can_approve_refunds ? 'Refund' : 'Request refund';
  return (
    <div className="space-y-4">
      <button onClick={onBack} className="text-sm font-semibold text-[#1F4D2B] underline">← All orders</button>
      <div className={card}>
        <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-bold">{o.order_number}</h2><Badge s={o.status} />
          <span className="text-sm text-[#6B7280]">{o.payment_method} · {o.payment_status.replace(/_/g, ' ')}</span></div>
        <p className="mt-1 text-sm">Seller {o.seller?.business_name} ({o.seller?.seller_code}) · deliver to {o.address?.name}, {o.address?.city} {o.address?.pincode}</p>
        <table className="mt-3 w-full text-sm"><tbody>{o.items.map((i: Json) => (
          <tr key={i.product_id} className="border-b last:border-0"><td className="py-1">{i.name} × {i.qty}</td><td className="text-right">{rupees(i.line_total_paise)}</td></tr>))}
          <tr><td className="py-1">Delivery</td><td className="text-right">{rupees(o.delivery_fee_paise)}</td></tr>
          <tr className="font-semibold"><td className="py-1">Total (GST incl. {rupees(o.gst_included_paise)})</td><td className="text-right">{rupees(o.total_paise)}</td></tr>
          <tr className="text-[#6B7280]"><td>Commission ({o.commission_bps} bps) / seller payout</td><td className="text-right">{rupees(o.commission_paise)} / {rupees(o.seller_payout_paise)}</td></tr>
        </tbody></table>
        {o.delivery?.tracking_number && <p className="mt-2 text-sm">Shipped via {o.delivery.courier} · {o.delivery.tracking_number}</p>}
        {o.return_reason && <p className="mt-2 text-sm text-amber-800">Return reason: {o.return_reason}</p>}
      </div>
      <div className={card}>
        <h3 className="font-semibold">Payments & refunds</h3>
        {o.payments.length === 0 ? <p className="text-sm text-[#6B7280]">No online payment (Pay on Delivery).</p> : o.payments.map((p: Json) => (
          <p key={p.id} className="text-sm">{p.provider} {p.gateway_order_id} · {p.gateway_payment_id || 'not paid'} · <Badge s={p.status} /> {rupees(p.amount_paise)} (refunded {rupees(p.refunded_paise)}){p.failure_reason ? ` · ${p.failure_reason}` : ''}</p>))}
        {o.refunds.map((r: Json) => (
          <div key={r.id} className="text-sm">Refund {rupees(r.amount_paise)} · <Badge s={r.status} /> · {fmt(r.created_at)}{r.reason ? ` · ${r.reason}` : ''}
            {r.status === 'requested' && (o.can_approve_refunds ? <span className="ml-2 inline-flex gap-2">
              <button onClick={() => window.confirm(`Approve the refund of ${rupees(r.amount_paise)}?`) && void decide(r.id, 'approve')} className={`${btn} bg-emerald-50 text-emerald-700`}>Approve</button>
              <button disabled={reason.length < 3} title="Write the reason below first" onClick={() => void decide(r.id, 'reject', { reason })} className={`${btn} bg-red-50 text-red-700`}>Reject</button></span>
              : <span className="ml-2 text-amber-800">Waiting for Super Admin approval</span>)}
          </div>))}
        {o.can_approve_refunds && o.refunds.some((r: Json) => r.status === 'requested') &&
          <p className="mt-1 text-xs text-amber-800">To reject, first write the reason in the box below.</p>}
        <p className="mt-1 text-xs text-[#6B7280]">Refundable now: {rupees(o.refundable_paise)}</p>
      </div>
      <div className={card}>
        <h3 className="font-semibold">Actions</h3>
        <textarea className={`${input} mt-2`} rows={2} placeholder="Reason / note (required, shown in the audit log)" value={reason} onChange={e => setReason(e.target.value)} />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {['pending_payment', 'confirmed', 'accepted', 'packed', 'shipped'].includes(o.status) &&
            <button disabled={reason.length < 3} onClick={() => window.confirm(o.can_approve_refunds ? 'Cancel this order? Paid amounts are refunded automatically.' : 'Cancel this order? Any refund waits for Super Admin approval.') && void act('/cancel', { reason }, 'Order cancelled.')} className={`${btn} bg-red-50 text-red-700`}><XCircle size={14} />Cancel order</button>}
          {o.status === 'shipped' &&
            <button disabled={reason.length < 3} onClick={() => window.confirm('Mark the delivery as failed? The order is cancelled and an online payment is refunded in full at once.') && void act('/delivery-failed', { reason }, 'Delivery marked failed.')} className={`${btn} bg-amber-50 text-amber-800`}>Delivery failed</button>}
          {o.status === 'return_requested' && <>
            <button disabled={reason.length < 3} onClick={() => void act('/return-decision', { approve: true, note: reason, ...(paise ? { refund_paise: paise } : {}) }, 'Return approved.')} className={`${btn} bg-emerald-50 text-emerald-700`}><CheckCircle2 size={14} />Approve return</button>
            <button disabled={reason.length < 3} onClick={() => void act('/return-decision', { approve: false, note: reason }, 'Return rejected.')} className={`${btn} bg-red-50 text-red-700`}>Reject return</button></>}
          {o.refundable_paise > 0 && ['delivered', 'returned', 'cancelled', 'return_requested', 'shipped'].includes(o.status) && <>
            <input className={`${input} w-32`} type="number" min="0" step="0.01" placeholder="₹ (blank = full)" value={amount} onChange={e => setAmount(e.target.value)} />
            <button disabled={reason.length < 3} onClick={() => window.confirm(`${verb} ${paise ? rupees(paise) : 'the full remaining amount'}?`) && void act('/refund', { reason, ...(paise ? { amount_paise: paise } : {}) }, o.can_approve_refunds ? 'Refund created.' : 'Sent to the Super Admin for approval.')} className={`${btn} bg-[#1F4D2B] text-white`}>{verb}</button></>}
        </div>
      </div>
      <div className={card}>
        <h3 className="font-semibold">Timeline</h3>
        {o.timeline.map((e: Json, i: number) => <p key={i} className="text-sm">{fmt(e.at)} · <b>{e.label}</b> · {e.by}{e.note ? ` — ${e.note}` : ''}</p>)}
      </div>
    </div>
  );
};

const Support: React.FC<{ run: RunFn }> = ({ run }) => {
  const [status, setStatus] = useState('open');
  const [rows, setRows] = useState<Json[]>([]);
  const [t, setT] = useState<Json | null>(null);
  const [msg, setMsg] = useState('');
  const load = useCallback(() => run(async () => setRows((await call(`/tickets${status ? `?status=${status}` : ''}`)).tickets)), [run, status]);
  useEffect(() => { void load(); }, [load]);
  const openT = (id: string) => run(async () => setT((await call(`/tickets/${id}`)).ticket));
  const reply = (body: Json, ok: string) => run(async () => { setT((await call(`/tickets/${t!.id}/reply`, 'POST', body)).ticket); setMsg(''); await load(); }, ok);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className={card}>
        <select className={`${input} mb-3 w-48`} value={status} onChange={e => setStatus(e.target.value)}>{['', 'open', 'awaiting_customer', 'resolved', 'closed'].map(s => <option key={s} value={s}>{s ? s.replace(/_/g, ' ') : 'All'}</option>)}</select>
        {rows.length === 0 ? <Empty text="No tickets." /> : rows.map(r => (
          <button key={r.id} onClick={() => void openT(r.id)} className="block w-full border-b py-2 text-left text-sm last:border-0">
            <b>{r.ticket_number}</b> · {r.subject} <Badge s={r.status} /><br /><span className="text-xs text-[#6B7280]">{r.topic}{r.order_number ? ` · ${r.order_number}` : ''} · {fmt(r.updated_at)}</span></button>))}
      </div>
      {t && <div className={card}>
        <h3 className="font-semibold">{t.ticket_number} — {t.subject}</h3>
        <div className="mt-2 space-y-2">{t.messages.map((m: Json, i: number) => (
          <div key={i} className={`rounded-lg p-2 text-sm ${m.author === 'admin' ? 'bg-emerald-50' : 'bg-stone-50'}`}><b>{m.author}</b> · {fmt(m.at)}<p className="whitespace-pre-wrap">{m.body}</p></div>))}</div>
        <textarea className={`${input} mt-3`} rows={3} placeholder="Reply to the customer" value={msg} onChange={e => setMsg(e.target.value)} />
        <div className="mt-2 flex gap-2">
          <button disabled={!msg.trim()} onClick={() => void reply({ message: msg }, 'Reply sent.')} className={`${btn} bg-[#1F4D2B] text-white`}>Send reply</button>
          <button onClick={() => void reply({ status: 'resolved' }, 'Marked resolved.')} className={`${btn} border`}>Mark resolved</button>
          <button onClick={() => void reply({ status: 'closed' }, 'Closed.')} className={`${btn} border`}>Close</button>
        </div>
      </div>}
    </div>
  );
};

const Delivery: React.FC<{ run: RunFn }> = ({ run }) => {
  const [pins, setPins] = useState<Json[]>([]);
  const [gw, setGw] = useState<Json | null>(null);
  const [events, setEvents] = useState<Json[]>([]);
  const [form, setForm] = useState<Json>({ pincode: '', fee: '0', eta: '', pod: false });
  const [payout, setPayout] = useState<Json>({ seller_id: '', account: '' });
  const load = useCallback(() => run(async () => {
    setPins((await call('/serviceability')).pincodes);
    setGw(await call('/payments/status'));
    setEvents((await call('/payments/events')).events);
  }), [run]);
  useEffect(() => { void load(); }, [load]);
  const savePin = (pin: string, body: Json) => run(async () => { await call(`/serviceability/${pin}`, 'PUT', body); await load(); }, `PIN ${pin} saved.`);
  return (
    <div className="space-y-4">
      <div className={card}>
        <h3 className="font-semibold">Payment gateway</h3>
        {gw && <p className="mt-1 text-sm">Provider: <b>{gw.gateway.provider || 'not set'}</b> · {gw.gateway.configured ? <span className="text-emerald-700">configured ({gw.gateway.mode} mode)</span> : <span className="text-red-700">not configured</span>}
          {' '}· split settlement {gw.split_settlement_enabled ? 'on' : 'off'} · webhook URL path <code>{gw.webhook_path}</code></p>}
        <p className="mt-1 text-xs text-[#6B7280]">Keys live only in server environment variables and are never shown here. Live keys are refused unless MART_PAYMENTS_ALLOW_LIVE=true.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <input className={`${input} w-64`} placeholder="Seller id" value={payout.seller_id} onChange={e => setPayout({ ...payout, seller_id: e.target.value })} />
          <input className={`${input} w-64`} placeholder="Linked account id (acc_…), blank = remove" value={payout.account} onChange={e => setPayout({ ...payout, account: e.target.value })} />
          <button onClick={() => void run(async () => { await call(`/sellers/${payout.seller_id}/payout-account`, 'PUT', { gateway_linked_account_id: payout.account || null }); }, 'Payout account saved.')} className={`${btn} bg-[#1F4D2B] text-white`}>Save seller payout account</button>
        </div>
      </div>
      <div className={card}>
        <h3 className="font-semibold">Serviceable PIN codes</h3>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input className={`${input} w-28`} placeholder="PIN" maxLength={6} value={form.pincode} onChange={e => setForm({ ...form, pincode: e.target.value.replace(/\D/g, '') })} />
          <input className={`${input} w-36`} type="number" placeholder="Delivery fee ₹" value={form.fee} onChange={e => setForm({ ...form, fee: e.target.value })} />
          <input className={`${input} w-28`} type="number" placeholder="ETA days" value={form.eta} onChange={e => setForm({ ...form, eta: e.target.value })} />
          <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={form.pod} onChange={e => setForm({ ...form, pod: e.target.checked })} />Pay on Delivery</label>
          <button onClick={() => void savePin(form.pincode, { is_active: true, pod_enabled: form.pod, delivery_fee_paise: Math.round(Number(form.fee || 0) * 100), ...(form.eta ? { eta_days: Number(form.eta) } : {}) })} className={`${btn} bg-[#1F4D2B] text-white`}>Add / update</button>
        </div>
        {pins.length === 0 ? <Empty text="No PIN codes are serviceable yet — customers cannot check out anywhere." /> : (
          <table className="mt-3 w-full text-sm"><thead><tr className="border-b text-left"><th className="py-2">PIN</th><th>Fee</th><th>ETA</th><th>PoD</th><th>Active</th></tr></thead>
            <tbody>{pins.map(p => (
              <tr key={p.pincode} className="border-b last:border-0"><td className="py-1 font-semibold">{p.pincode}</td><td>{rupees(p.delivery_fee_paise)}</td><td>{p.eta_days ?? '—'}</td>
                <td><button onClick={() => void savePin(p.pincode, { ...p, pod_enabled: !p.pod_enabled })} className={`${btn} border`}>{p.pod_enabled ? 'On' : 'Off'}</button></td>
                <td><button onClick={() => void savePin(p.pincode, { ...p, is_active: !p.is_active })} className={`${btn} border`}>{p.is_active ? 'Active' : 'Paused'}</button></td></tr>))}</tbody></table>)}
      </div>
      <div className={card}>
        <h3 className="font-semibold">Recent gateway webhooks</h3>
        {events.length === 0 ? <Empty text="No webhook events received." /> : events.map(e => <p key={e.event_id} className="text-xs">{fmt(e.created_at)} · {e.event_type} · {e.result || '—'} · {e.event_id}</p>)}
      </div>
    </div>
  );
};
