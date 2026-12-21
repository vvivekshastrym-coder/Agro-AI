import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle, CalendarClock, CheckCircle2, Clock3, Download, Eye, FileText, RefreshCw,
  Search, Settings2, ShieldAlert, Truck, UserX, XCircle,
} from 'lucide-react';
import { adminFetch } from '../lib/api';

// Driver Partner Network — verification console (Phase 1).
// Every action is authorised server-side (/api/admin/drivers); this page only renders what the
// server allows. Documents open through 5-minute signed links, and each view is audit-logged.

type Counts = Record<string, number>;
type QueueItem = {
  id: string; full_name: string | null; phone: string | null; district: string | null; state: string | null;
  status: string; submitted_at: string | null; vehicle_types: string[]; sla_breached: boolean; flags: number;
};
type Doc = {
  id: string; doc_type: string; vehicle_id: string | null; side: string | null; masked_number: string | null;
  content_type: string; status: string; rejection_reason: string | null; expiry_date: string | null;
  uploaded_at: string | null; expiring_soon?: boolean;
};
type Vehicle = {
  id: string; vehicle_type: string; registration_number: string; make_model: string; year: number; capacity_kg: number;
  body_type: string; has_refrigeration: boolean; insurance_expiry: string | null; fitness_expiry: string | null;
  permit_expiry: string | null; status: string; status_reason: string | null;
};
type Detail = {
  profile: Record<string, any>;
  vehicles: Vehicle[];
  documents: Doc[];
  service_areas: Array<{ state: string; district: string; pincodes: string[]; accepts_intercity: boolean; max_km_per_trip: number | null }>;
  goods: string[];
  payout: { account_holder_name: string | null; upi_id: string | null; ifsc: string | null; account_last4: string | null } | null;
  checklist: Array<{ key: string; label: string; done: boolean; detail: string | null }>;
  admin: {
    internal_notes: Array<{ at: string; by: string; role: string; note: string }>;
    risk_flags: Array<Record<string, any>>;
    live_duplicates: Array<Record<string, any>>;
    sla_breached: boolean;
    approval_checklist: Array<{ key: string; label: string }>;
    allowed_decisions: string[];
  };
  timeline: Array<{ action: string; at: string; actor_role?: string; details?: any }>;
};

const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const label = 'text-xs font-semibold uppercase tracking-wide text-[#6B7280]';
const input = 'w-full rounded-lg border border-[#E7E5E4] px-3 py-2 text-sm focus:border-[#1F4D2B] focus:outline-none';
const STATUSES = ['submitted', 'under_review', 'needs_info', 'approved', 'rejected', 'suspended', 'draft'];
const STATUS_LABEL: Record<string, string> = {
  draft: 'Draft', submitted: 'Submitted', under_review: 'Under review', needs_info: 'Needs info',
  approved: 'Approved', rejected: 'Rejected', suspended: 'Suspended', pending: 'Pending',
};
const DECISION_LABEL: Record<string, string> = {
  start_review: 'Start review', approve: 'Approve', reject: 'Reject', needs_info: 'Request info',
  suspend: 'Suspend', reinstate: 'Reinstate',
};
const REASON_REQUIRED = new Set(['reject', 'needs_info', 'suspend']);

const badgeClass = (s: string) => ({
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  rejected: 'bg-red-50 text-red-700 border-red-200', suspended: 'bg-red-50 text-red-700 border-red-200',
  needs_info: 'bg-amber-50 text-amber-800 border-amber-200',
  submitted: 'bg-orange-50 text-orange-800 border-orange-200', under_review: 'bg-orange-50 text-orange-800 border-orange-200',
  pending: 'bg-orange-50 text-orange-800 border-orange-200',
}[s] || 'bg-gray-100 text-gray-700 border-gray-200');

const Badge: React.FC<{ s: string }> = ({ s }) => (
  <span className={`inline-block rounded-full border px-2 py-0.5 text-xs font-semibold ${badgeClass(s)}`}>{STATUS_LABEL[s] || s}</span>
);

