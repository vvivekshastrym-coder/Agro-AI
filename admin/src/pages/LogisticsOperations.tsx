import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Truck } from 'lucide-react';
import { adminFetch } from '../lib/api';
import { useAdminAuth } from '../context/AdminAuthContext';

// Logistics core (Phase 1): dispatch board, assisted booking, fee received, assign, tasks, disputes, ledger,
// and fare / fee / dispatch settings proposed for approval. No maps or payment gateway: distances are typed in
// and all money is recorded offline with a receipt reference.

const BASE = '/api/admin/logistics/v2';
const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50';
const primary = `${btn} bg-[#1B4332] text-white`;
const ghost = `${btn} border border-[#E7E5E4] text-[#1B4332]`;
const input = 'rounded-lg border border-[#E7E5E4] px-3 py-1.5 text-sm';
const rs = (p?: number | null) => (p === null || p === undefined ? '—' : `₹${(p / 100).toLocaleString('en-IN')}`);
const when = (v?: string | null) => (v ? new Date(v).toLocaleString() : '—');

async function call<T = any>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const res = await adminFetch(`${BASE}${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || (Array.isArray(data?.detail) ? 'Check the values entered.' : `Request failed (${res.status})`));
  return data as T;
}

async function propose(change_type: string, payload: unknown, reason: string) {
  const res = await adminFetch('/api/admin/governance/changes', { method: 'POST', body: JSON.stringify({ change_type, payload, reason }) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || 'Could not submit the change.');
  return data.status === 'applied' ? 'Applied (Super Admin change).' : 'Submitted for Super Admin approval.';
}

type Tab = 'board' | 'assisted' | 'tasks' | 'disputes' | 'drivers' | 'settings';

const LogisticsOperations: React.FC = () => {
  const [tab, setTab] = useState<Tab>('board');
  const [msg, setMsg] = useState('');
  const [overview, setOverview] = useState<any>(null);
  // Must keep one identity: the tabs reload their data when it changes, which wiped whatever was typed.
  const flash = useCallback((m: string) => { setMsg(m); window.setTimeout(() => setMsg(''), 6000); }, []);
  useEffect(() => { call('/overview').then(setOverview).catch((e) => flash(e.message)); }, [tab]);

  const tabs: [Tab, string][] = [['board', 'Dispatch board'], ['assisted', 'Assisted booking'], ['tasks', 'Staff tasks'],
    ['disputes', 'Disputes'], ['drivers', 'Driver balances'], ['settings', 'Fares, fees & settings']];

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2"><Truck size={20} className="text-[#1B4332]" /><h1 className="text-xl font-bold text-[#1B4332]">Logistics operations</h1></div>
      {overview && (
        <div className={`${card} flex flex-wrap gap-6 text-sm`}>
          <span>Booking: <b>{overview.booking_enabled ? 'open' : 'switched off'}</b></span>
          <span>Pilot districts: <b>{overview.pilot_districts.map((d: any) => d.district).join(', ') || 'none'}</b></span>
          <span>Fare rules: <b>{overview.fares_set}</b></span>
          <span>Village fee rows: <b>{overview.fees_set}</b></span>
          <span>Open tasks: <b>{overview.open_tasks}</b></span>
          <span>Open disputes: <b>{overview.open_disputes}</b></span>
          {Object.entries(overview.bookings_by_status || {}).map(([k, v]) => <span key={k}>{k}: <b>{String(v)}</b></span>)}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {tabs.map(([k, l]) => <button key={k} onClick={() => setTab(k)} className={tab === k ? primary : ghost}>{l}</button>)}
      </div>
      {msg && <p className="rounded-lg bg-[#FFF8EC] p-3 text-sm">{msg}</p>}
      {tab === 'board' && <Board flash={flash} />}
      {tab === 'assisted' && <Assisted flash={flash} />}
      {tab === 'tasks' && <Tasks flash={flash} />}
      {tab === 'disputes' && <Disputes flash={flash} />}
      {tab === 'drivers' && <Drivers flash={flash} />}
      {tab === 'settings' && <Settings flash={flash} />}
    </div>
  );
};

type P = { flash: (m: string) => void };

const Board: React.FC<P> = ({ flash }) => {
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState('');
  const [q, setQ] = useState('');
  const [sel, setSel] = useState<any>(null);
  const load = useCallback(() => {
    const p = new URLSearchParams();
    if (status) p.set('status', status);
    if (q) p.set('q', q);
    call(`/bookings?${p}`).then((d) => setRows(d.bookings)).catch((e) => flash(e.message));
  }, [status, q, flash]);
  useEffect(() => { load(); }, [load]);
  const open = (id: string) => call(`/bookings/${id}`).then(setSel).catch((e) => flash(e.message));

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className={card}>
        <div className="mb-3 flex flex-wrap gap-2">
          <select className={input} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>
            {['awaiting_fee', 'searching', 'no_driver', 'assigned', 'arrived', 'in_transit', 'delivered', 'completed', 'cancelled'].map((s) => <option key={s}>{s}</option>)}
          </select>
          <input className={input} placeholder="Ref or village" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className={ghost} onClick={load}><RefreshCw size={14} /> Refresh</button>
        </div>
        {!rows.length && <p className="text-sm text-[#6B7280]">No bookings.</p>}
        <table className="w-full text-xs">
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} onClick={() => open(r.id)} className="cursor-pointer border-t border-[#F3F4F6] hover:bg-[#F9FAFB]">
                <td className="py-2 font-semibold">{r.ref}</td><td>{r.village}, {r.district}</td><td>{r.drop}</td>
                <td>{r.status}{r.needs_review ? ' ⚠' : ''}</td><td>{r.fee_status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sel && <BookingPanel b={sel} reload={() => { open(sel.id); load(); }} flash={flash} />}
    </div>
  );
};

const BookingPanel: React.FC<{ b: any; reload: () => void } & P> = ({ b, reload, flash }) => {
  const [receipt, setReceipt] = useState('');
  const [km, setKm] = useState('');
  const [drivers, setDrivers] = useState<any[] | null>(null);
  const [reason, setReason] = useState('');
  const [refundRef, setRefundRef] = useState('');
  const [pin, setPin] = useState('');
  const { isSuperAdmin } = useAdminAuth();
  const [fee, setFee] = useState('');
  const [feeNote, setFeeNote] = useState('');
  const act = async (path: string, body: unknown = {}, ok = 'Saved.') => {
    try { await call(`/bookings/${b.id}${path}`, 'POST', body); flash(ok); reload(); } catch (e: any) { flash(e.message); }
  };
  return (
    <div className={`${card} space-y-3 text-sm`}>
      <div className="flex justify-between"><b>{b.ref}</b><span>{b.status} · {b.channel}</span></div>
      <p>{b.pickup.village}, {b.pickup.district} ({b.pickup.landmark || 'no landmark'}) → {b.drop.name}</p>
      <p>{b.goods}, {b.weight_kg} kg, {b.vehicle_type}</p>
      {b.contact && <p>Farmer: {b.contact.name} · {b.contact.phone} · consent {b.contact.consent_method}</p>}
      <p>Fee {rs(b.prebooking_fee_paise)} · {b.fee_status}{b.fee_receipt_ref ? ` · receipt ${b.fee_receipt_ref}` : ''}</p>
      {b.quote_internal && <p>Approximate fare {rs(b.quote_internal.total_paise)} for {b.quote_internal.distance_km} km (internal platform fee {rs(b.quote_internal.internal_platform_fee_paise)})</p>}
      <p>Rate {rs(b.agreed_rate_paise)} {b.rate_locked ? 'locked' : ''}{b.rate_flagged ? ' · differs a lot from quote' : ''}</p>
      {b.status === 'staff_review' && (isSuperAdmin ? (
        <div className="flex flex-wrap gap-2">
          <input className={input} type="number" min="0" placeholder="Booking fee ₹" value={fee} onChange={(e) => setFee(e.target.value)} />
          <input className={input} placeholder="Note (why this fee)" value={feeNote} onChange={(e) => setFeeNote(e.target.value)} />
          <button className={primary} disabled={fee === '' || feeNote.trim().length < 3} onClick={() => act('/review-fee', { fee_rupees: Number(fee), note: feeNote }, 'Fee set. Waiting for payment.')}>Set fee</button>
        </div>
      ) : <p className="text-amber-800">Over the distance limit: waiting for the Super Admin to set the booking fee.</p>)}
      {b.status === 'awaiting_fee' && (
        <div className="flex flex-wrap gap-2">
          <input className={input} placeholder="Receipt reference" value={receipt} onChange={(e) => setReceipt(e.target.value)} />
          <button className={primary} onClick={() => act('/fee-received', { mode: 'received_offline', receipt_ref: receipt }, 'Fee recorded. Dispatch started.')}>Fee received</button>
          <button className={ghost} onClick={() => act('/fee-received', { mode: 'collect_by_driver' }, 'Driver will collect the fee.')}>Driver collects</button>
        </div>
      )}
      {!b.rate_locked && !['completed', 'cancelled'].includes(b.status) && (
        <div className="flex gap-2">
          <input className={input} placeholder="Distance km (typed)" value={km} onChange={(e) => setKm(e.target.value)} />
          <button className={ghost} onClick={() => act('/distance', { distance_km: Number(km) }, 'Distance saved; approximate quote updated.')}>Save distance</button>
        </div>
      )}
      {['searching', 'no_driver', 'assigned', 'loaded', 'in_transit'].includes(b.status) && (
        <div className="space-y-2">
          <div className="flex gap-2">
            <button className={ghost} onClick={() => call(`/bookings/${b.id}/nearby-drivers`).then((d) => setDrivers(d.drivers)).catch((e) => flash(e.message))}>Nearby online drivers</button>
            {b.status === 'no_driver' && <button className={ghost} onClick={() => act('/redispatch', {}, 'Dispatch restarted.')}>Dispatch again</button>}
          </div>
          {drivers && !drivers.length && <p className="text-xs text-[#6B7280]">No suitable online driver right now.</p>}
          {drivers?.map((d) => (
            <div key={d.driver_profile_id} className="flex items-center justify-between rounded-lg border border-[#F3F4F6] p-2 text-xs">
              <span>{d.name} · {d.vehicle_type} {d.registration} · {d.distance_km !== null ? `${d.distance_km} km (approx.)` : 'no location'} · {d.completed_trips} trips</span>
              <button className={primary} onClick={() => act('/assign', { driver_profile_id: d.driver_profile_id }, 'Driver assigned.')}>{['loaded', 'in_transit'].includes(b.status) ? 'Hand over load' : 'Assign'}</button>
            </div>
          ))}
        </div>
      )}
      {b.status === 'arrived' && b.agreed_rate_paise && !b.rate_locked && (
        <button className={primary} onClick={() => act('/confirm-rate', {}, 'Rate locked (farmer confirmed by phone).')}>Farmer confirmed rate by phone</button>
      )}
      {b.status === 'completed' && !b.fare_confirmed && (
        <button className={primary} onClick={() => act('/confirm-fare', { reason: 'Farmer confirmed the amount paid on a phone call' }, 'Payment confirmation recorded.')}>Farmer confirmed payment by phone</button>
      )}
      {b.status !== 'cancelled' && b.status !== 'completed' && (
        <div className="flex flex-wrap gap-2">
          <input className={input} placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className={ghost} onClick={() => act('/cancel', { kind: 'admin_cancel', reason }, 'Cancelled.')}>Cancel booking</button>
          {['arrived', 'assigned', 'in_transit'].includes(b.status) && (
            <>
              <select className={input} value={pin} onChange={(e) => setPin(e.target.value)}><option value="">PIN help…</option><option value="pickup">pickup</option><option value="drop">drop</option></select>
              {pin && <button className={ghost} onClick={async () => {
                try { const r = await call(`/bookings/${b.id}/reveal-pin`, 'POST', { kind: pin, reason: reason || 'Farmer asked on a call' }); window.alert(`${pin} PIN: ${r.pin}\n${r.note}`); } catch (e: any) { flash(e.message); }
              }}>Read PIN to farmer</button>}
              {pin && <button className={ghost} onClick={() => act('/unlock-pin', { kind: pin, reason: reason || 'Unlocked after phone check' }, 'PIN attempts reset.')}>Unlock PIN</button>}
            </>
          )}
        </div>
      )}
      {b.fee_status === 'refunded' && (
        <div className="flex gap-2">
          <input className={input} placeholder="Refund reference" value={refundRef} onChange={(e) => setRefundRef(e.target.value)} />
          <button className={ghost} onClick={() => act('/refund-recorded', { reference: refundRef }, 'Refund recorded.')}>Refund paid</button>
        </div>
      )}
      <details><summary className="cursor-pointer text-xs text-[#6B7280]">Events, offers and photos</summary>
        <ul className="mt-2 space-y-1 text-xs">
          {b.events.map((e: any, i: number) => <li key={i} className={e.flagged ? 'text-red-700' : ''}>{when(e.at)} · {e.kind} {e.to ? `→ ${e.to}` : ''} · {e.actor_role}{e.offline ? ' (offline)' : ''}</li>)}
        </ul>
        <ul className="mt-2 space-y-1 text-xs">{b.offers.map((o: any, i: number) => <li key={i}>wave {o.wave} · {o.status} · {o.distance_km ?? '—'} km</li>)}</ul>
        <div className="mt-2 flex flex-wrap gap-2">{b.photos.map((p: any) => p.url ? <a key={p.id} href={p.url} target="_blank" rel="noreferrer" className="text-xs underline">{p.kind}</a> : <span key={p.id} className="text-xs">{p.kind}</span>)}</div>
      </details>
    </div>
  );
};

const Assisted: React.FC<P> = ({ flash }) => {
  const [phone, setPhone] = useState('');
  const [found, setFound] = useState<any>(null);
  const [contact, setContact] = useState({ name: '', village: '', district: '', state: 'Karnataka', consent_method: 'phone_call_verbal', consent_text: 'Farmer agreed on the call that Agro AI may use these details to arrange transport.' });
  const [contactId, setContactId] = useState('');
  const [f, setF] = useState<any>({ pickup_state: 'Karnataka', pickup_district: '', pickup_village: '', pickup_landmark: '', drop_name: '', goods: '', weight_kg: '', vehicle_type: '', distance_km: '' });
  const [types, setTypes] = useState<any[]>([]);
  useEffect(() => { call('/settings').then((s) => setTypes(s.vehicle_types)).catch(() => {}); }, []);
  const search = () => call(`/contacts?phone=${encodeURIComponent(phone)}`).then(setFound).catch((e) => flash(e.message));
  const create = async () => {
    try { const r = await call('/contacts', 'POST', { phone, ...contact }); setContactId(r.id); flash('Contact saved with consent.'); } catch (e: any) { flash(e.message); }
  };
  const book = async () => {
    try {
      const body: any = { ...f, contact_id: contactId, weight_kg: Number(f.weight_kg) };
      if (f.distance_km) body.distance_km = Number(f.distance_km); else delete body.distance_km;
      if (!body.pickup_landmark) delete body.pickup_landmark;
      if (!body.phone_confirmed) delete body.phone_confirmed;
      const r = await call('/bookings', 'POST', body);
      flash(`Booking ${r.ref} created. Collect the fee ${rs(r.prebooking_fee_paise)} and record the receipt on the board.`);
    } catch (e: any) { flash(e.message); }
  };
  const set = (k: string) => (e: any) => setF((x: any) => ({ ...x, [k]: e.target.value }));
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className={`${card} space-y-2 text-sm`}>
        <p className="font-semibold">1. Find or record the farmer</p>
        <div className="flex gap-2"><input className={input} placeholder="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} /><button className={ghost} onClick={search}>Search</button></div>
        {found && (
          <div className="space-y-1">
            <p className="text-xs">{found.has_app_account ? 'Has the app: notifications go to their inbox.' : 'No app account: you will get "notify manually" tasks.'}</p>
            {found.contacts.map((c: any) => <button key={c.id} className={ghost} onClick={() => setContactId(c.id)}>{c.name}, {c.village || '—'} (consent {c.consent_method})</button>)}
          </div>
        )}
        <input className={input} placeholder="Name" value={contact.name} onChange={(e) => setContact({ ...contact, name: e.target.value })} />
        <input className={input} placeholder="Village" value={contact.village} onChange={(e) => setContact({ ...contact, village: e.target.value })} />
        <input className={input} placeholder="District" value={contact.district} onChange={(e) => setContact({ ...contact, district: e.target.value })} />
        <select className={input} value={contact.consent_method} onChange={(e) => setContact({ ...contact, consent_method: e.target.value })}>
          <option value="phone_call_verbal">Consent given on the phone call</option><option value="written">Written consent</option><option value="in_person">In person</option>
        </select>
        <textarea className={`${input} w-full`} value={contact.consent_text} onChange={(e) => setContact({ ...contact, consent_text: e.target.value })} />
        <button className={primary} onClick={create}>Save contact with consent</button>
        {contactId && <p className="text-xs text-[#1B4332]">Selected contact: {contactId}</p>}
      </div>
      <div className={`${card} space-y-2 text-sm`}>
        <p className="font-semibold">2. Booking details</p>
        {['pickup_state', 'pickup_district', 'pickup_village', 'pickup_landmark', 'drop_name', 'goods', 'weight_kg', 'distance_km'].map((k) => (
          <input key={k} className={`${input} w-full`} placeholder={k.replace(/_/g, ' ') + (k === 'distance_km' ? ' (optional, typed)' : '')} value={f[k]} onChange={set(k)} />
        ))}
        <select className={`${input} w-full`} value={f.phone_confirmed || ''} onChange={set('phone_confirmed')} aria-label="Phone check">
          <option value="">Phone number not checked (no first-booking discount)</option>
          <option value="farmer_called_from_number">Farmer called from this number</option>
          <option value="staff_called_back">I called this number back</option>
        </select>
        <select className={`${input} w-full`} value={f.vehicle_type} onChange={set('vehicle_type')}>
          <option value="">Vehicle type</option>{types.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </select>
        <button className={primary} disabled={!contactId} onClick={book}>Create booking</button>
      </div>
    </div>
  );
};

const Tasks: React.FC<P> = ({ flash }) => {
  const [rows, setRows] = useState<any[]>([]);
  const load = useCallback(() => call('/tasks').then((d) => setRows(d.tasks)).catch((e) => flash(e.message)), [flash]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-2">
      {!rows.length && <p className={card}>No open tasks.</p>}
      {rows.map((t) => (
        <div key={t.id} className={`${card} text-sm ${t.priority === 'urgent' ? 'border-red-300' : ''}`}>
          <div className="flex justify-between"><b>{t.title}</b><span className="text-xs">{t.kind} · {when(t.created_at)}</span></div>
          {t.booking_ref && <p className="text-xs">Booking {t.booking_ref} · {t.district}</p>}
          {t.prefilled_text && <pre className="mt-2 whitespace-pre-wrap rounded-lg bg-[#F9FAFB] p-2 text-xs">{t.prefilled_text}</pre>}
          <div className="mt-2 flex gap-2">
            {t.phone_hint && <button className={ghost} onClick={() => call(`/tasks/${t.id}/phone`).then((r) => window.alert(r.phone)).catch((e) => flash(e.message))}>Show number ({t.phone_hint})</button>}
            {t.prefilled_text && <button className={ghost} onClick={() => navigator.clipboard?.writeText(t.prefilled_text)}>Copy text</button>}
            <button className={primary} onClick={() => call(`/tasks/${t.id}/done`, 'POST', {}).then(load).catch((e) => flash(e.message))}>Done</button>
          </div>
        </div>
      ))}
    </div>
  );
};

const Disputes: React.FC<P> = ({ flash }) => {
  const [rows, setRows] = useState<any[]>([]);
  const [text, setText] = useState<Record<string, string>>({});
  const load = useCallback(() => call('/disputes').then((d) => setRows(d.disputes)).catch((e) => flash(e.message)), [flash]);
  useEffect(() => { load(); }, [load]);
  const resolve = (id: string, outcome: string) => call(`/disputes/${id}/resolve`, 'POST', { outcome, resolution: text[id] || '' }).then(load).catch((e) => flash(e.message));
  return (
    <div className="space-y-2">
      {!rows.length && <p className={card}>No disputes.</p>}
      {rows.map((d) => (
        <div key={d.id} className={`${card} text-sm`}>
          <div className="flex justify-between"><b>{d.booking_ref} · {d.category}</b><span className="text-xs">{d.status} · raised by {d.raised_role}</span></div>
          <p className="mt-1">{d.description}</p>
          {d.resolution && <p className="mt-1 text-xs">Outcome {d.outcome}: {d.resolution}</p>}
          {d.status !== 'resolved' && (
            <div className="mt-2 flex flex-wrap gap-2">
              {d.status === 'open' && <button className={ghost} onClick={() => call(`/disputes/${d.id}/take`, 'POST').then(load).catch((e) => flash(e.message))}>Take</button>}
              <input className={`${input} flex-1`} placeholder="Resolution (mid admin)" value={text[d.id] || ''} onChange={(e) => setText({ ...text, [d.id]: e.target.value })} />
              {['favour_farmer', 'favour_driver', 'split', 'no_fault'].map((o) => <button key={o} className={ghost} onClick={() => resolve(d.id, o)}>{o.replace('_', ' ')}</button>)}
            </div>
          )}
        </div>
      ))}
    </div>
  );
};

const Drivers: React.FC<P> = ({ flash }) => {
  const [rows, setRows] = useState<any[]>([]);
  const [ledger, setLedger] = useState<any>(null);
  const [amt, setAmt] = useState('');
  const [ref, setRef] = useState('');
  const [reason, setReason] = useState('');
  const load = useCallback(() => call('/drivers/balances?only_owing=true').then((d) => setRows(d.drivers)).catch((e) => flash(e.message)), [flash]);
  useEffect(() => { load(); }, [load]);
  const open = (id: string) => call(`/drivers/${id}/ledger`).then(setLedger).catch((e) => flash(e.message));
  const post = async (path: string, body: unknown, ok: string) => {
    try { await call(path, 'POST', body); flash(ok); load(); if (ledger) open(ledger.driver.driver_profile_id); } catch (e: any) { flash(e.message); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className={card}>
        <p className="mb-2 text-sm font-semibold">Drivers owing Agro AI (booking fees they collected)</p>
        {!rows.length && <p className="text-sm text-[#6B7280]">No driver owes anything.</p>}
        {rows.map((d) => (
          <button key={d.driver_profile_id} onClick={() => open(d.driver_profile_id)} className="flex w-full justify-between border-t border-[#F3F4F6] py-2 text-left text-xs">
            <span>{d.name} · {d.district}{d.blocked ? ' · blocked' : ''}{d.overdue ? ' · overdue' : ''}</span><b>{rs(d.balance_paise)}</b>
          </button>
        ))}
      </div>
      {ledger && (
        <div className={`${card} space-y-2 text-sm`}>
          <div className="flex justify-between"><b>{ledger.driver.name}</b><span>Owes {rs(ledger.driver.balance_paise)}</span></div>
          {ledger.appeal && <p className="rounded-lg bg-[#FFF8EC] p-2 text-xs">Appeal ({when(ledger.appeal.at)}): {ledger.appeal.text}</p>}
          <table className="w-full text-xs"><tbody>
            {ledger.entries.map((e: any) => <tr key={e.id} className="border-t border-[#F3F4F6]"><td className="py-1">{when(e.created_at)}</td><td>{e.kind}</td><td>{e.reference || e.note}</td><td className="text-right">{rs(e.amount_paise)}</td></tr>)}
          </tbody></table>
          <div className="flex flex-wrap gap-2">
            <input className={input} placeholder="Amount ₹" value={amt} onChange={(e) => setAmt(e.target.value)} />
            <input className={input} placeholder="Receipt reference" value={ref} onChange={(e) => setRef(e.target.value)} />
            <button className={primary} onClick={() => post(`/drivers/${ledger.driver.driver_profile_id}/settlements`, { amount_paise: Math.round(Number(amt) * 100), reference: ref }, 'Settlement recorded.')}>Record settlement</button>
          </div>
          <div className="flex flex-wrap gap-2">
            <input className={`${input} flex-1`} placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            {ledger.driver.blocked
              ? <button className={ghost} onClick={() => post(`/drivers/${ledger.driver.driver_profile_id}/unblock`, { reason }, 'Unblocked.')}>Unblock</button>
              : <button className={ghost} onClick={() => post(`/drivers/${ledger.driver.driver_profile_id}/block`, { reason }, 'Blocked.')}>Block driver</button>}
          </div>
        </div>
      )}
    </div>
  );
};


// Booking confirmation fee: distance slabs, village list with optional fixed fee, versions and a preview.
// Admins submit requests; only the Super Admin approves and publishes. Staff can read and use the preview.
const FeeTable: React.FC<{ submit: (type: string, payload: unknown) => Promise<void>; flash: (m: string) => void }> = ({ submit, flash }) => {
  const [t, setT] = useState<any>(null);
  const [slabText, setSlabText] = useState('');
  const [startsOn, setStartsOn] = useState('');
  const [villageText, setVillageText] = useState('');
  const [pv, setPv] = useState({ state: '', district: '', village: '', distance_km: '' });
  const [result, setResult] = useState<any>(null);
  const load = useCallback(() => call('/fee-table').then(setT).catch((e) => flash(e.message)), [flash]);
  useEffect(() => { load(); }, [load]);
  if (!t) return <div className={card}><p className="text-sm">Loading the booking fee table…</p></div>;
  const live = t.versions.find((v: any) => v.version === t.published_version);
  const parseSlabs = () => slabText.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const [from, to, fee, step] = l.split(',').map((x) => x.trim());
    return { from_km: Number(from), to_km: to === '' || to === '-' ? null : Number(to), fee_rupees: Number(fee), ...(step ? { step_rupees: Number(step) } : {}) };
  });
  const parseVillages = () => villageText.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const [state, district, taluk, village, fee, active, from] = l.split(',').map((x) => x.trim());
    return { state, district, taluk, village, ...(fee ? { fee_paise: Math.round(Number(fee) * 100) } : { fee_paise: null }),
             active: active !== 'off', ...(from ? { effective_from: from } : {}) };
  });
  const preview = async () => {
    try { setResult(await call('/fee-preview', 'POST', { ...pv, distance_km: Number(pv.distance_km) })); } catch (e: any) { setResult(null); flash(e.message); }
  };
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="mb-1 text-sm font-semibold">Booking confirmation fee: distance slabs</p>
        <p className="mb-2 text-xs text-[#6B7280]">
          Distance is rounded up to the next whole km, then the slab is chosen (the upper end is included). Trips over {t.cap_km} km go to staff review.
          {t.published_version === null && ' No table is published, so booking is closed ("Coming soon") until the Super Admin approves one.'}
        </p>
        {live && (
          <table className="mb-2 text-xs"><thead><tr><th className="pr-3 text-left">From km</th><th className="pr-3 text-left">To km</th><th className="pr-3 text-left">Fee ₹</th><th className="text-left">Extra per further 10 km</th></tr></thead>
            <tbody>{live.rows.map((r: any, i: number) => <tr key={i}><td className="pr-3">{r.from_km}</td><td className="pr-3">{r.to_km ?? 'open'}</td><td className="pr-3">{r.fee_rupees}</td><td>{r.step_rupees ?? '—'}</td></tr>)}</tbody></table>
        )}
        <p className="text-xs">Live version: {t.published_version ?? 'none'}. {!!t.pending_changes.length && `Waiting for approval: ${t.pending_changes.map((c: any) => c.summary).join('; ')}`}</p>
        <p className="mt-2 text-xs">One slab per line: from km, to km (- for open), fee in rupees, extra rupees per further 10 km (last slab only).</p>
        <textarea className={`${input} mt-1 h-24 w-full font-mono`} value={slabText} onChange={(e) => setSlabText(e.target.value)} aria-label="Slab rows" />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <label className="text-xs">Starts on (optional) <input className={input} type="date" value={startsOn} onChange={(e) => setStartsOn(e.target.value)} /></label>
          <button className={primary} onClick={() => submit('lg_fee_slabs', { rows: parseSlabs(), ...(startsOn ? { effective_from: startsOn } : {}) }).then(load)}>Submit fee table</button>
        </div>
        <details className="mt-3 text-xs"><summary className="cursor-pointer font-semibold">Version history ({t.versions.length})</summary>
          {t.versions.map((v: any) => <p key={v.version} className="mt-1">v{v.version} · {v.active ? 'on' : 'switched off'} · from {when(v.effective_from)} · {v.rows.map((r: any) => `${r.from_km}-${r.to_km ?? '…'}: ₹${r.fee_rupees}${r.step_rupees ? ` (+₹${r.step_rupees}/10 km)` : ''}`).join(' | ')}</p>)}
        </details>
      </div>
      <div className={card}>
        <p className="mb-1 text-sm font-semibold">Open villages (pilot list)</p>
        <p className="mb-2 text-xs text-[#6B7280]">Booking is closed for any village not listed. A village uses the slabs unless it has a fixed fee (override).</p>
        <table className="text-xs"><tbody>{t.villages.map((v: any, i: number) => <tr key={i} className="border-t border-[#F3F4F6]"><td className="pr-3">{v.district}</td><td className="pr-3">{v.taluk || '—'}</td><td className="pr-3">{v.village}</td><td className="pr-3">{v.fee_rupees === null ? 'slabs' : `fixed ₹${v.fee_rupees}`}</td><td>{v.active ? 'on' : 'off'}</td></tr>)}</tbody></table>
        {!t.villages.length && <p className="text-xs text-[#6B7280]">No villages listed yet: nobody can book.</p>}
        <p className="mt-2 text-xs">One village per line: state, district, taluk, village, fixed fee in rupees (leave empty to use the slabs), on or off, start date (optional). The district must be in the open districts setting.</p>
        <textarea className={`${input} mt-1 h-24 w-full font-mono`} value={villageText} onChange={(e) => setVillageText(e.target.value)} aria-label="Village rows" />
        <button className={`${primary} mt-2`} onClick={() => submit('lg_village_fees', { rows: parseVillages() }).then(load)}>Submit villages</button>
      </div>
      <div className={card}>
        <p className="mb-2 text-sm font-semibold">Preview a fee</p>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          {(['state', 'district', 'village', 'distance_km'] as const).map((k) => <input key={k} className={input} placeholder={k === 'distance_km' ? 'Distance km' : k} value={pv[k]} onChange={(e) => setPv({ ...pv, [k]: e.target.value })} />)}
          <button className={ghost} onClick={preview}>Preview</button>
        </div>
        {result && <p className="mt-2 text-sm">{result.needs_staff_review ? `Over ${result.cap_km} km: staff review, no fee quoted.` : `₹${result.fee_rupees} (${result.distance_km_used} km used, ${result.rule})`}</p>}
      </div>
    </div>
  );
};

const Settings: React.FC<P> = ({ flash }) => {
  const [s, setS] = useState<any>(null);
  const [settingsText, setSettingsText] = useState('');
  const [fare, setFare] = useState<Record<string, string>>({ vehicle_type: '' });
  const [slabs, setSlabs] = useState('');
  const [reason, setReason] = useState('');
  const load = useCallback(() => call('/settings').then((d) => { setS(d); setSettingsText(JSON.stringify(d.settings, null, 2)); }).catch((e) => flash(e.message)), [flash]);
  useEffect(() => { load(); }, [load]);
  const submit = async (type: string, payload: unknown) => {
    let why = reason.trim();
    if (why.length < 5) {   // the reason box is far above the buttons, so ask right here
      why = (window.prompt('Reason for this change (at least 5 characters):') || '').trim();
      if (why.length < 5) { window.alert('Nothing was submitted: a reason of at least 5 characters is needed.'); return; }
      setReason(why);
    }
    try { const done = await propose(type, payload, why); flash(done); window.alert(done); load(); }
    catch (e: any) { flash(e.message); window.alert(e.message); }
  };
  if (!s) return <p className={card}>Loading…</p>;
  const numeric = s.fare_fields.filter((f: string) => f !== 'km_slabs' && f !== 'is_active');
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="text-sm">Every change here goes to the Super Admin for approval (Approvals &amp; Governance). Amounts are in paise (₹1 = 100 paise). Nothing is pre-filled: the owner enters real values.</p>
        <input className={`${input} mt-2 w-full`} placeholder="Reason for the change (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
        {!!s.pending_changes.length && <p className="mt-2 text-xs">Waiting for approval: {s.pending_changes.map((c: any) => c.summary).join('; ')}</p>}
      </div>
      <div className={card}>
        <p className="mb-2 font-semibold text-sm">Fare table (by vehicle type)</p>
        {!s.fares.length && <p className="text-xs text-[#6B7280]">No fare rules yet.</p>}
        <div className="overflow-x-auto"><table className="text-xs"><thead><tr><th className="pr-2 text-left">type</th>{numeric.map((f: string) => <th key={f} className="pr-2 text-left">{f.replace('_paise', '')}</th>)}</tr></thead>
          <tbody>{s.fares.map((r: any) => <tr key={r.vehicle_type}><td className="pr-2">{r.vehicle_type}{r.is_active ? '' : ' (off)'}</td>{numeric.map((f: string) => <td key={f} className="pr-2">{r[f]}</td>)}</tr>)}</tbody></table></div>
        <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
          <select className={input} value={fare.vehicle_type} onChange={(e) => setFare({ ...fare, vehicle_type: e.target.value })}>
            <option value="">Vehicle type</option>{s.vehicle_types.map((t: any) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </select>
          {numeric.map((f: string) => <input key={f} className={input} placeholder={f} value={fare[f] || ''} onChange={(e) => setFare({ ...fare, [f]: e.target.value })} />)}
          <input className={input} placeholder='km slabs JSON, e.g. [{"up_to_km":10,"per_km_paise":0}]' value={slabs} onChange={(e) => setSlabs(e.target.value)} />
        </div>
        <button className={`${primary} mt-2`} onClick={() => {
          const payload: any = { vehicle_type: fare.vehicle_type };
          for (const f of numeric) if (fare[f] !== undefined && fare[f] !== '') payload[f] = Number(fare[f]);
          if (slabs.trim()) { try { payload.km_slabs = JSON.parse(slabs); } catch { flash('Slabs are not valid JSON.'); return; } }
          submit('lg_fare', payload);
        }}>Submit fare rule</button>
      </div>
      <FeeTable submit={submit} flash={flash} />
      <div className={card}>
        <p className="mb-2 font-semibold text-sm">Dispatch and booking settings</p>
        <p className="text-xs">Edit the values you want to change. Only changed keys are submitted.</p>
        <ul className="mt-1 list-disc pl-4 text-xs">
          <li>booking_phone, booking_phone_hours: shown in the app. ಆ್ಯಪ್‌ನಲ್ಲಿ ತೋರಿಸುವ ಫೋನ್ ಮತ್ತು ಸಮಯ.</li>
          <li>booking_fee_payment_timeout_minutes (0 = off): cancel unpaid bookings. ಶುಲ್ಕ ಪಾವತಿಸದ ಬುಕಿಂಗ್ ರದ್ದು.</li>
          <li>farmer_payment_confirm_wait_hours (0 = off): then staff call the farmer. ನಂತರ ಸಿಬ್ಬಂದಿ ರೈತರಿಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ.</li>
          <li>no_driver_refund_hours (0 = off): cancel and refund when no driver is found. ಚಾಲಕರು ಸಿಗದಿದ್ದರೆ ಮರುಪಾವತಿ.</li>
          <li>first_booking_discount_*: off the driver fare, verified phone numbers only. ದೃಢೀಕರಿಸಿದ ಫೋನ್‌ಗೆ ಮಾತ್ರ ಬಾಡಿಗೆ ರಿಯಾಯಿತಿ.</li>
          <li>pickup_free_wait_minutes (0 = no limit): wait needed before a no-show. ನೋ-ಶೋ ಮೊದಲು ಕಾಯುವ ನಿಮಿಷ.</li>
          <li>farmer_payment_reminder_hours (0 = off): remind the farmer. ರೈತರಿಗೆ ನೆನಪಿಸುವಿಕೆ.</li>
          <li>block_vehicle_without_fare: a vehicle class with no fare cannot be booked. ದರ ಇಲ್ಲದ ವಾಹನ ಬುಕ್ ಆಗುವುದಿಲ್ಲ.</li>
          <li>cancellation_charge_paise: kept when a farmer cancels after a driver accepts. ಚಾಲಕ ಒಪ್ಪಿದ ನಂತರ ರದ್ದತಿ ಕಡಿತ.</li>
          <li>cancellation_rules fee: refund, keep, or partial with deduct_paise. ಪೂರ್ಣ, ಭಾಗಶಃ ಅಥವಾ ಮರುಪಾವತಿ ಇಲ್ಲ.</li>
        </ul>
        <textarea className={`${input} mt-1 h-72 w-full font-mono text-xs`} value={settingsText} onChange={(e) => setSettingsText(e.target.value)} />
        <button className={`${primary} mt-2`} onClick={() => {
          let next: any;
          try { next = JSON.parse(settingsText); } catch { flash('Settings are not valid JSON.'); return; }
          const changed: any = {};
          for (const k of Object.keys(next)) if (JSON.stringify(next[k]) !== JSON.stringify(s.settings[k])) changed[k] = next[k];
          if (!Object.keys(changed).length) { flash('Nothing changed.'); return; }
          submit('lg_settings', changed);
        }}>Submit settings</button>
      </div>
    </div>
  );
};

export default LogisticsOperations;