const fmt = (iso?: string | null) => (iso ? new Date(iso).toLocaleString() : '—');
const DOC_LABEL: Record<string, string> = {
  profile_photo: 'Profile photo', driving_licence: 'Driving licence', aadhaar_masked: 'Aadhaar (masked)', pan: 'PAN',
  bank_proof: 'Bank proof', police_verification: 'Police verification', other: 'Other', rc: 'RC', insurance: 'Insurance',
  fitness: 'Fitness certificate', permit: 'Permit', vehicle_photo: 'Vehicle photo',
};
const docLabel = (d: Doc) => `${DOC_LABEL[d.doc_type] || d.doc_type}${d.side ? ` (${d.side})` : ''}`;

async function readJson(res: Response) {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = body?.detail?.error || {};
    const extra = Array.isArray(e.missing) ? `: ${e.missing.join(', ')}` : '';
    throw new Error((e.message || 'Request failed.') + extra);
  }
  return body;
}

export const DriverApplications: React.FC = () => {
  const [tab, setTab] = useState<'queue' | 'expiring' | 'suspended' | 'settings'>('queue');
  const [notice, setNotice] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-serif text-2xl font-bold text-[#1F4D2B]">Driver Applications</h1>
          <p className="text-sm text-[#6B7280]">Verify drivers and vehicles before they can ever receive trips.</p>
        </div>
        <div className="flex flex-wrap gap-2" role="tablist">
          {([['queue', 'Queue', <Truck size={15} />], ['expiring', 'Expiring documents', <CalendarClock size={15} />],
             ['suspended', 'Suspended', <UserX size={15} />], ['settings', 'Settings', <Settings2 size={15} />]] as const).map(([id, text, icon]) => (
            <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold ${tab === id ? 'bg-[#1F4D2B] text-white' : 'border border-[#E7E5E4] bg-white text-[#1F4D2B]'}`}>
              {icon}{text}
            </button>
          ))}
        </div>
      </div>
      {notice && (
        <div role="status" className={`rounded-xl border px-4 py-3 text-sm ${notice.kind === 'ok' ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-800'}`}>
          {notice.text} <button className="ml-2 underline" onClick={() => setNotice(null)}>Dismiss</button>
        </div>
      )}
      {tab === 'queue' && <Queue setNotice={setNotice} />}
      {tab === 'expiring' && <Expiring />}
      {tab === 'suspended' && <Suspended />}
      {tab === 'settings' && <SettingsPanel setNotice={setNotice} />}
    </div>
  );
};

// ─── Queue ────────────────────────────────────────────────────────────────────
const Queue: React.FC<{ setNotice: (n: { kind: 'ok' | 'err'; text: string } | null) => void }> = ({ setNotice }) => {
  const [counts, setCounts] = useState<Counts>({});
  const [sla, setSla] = useState(0);
  const [items, setItems] = useState<QueueItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState({ status: 'submitted', state: '', district: '', vehicle_type: '', submitted_from: '', submitted_to: '', q: '', sla_only: false });
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      Object.entries(filters).forEach(([k, v]) => { if (v !== '' && v !== false) params.set(k, String(v)); });
      const body = await readJson(await adminFetch(`/api/admin/drivers?${params.toString()}`));
      setCounts(body.counts || {}); setSla(body.sla_breached_count || 0); setItems(body.items || []); setTotal(body.total || 0);
    } catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
    finally { setLoading(false); }
  }, [filters, setNotice]);

  useEffect(() => { void load(); }, [load]);

  const exportCsv = async () => {
    try {
      const res = await adminFetch('/api/admin/drivers/waitlist.csv');
      if (!res.ok) { await readJson(res); return; }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href = url; a.download = 'logistics-waitlist.csv'; a.click();
      URL.revokeObjectURL(url);
    } catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
  };

  if (selected) return <ApplicationDetail id={selected} onBack={() => { setSelected(null); void load(); }} setNotice={setNotice} />;

  const totalAll = Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button key={s} onClick={() => setFilters({ ...filters, status: s })}
            className={`rounded-xl border px-3 py-2 text-left text-sm ${filters.status === s ? 'border-[#1F4D2B] bg-[#E4EFE6]' : 'border-[#E7E5E4] bg-white'}`}>
            <div className={label}>{STATUS_LABEL[s]}</div><div className="text-lg font-bold text-[#1F4D2B]">{counts[s] ?? 0}</div>
          </button>
        ))}
        <button onClick={() => setFilters({ ...filters, status: '', sla_only: true })}
          className={`rounded-xl border px-3 py-2 text-left text-sm ${filters.sla_only ? 'border-red-400 bg-red-50' : 'border-[#E7E5E4] bg-white'}`}>
          <div className={label}>Waiting &gt; 48h</div><div className="text-lg font-bold text-red-700">{sla}</div>
        </button>
      </div>

      <div className={`${card} grid gap-3 md:grid-cols-4`}>
        <div className="md:col-span-2"><label className={label} htmlFor="dq">Search name, phone or vehicle number</label>
          <div className="relative"><Search size={15} className="absolute left-3 top-2.5 text-gray-400" />
            <input id="dq" className={`${input} pl-9`} value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} placeholder="Ravi / 98765 / KA01AB1234" /></div></div>
        <div><label className={label} htmlFor="dst">Status</label>
          <select id="dst" className={input} value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value, sla_only: false })}>
            <option value="">All except drafts</option>{STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</select></div>
        <div><label className={label} htmlFor="dvt">Vehicle type</label>
          <input id="dvt" className={input} value={filters.vehicle_type} onChange={(e) => setFilters({ ...filters, vehicle_type: e.target.value })} placeholder="e.g. pickup" /></div>
        <div><label className={label} htmlFor="dsta">State</label><input id="dsta" className={input} value={filters.state} onChange={(e) => setFilters({ ...filters, state: e.target.value })} /></div>
        <div><label className={label} htmlFor="ddi">District</label><input id="ddi" className={input} value={filters.district} onChange={(e) => setFilters({ ...filters, district: e.target.value })} /></div>
        <div><label className={label} htmlFor="dfr">Submitted from</label><input id="dfr" type="date" className={input} value={filters.submitted_from} onChange={(e) => setFilters({ ...filters, submitted_from: e.target.value })} /></div>
        <div><label className={label} htmlFor="dto">Submitted to</label><input id="dto" type="date" className={input} value={filters.submitted_to} onChange={(e) => setFilters({ ...filters, submitted_to: e.target.value })} /></div>
        <div className="flex items-end gap-2 md:col-span-4">
          <button onClick={() => void load()} className="inline-flex items-center gap-1.5 rounded-lg bg-[#1F4D2B] px-3 py-2 text-sm font-semibold text-white"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} />Refresh</button>
          <button onClick={() => void exportCsv()} className="inline-flex items-center gap-1.5 rounded-lg border border-[#1F4D2B] px-3 py-2 text-sm font-semibold text-[#1F4D2B]"><Download size={14} />Waitlist CSV</button>
          <span className="ml-auto text-sm text-[#6B7280]">{total} shown</span>
        </div>
      </div>

      <div className={card}>
        {totalAll === 0 && !loading ? (
          <p className="py-8 text-center text-sm text-[#6B7280]">No applications yet.</p>
        ) : items.length === 0 && !loading ? (
          <p className="py-8 text-center text-sm text-[#6B7280]">No applications match these filters.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b text-left"><th className="py-2 pr-3">Driver</th><th className="pr-3">Area</th><th className="pr-3">Vehicles</th><th className="pr-3">Submitted</th><th className="pr-3">Status</th><th /></tr></thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.id} className="border-b last:border-0 hover:bg-[#FFF8EC]">
                    <td className="py-2 pr-3"><div className="font-semibold">{i.full_name || '—'}</div><div className="text-xs text-[#6B7280]">{i.phone || '—'}</div></td>
                    <td className="pr-3">{[i.district, i.state].filter(Boolean).join(', ') || '—'}</td>
                    <td className="pr-3">{i.vehicle_types.join(', ') || '—'}</td>
                    <td className="pr-3">{fmt(i.submitted_at)}{i.sla_breached && <span className="ml-1 inline-flex items-center gap-0.5 rounded bg-red-50 px-1.5 text-xs font-semibold text-red-700"><Clock3 size={11} />SLA</span>}</td>
                    <td className="pr-3"><Badge s={i.status} />{i.flags > 0 && <span title="Duplicate / restricted-goods warnings" className="ml-1 inline-flex items-center gap-0.5 text-xs font-semibold text-amber-700"><AlertTriangle size={12} />{i.flags}</span>}</td>
                    <td><button onClick={() => setSelected(i.id)} className="rounded-lg border border-[#1F4D2B] px-3 py-1 text-xs font-semibold text-[#1F4D2B]">Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

// ─── Detail ───────────────────────────────────────────────────────────────────
const ApplicationDetail: React.FC<{ id: string; onBack: () => void; setNotice: (n: { kind: 'ok' | 'err'; text: string } | null) => void }> = ({ id, onBack, setNotice }) => {
  const [d, setD] = useState<Detail | null>(null);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState('');
  const [ticks, setTicks] = useState<Record<string, boolean>>({});
  const [ack, setAck] = useState(false);
  const [note, setNote] = useState('');
  const [itemReason, setItemReason] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try { setD(await readJson(await adminFetch(`/api/admin/drivers/${encodeURIComponent(id)}`))); }
    catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
  }, [id, setNotice]);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<Response>, ok: string) => {
    setBusy(true);
    try { await readJson(await fn()); setNotice({ kind: 'ok', text: ok }); await load(); }
    catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
    finally { setBusy(false); }
  };

  const openDoc = async (docId: string) => {
    const w = window.open('', '_blank', 'noopener');
    try {
      const body = await readJson(await adminFetch(`/api/admin/drivers/documents/${encodeURIComponent(docId)}/signed-url`));
      if (w) w.location.href = body.url; else window.open(body.url, '_blank', 'noopener');
    } catch (e: any) { if (w) w.close(); setNotice({ kind: 'err', text: e.message }); }
  };

  const flags = useMemo(() => {
    if (!d) return [];
    const seen = new Set<string>();
    return [...(d.admin.risk_flags || []), ...(d.admin.live_duplicates || [])].filter((f) => {
      const k = JSON.stringify(f); if (seen.has(k)) return false; seen.add(k); return true;
    });
  }, [d]);

  if (!d) return <div className={card}><button onClick={onBack} className="text-sm underline">← Back</button><p className="mt-4 text-sm text-[#6B7280]">Loading…</p></div>;
  const p = d.profile;
  const docsFor = (vehicleId: string | null) => d.documents.filter((x) => (x.vehicle_id || null) === vehicleId);
  const allTicked = d.admin.approval_checklist.every((c) => ticks[c.key]);

  const decide = (decision: string) => act(() => adminFetch(`/api/admin/drivers/${encodeURIComponent(id)}/decision`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, reason: reason || null, checklist: decision === 'approve' ? ticks : {}, acknowledge_flags: ack }),
  }), `${DECISION_LABEL[decision]}: done. The driver was notified in the app.`);

  const reviewItem = (kind: 'documents' | 'vehicles', itemId: string, decision: 'approve' | 'reject') => act(
    () => adminFetch(`/api/admin/drivers/${kind}/${encodeURIComponent(itemId)}/review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision, reason: itemReason[itemId] || null }),
    }), decision === 'approve' ? 'Marked verified.' : 'Rejected with reason.');

  const DocRow: React.FC<{ doc: Doc }> = ({ doc }) => (
    <div className={`flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 ${doc.expiring_soon ? 'border-amber-300 bg-amber-50' : 'border-[#E7E5E4]'}`}>
      <FileText size={15} className="text-[#1F4D2B]" />
      <span className="font-semibold">{docLabel(doc)}</span>
      {doc.masked_number && <span className="text-xs text-[#6B7280]">{doc.masked_number}</span>}
      {doc.expiry_date && <span className={`text-xs ${doc.expiring_soon ? 'font-semibold text-amber-800' : 'text-[#6B7280]'}`}>exp. {doc.expiry_date}</span>}
      <Badge s={doc.status} />
      {doc.rejection_reason && <span className="text-xs text-red-700">{doc.rejection_reason}</span>}
      <div className="ml-auto flex flex-wrap items-center gap-1.5">
        <button onClick={() => void openDoc(doc.id)} className="inline-flex items-center gap-1 rounded border px-2 py-1 text-xs"><Eye size={12} />View</button>
        <input aria-label="Rejection reason" className="w-40 rounded border px-2 py-1 text-xs" placeholder="Reason if rejecting"
          value={itemReason[doc.id] || ''} onChange={(e) => setItemReason({ ...itemReason, [doc.id]: e.target.value })} />
        <button disabled={busy} onClick={() => void reviewItem('documents', doc.id, 'approve')} className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-1 text-xs font-semibold text-white"><CheckCircle2 size={12} />Verify</button>
        <button disabled={busy} onClick={() => void reviewItem('documents', doc.id, 'reject')} className="inline-flex items-center gap-1 rounded bg-red-600 px-2 py-1 text-xs font-semibold text-white"><XCircle size={12} />Reject</button>
      </div>
    </div>
  );

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="text-sm font-semibold text-[#1F4D2B] underline">← Back to queue</button>
      <div className={`${card} flex flex-wrap items-start justify-between gap-3`}>
        <div>
          <h2 className="font-serif text-xl font-bold text-[#1F4D2B]">{p.full_name || 'Unnamed driver'}</h2>
          <div className="text-sm text-[#6B7280]">{p.phone} {p.phone_verified ? '✔ verified' : '✖ not verified'} · {[p.village_or_area, p.district, p.state, p.pincode].filter(Boolean).join(', ')}</div>
          <div className="mt-1 text-sm">DOB {p.date_of_birth || '—'} · Licence <span className="font-mono">{p.licence_number || '—'}</span> ({(p.licence_class || []).join(', ') || '—'}) exp. {p.licence_expiry || '—'} · Aadhaar last 4: {p.aadhaar_last4 || '—'}</div>
          <div className="text-sm">Languages: {(p.languages || []).join(', ') || '—'} · Experience: {p.experience_years ?? '—'} yrs</div>
        </div>
        <div className="text-right"><Badge s={p.status} />{d.admin.sla_breached && <div className="mt-1 text-xs font-semibold text-red-700">Waiting more than 48 hours</div>}
          <div className="mt-1 text-xs text-[#6B7280]">Submitted {fmt(p.submitted_at)}</div></div>
      </div>

      {flags.length > 0 && (
        <div className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <div className="mb-1 flex items-center gap-1.5 font-semibold"><ShieldAlert size={16} />Warnings</div>
          <ul className="list-disc pl-5">{flags.map((f, i) => (
            <li key={i}>{f.type === 'restricted_goods' ? `Restricted goods: ${(f.goods || []).join(', ')} (needs extra approval)` :
              `${String(f.type).replace(/_/g, ' ')}${f.registration_number ? ` ${f.registration_number}` : ''} — also on driver ${f.other_driver_id}${f.other_status ? ` (${f.other_status})` : ''}`}</li>))}</ul>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className={`${card} space-y-2`}>
          <div className={label}>Driver documents</div>
          {docsFor(null).length === 0 ? <p className="text-sm text-[#6B7280]">No documents uploaded.</p> : docsFor(null).map((doc) => <DocRow key={doc.id} doc={doc} />)}
          <div className={`${label} pt-3`}>Payout</div>
          <p className="text-sm">{d.payout ? [d.payout.upi_id && `UPI ${d.payout.upi_id}`, d.payout.account_holder_name, d.payout.ifsc, d.payout.account_last4 && `A/c ••••${d.payout.account_last4}`].filter(Boolean).join(' · ') || '—' : '—'}</p>
          <div className={`${label} pt-3`}>Service area & goods</div>
          {d.service_areas.map((a, i) => <p key={i} className="text-sm">{a.district}, {a.state} · PINs {a.pincodes.join(', ') || '—'} · {a.accepts_intercity ? 'intercity OK' : 'local only'}{a.max_km_per_trip ? ` · max ${a.max_km_per_trip} km` : ''}</p>)}
          <p className="text-sm">Goods: {d.goods.join(', ') || '—'}</p>
        </div>
        <div className={`${card} space-y-3`}>
          <div className={label}>Vehicles</div>
          {d.vehicles.length === 0 && <p className="text-sm text-[#6B7280]">No vehicles.</p>}
          {d.vehicles.map((v) => (
            <div key={v.id} className="space-y-2 rounded-xl border border-[#E7E5E4] p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-bold">{v.registration_number}</span><Badge s={v.status} />
                <span className="text-xs text-[#6B7280]">{v.vehicle_type} · {v.make_model} {v.year} · {v.capacity_kg} kg · {v.body_type}{v.has_refrigeration ? ' · refrigerated' : ''}</span>
              </div>
              <div className="text-xs text-[#6B7280]">Insurance {v.insurance_expiry || '—'} · Fitness {v.fitness_expiry || 'n/a'} · Permit {v.permit_expiry || 'n/a'}</div>
              {docsFor(v.id).map((doc) => <DocRow key={doc.id} doc={doc} />)}
              <div className="flex flex-wrap items-center gap-1.5">
                <input aria-label="Vehicle rejection reason" className="w-48 rounded border px-2 py-1 text-xs" placeholder="Reason if rejecting vehicle"
                  value={itemReason[v.id] || ''} onChange={(e) => setItemReason({ ...itemReason, [v.id]: e.target.value })} />
                <button disabled={busy} onClick={() => void reviewItem('vehicles', v.id, 'approve')} className="rounded bg-emerald-600 px-2 py-1 text-xs font-semibold text-white">Approve vehicle</button>
                <button disabled={busy} onClick={() => void reviewItem('vehicles', v.id, 'reject')} className="rounded bg-red-600 px-2 py-1 text-xs font-semibold text-white">Reject vehicle</button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className={`${card} space-y-3`}>
          <div className={label}>Application completeness (server check)</div>
          <ul className="space-y-1 text-sm">{d.checklist.map((c) => (
            <li key={c.key} className="flex gap-2"><span className={c.done ? 'text-emerald-700' : 'text-red-700'}>{c.done ? '✔' : '✖'}</span><span>{c.label}{c.detail && <span className="block text-xs text-red-700">{c.detail}</span>}</span></li>))}</ul>
        </div>
        <div className={`${card} space-y-3`}>
          <div className={label}>Verification checklist (required to approve)</div>
          {d.admin.approval_checklist.map((c) => (
            <label key={c.key} className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={!!ticks[c.key]} onChange={(e) => setTicks({ ...ticks, [c.key]: e.target.checked })} />{c.label}
            </label>))}
          {flags.length > 0 && (
            <label className="flex items-start gap-2 rounded-lg bg-amber-50 p-2 text-sm text-amber-900">
              <input type="checkbox" className="mt-1" checked={ack} onChange={(e) => setAck(e.target.checked)} />I reviewed the warnings above.
            </label>)}
          <label className={label} htmlFor="dreason">Reason shown to the driver</label>
          <textarea id="dreason" className={input} rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="Required for Reject, Request info and Suspend" />
          <div className="flex flex-wrap gap-2">
            {d.admin.allowed_decisions.length === 0 && <p className="text-sm text-[#6B7280]">No actions available for this status or your role.</p>}
            {d.admin.allowed_decisions.map((dec) => {
              const needsReason = REASON_REQUIRED.has(dec) && reason.trim().length < 5;
              const needsTicks = dec === 'approve' && !allTicked;
              const danger = ['reject', 'suspend'].includes(dec);
              return (
                <button key={dec} disabled={busy || needsReason || needsTicks}
                  title={needsReason ? 'Enter a reason (5+ characters)' : needsTicks ? 'Tick every check first' : ''}
                  onClick={() => { if (danger && !window.confirm(`${DECISION_LABEL[dec]} this driver? They will be notified.`)) return; void decide(dec); }}
                  className={`rounded-lg px-3 py-2 text-sm font-semibold disabled:opacity-40 ${dec === 'approve' || dec === 'reinstate' ? 'bg-emerald-600 text-white' : danger ? 'bg-red-600 text-white' : 'border border-[#1F4D2B] text-[#1F4D2B]'}`}>
                  {DECISION_LABEL[dec] || dec}
                </button>);
            })}
          </div>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className={`${card} space-y-2`}>
          <div className={label}>Internal notes (never shown to the driver)</div>
          {d.admin.internal_notes.length === 0 ? <p className="text-sm text-[#6B7280]">No notes yet.</p> :
            d.admin.internal_notes.map((n, i) => <div key={i} className="rounded-lg bg-[#FFF8EC] p-2 text-sm"><div>{n.note}</div><div className="text-xs text-[#6B7280]">{n.role} · {fmt(n.at)}</div></div>)}
          <textarea aria-label="New internal note" className={input} rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note for the team" />
          <button disabled={busy || note.trim().length < 2} onClick={() => void act(() => adminFetch(`/api/admin/drivers/${encodeURIComponent(id)}/notes`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note }) }), 'Note added.').then(() => setNote(''))}
            className="rounded-lg border border-[#1F4D2B] px-3 py-1.5 text-sm font-semibold text-[#1F4D2B] disabled:opacity-40">Add note</button>
        </div>
        <div className={`${card}`}>
          <div className={label}>Audit trail</div>
          <ol className="mt-2 space-y-1.5 text-sm">{d.timeline.slice().reverse().map((t, i) => (
            <li key={i} className="border-l-2 border-[#E7E5E4] pl-2"><span className="font-semibold">{t.action}</span> <span className="text-xs text-[#6B7280]">{t.actor_role} · {fmt(t.at)}</span></li>))}</ol>
        </div>
      </div>
    </div>
  );
};

// ─── Expiring / Suspended / Settings ─────────────────────────────────────────
const Expiring: React.FC = () => {
  const [days, setDays] = useState(15);
  const [items, setItems] = useState<any[] | null>(null);
  const [err, setErr] = useState('');
  useEffect(() => { (async () => {
    try { setItems((await readJson(await adminFetch(`/api/admin/drivers/expiring?days=${days}`))).items); setErr(''); }
    catch (e: any) { setErr(e.message); }
  })(); }, [days]);
  return (
    <div className={card}>
      <div className="mb-3 flex items-center gap-2 text-sm"><label htmlFor="edays">Expiring within</label>
        <select id="edays" className="rounded border px-2 py-1" value={days} onChange={(e) => setDays(+e.target.value)}>{[7, 15, 30, 60, 90].map((n) => <option key={n} value={n}>{n} days</option>)}</select></div>
      {err && <p className="text-sm text-red-700">{err}</p>}
      {items && items.length === 0 && <p className="py-6 text-center text-sm text-[#6B7280]">No data yet — nothing expiring in this window.</p>}
      {items && items.length > 0 && (
        <table className="w-full text-sm"><thead><tr className="border-b text-left"><th className="py-2">Driver</th><th>Item</th><th>Vehicle</th><th>Expiry</th><th>Status</th></tr></thead>
          <tbody>{items.map((i, k) => (
            <tr key={k} className="border-b last:border-0"><td className="py-1.5">{i.full_name || '—'}</td><td>{i.item}</td><td className="font-mono">{i.vehicle || '—'}</td>
              <td className={i.expired ? 'font-semibold text-red-700' : 'text-amber-800'}>{i.expiry}{i.expired ? ' (expired)' : ''}</td><td><Badge s={i.status} /></td></tr>))}</tbody></table>)}
    </div>
  );
};

const Suspended: React.FC = () => {
  const [items, setItems] = useState<any[] | null>(null);
  useEffect(() => { (async () => { try { setItems((await readJson(await adminFetch('/api/admin/drivers/suspended'))).items); } catch { setItems([]); } })(); }, []);
  return (
    <div className={card}>
      {items && items.length === 0 && <p className="py-6 text-center text-sm text-[#6B7280]">No suspended drivers.</p>}
      {items && items.length > 0 && items.map((i) => (
        <div key={i.id} className="border-b py-2 text-sm last:border-0"><span className="font-semibold">{i.full_name}</span> · {i.district} · since {fmt(i.since)}<div className="text-xs text-red-700">{i.reason}</div></div>))}
    </div>
  );
};

const SettingsPanel: React.FC<{ setNotice: (n: { kind: 'ok' | 'err'; text: string } | null) => void }> = ({ setNotice }) => {
  const [enabled, setEnabled] = useState(false);
  const [url, setUrl] = useState('');
  const [types, setTypes] = useState<any[]>([]);
  const [nt, setNt] = useState({ key: '', label: '', requires_fitness: true, requires_permit: true });
  const load = async () => {
    try {
      const res = await adminFetch('/api/drivers/config');
      const cfg = await readJson(res);
      setEnabled(!!cfg.logistics_booking_enabled); setUrl(cfg.play_store_url || ''); setTypes(cfg.vehicle_types || []);
    } catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
  };
  useEffect(() => { void load(); }, []);
  const save = async () => {
    if (enabled && !window.confirm('Turn ON transport booking for farmers in the app?')) return;
    try {
      const saved = await readJson(await adminFetch('/api/admin/drivers/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ logistics_booking_enabled: enabled, play_store_url: url.trim() || null }) }));
      setNotice({ kind: 'ok', text: saved.pending_approval ? saved.message : 'Booking settings saved (audit-logged).' }); void load();
    } catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
  };
  const addType = async () => {
    try {
      const saved = await readJson(await adminFetch('/api/admin/drivers/vehicle-types', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...nt, sort_order: 200, is_active: true }) }));
      setNt({ key: '', label: '', requires_fitness: true, requires_permit: true }); setNotice({ kind: 'ok', text: saved.pending_approval ? saved.message : 'Vehicle type saved.' }); void load();
    } catch (e: any) { setNotice({ kind: 'err', text: e.message }); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className={`${card} space-y-3`}>
        <div className={label}>Farmer transport booking</div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />logistics_booking_enabled (app only; the website always shows the install gate)</label>
        <label className={label} htmlFor="psu">Play Store link</label>
        <input id="psu" className={input} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://play.google.com/store/apps/details?id=…" />
        <p className="text-xs text-[#6B7280]">Leave empty until the app is live; the “Get the app” button stays hidden.</p>
        <button onClick={() => void save()} className="rounded-lg bg-[#1F4D2B] px-3 py-2 text-sm font-semibold text-white">Save</button>
      </div>
      <div className={`${card} space-y-2`}>
        <div className={label}>Vehicle types</div>
        <ul className="text-sm">{types.map((t) => <li key={t.key}>{t.label} <span className="text-xs text-[#6B7280]">({t.key}{t.requires_fitness ? ', fitness' : ''}{t.requires_permit ? ', permit' : ''})</span></li>)}</ul>
        <div className="grid gap-2 sm:grid-cols-2">
          <input aria-label="New type key" className={input} placeholder="key e.g. container_truck" value={nt.key} onChange={(e) => setNt({ ...nt, key: e.target.value })} />
          <input aria-label="New type label" className={input} placeholder="Label" value={nt.label} onChange={(e) => setNt({ ...nt, label: e.target.value })} />
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={nt.requires_fitness} onChange={(e) => setNt({ ...nt, requires_fitness: e.target.checked })} />Requires fitness certificate</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={nt.requires_permit} onChange={(e) => setNt({ ...nt, requires_permit: e.target.checked })} />Requires permit</label>
        <button disabled={!nt.key || !nt.label} onClick={() => void addType()} className="rounded-lg border border-[#1F4D2B] px-3 py-1.5 text-sm font-semibold text-[#1F4D2B] disabled:opacity-40">Add / update type</button>
      </div>
    </div>
  );
};
