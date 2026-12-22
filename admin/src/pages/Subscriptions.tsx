import React, { useCallback, useEffect, useState } from 'react';
import { useAdminAuth } from '../context/AdminAuthContext';
import { adminFetch } from '../lib/api';
import { RefreshCw } from 'lucide-react';

type Tab = 'overview' | 'subscribers' | 'refunds';

const inr = (minor: number | null | undefined) => (minor == null ? '—' : `₹${(minor / 100).toLocaleString('en-IN')}`);
const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—');

async function call(url: string, method = 'GET', body?: unknown) {
  const res = await adminFetch(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || (typeof data?.detail === 'string' ? data.detail : '') || `Request failed (${res.status})`);
  return data;
}

const card = 'bg-white border border-[#E5DFD3] rounded-xl p-4';
const btn = 'px-3 py-1.5 rounded-lg text-xs font-semibold border border-[#1B4332] text-[#1B4332] hover:bg-[#F1EDE1] disabled:opacity-50';
const btnPrimary = 'px-3 py-1.5 rounded-lg text-xs font-semibold bg-[#1B4332] text-white hover:bg-[#2D6A4F] disabled:opacity-50';
const input = 'w-full px-3 py-2 rounded-lg border border-gray-300 text-sm';

export const Subscriptions: React.FC = () => {
  const { isSuperAdmin } = useAdminAuth();
  const [tab, setTab] = useState<Tab>('overview');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [enforcement, setEnforcement] = useState<boolean | null>(null);
  const [dash, setDash] = useState<any>(null);
  const [subs, setSubs] = useState<any[]>([]);
  const [env, setEnv] = useState('');
  const [farmerId, setFarmerId] = useState('');
  const [farmer, setFarmer] = useState<any>(null);
  const [adj, setAdj] = useState({ action: 'extend_days', amount: 1, feature: 'diagnose_leaf', reason: '' });
  const [refunds, setRefunds] = useState<any[]>([]);
  const [reqOrder, setReqOrder] = useState('');
  const [reqReason, setReqReason] = useState('');
  const [override, setOverride] = useState<Record<string, string>>({});

  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e: any) { setErr(e.message || 'Something went wrong'); } finally { setBusy(false); }
  }, []);

  const loadOverview = useCallback(() => run(async () => {
    const [e, d] = await Promise.all([call('/api/admin/subscriptions/enforcement'), call('/api/admin/subscriptions/dashboard')]);
    setEnforcement(e.enabled); setDash(d);
  }), [run]);
  const loadSubs = useCallback(() => run(async () => {
    const q = env ? `?environment=${env}` : '';
    setSubs((await call(`/api/admin/subscriptions/subscribers${q}`)).subscribers || []);
  }), [run, env]);
  const loadRefunds = useCallback(() => run(async () => {
    setRefunds((await call('/api/admin/subscriptions/refund-requests?status=all')).refund_requests || []);
  }), [run]);

  useEffect(() => { if (tab === 'overview') loadOverview(); if (tab === 'subscribers') loadSubs(); if (tab === 'refunds') loadRefunds(); }, [tab, loadOverview, loadSubs, loadRefunds]);

  const toggleEnforcement = () => run(async () => {
    const next = !enforcement;
    if (!window.confirm(next
      ? 'Turn plan limits ON? Paid plans will start to control Diagnose and AgroGPT for every farmer.'
      : 'Turn plan limits OFF? Everyone goes back to the Free limits.')) return;
    await call('/api/admin/subscriptions/enforcement', 'POST', { enabled: next });
    setEnforcement(next); setMsg(`Plan limits are now ${next ? 'ON' : 'OFF'}.`);
  });

  const openFarmer = () => run(async () => { if (farmerId.trim()) setFarmer(await call(`/api/admin/subscriptions/subscribers/${encodeURIComponent(farmerId.trim())}`)); });
  const adjust = () => run(async () => {
    if (!farmer) return;
    const body: any = { action: adj.action, amount: Number(adj.amount), reason: adj.reason };
    if (adj.action === 'add_credits') body.feature = adj.feature;
    await call(`/api/admin/subscriptions/subscribers/${encodeURIComponent(farmer.user_id)}/adjust`, 'POST', body);
    setMsg('Adjustment saved and recorded in the audit log.'); setFarmer(await call(`/api/admin/subscriptions/subscribers/${encodeURIComponent(farmer.user_id)}`));
    setAdj({ ...adj, reason: '' });
  });
  const requestRefund = () => run(async () => {
    await call(`/api/admin/subscriptions/orders/${encodeURIComponent(reqOrder.trim())}/refund-request`, 'POST', { reason: reqReason });
    setMsg('Refund request sent to the Super Admin.'); setReqOrder(''); setReqReason(''); loadRefunds();
  });
  const decide = (id: string, approve: boolean) => run(async () => {
    if (approve && !window.confirm('Approve this refund? Money is sent back through Cashfree and cannot be undone.')) return;
    await call(`/api/admin/subscriptions/refund-requests/${id}/${approve ? 'approve' : 'reject'}`, 'POST',
      approve ? { override_reason: override[id] || null } : { note: override[id] || null });
    setMsg(approve ? 'Refund approved and sent to Cashfree.' : 'Refund request rejected.'); loadRefunds();
  });

  const tabs: [Tab, string][] = [['overview', 'Overview'], ['subscribers', 'Subscribers'], ['refunds', 'Refunds']];

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h2 className="font-display text-2xl font-bold text-[#1B4332]">Subscriptions</h2>
          <p className="text-sm text-[#6B7280]">Subscribers, refunds and real revenue. Test (sandbox) payments are never counted.</p>
        </div>
        <button className={btn} onClick={() => (tab === 'overview' ? loadOverview() : tab === 'subscribers' ? loadSubs() : loadRefunds())} disabled={busy}>
          <RefreshCw size={14} className={busy ? 'animate-spin inline mr-1' : 'inline mr-1'} />Refresh
        </button>
      </div>

      <div className="flex gap-2 flex-wrap">
        {tabs.map(([id, label]) => (
          <button key={id} onClick={() => setTab(id)} className={tab === id ? btnPrimary : btn}>{label}</button>
        ))}
      </div>

      {msg && <div className="p-3 rounded-lg bg-green-50 border border-green-200 text-green-800 text-sm" onClick={() => setMsg(null)}>{msg}</div>}
      {err && <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" onClick={() => setErr(null)}>{err}</div>}

      {tab === 'overview' && (
        <div className="space-y-4">
          <div className={`${card} flex items-center justify-between gap-3 flex-wrap`}>
            <div>
              <div className="font-semibold text-[#1B4332]">Plan limits are {enforcement == null ? '…' : enforcement ? 'ON' : 'OFF'}</div>
              <div className="text-xs text-[#6B7280]">While OFF, Diagnose and AgroGPT use the Free limits for everyone. Turn ON only after plans are published and tested in sandbox.</div>
            </div>
            <button className={btnPrimary} disabled={!isSuperAdmin || busy || enforcement == null} onClick={toggleEnforcement}
              title={isSuperAdmin ? '' : 'Super Admin only'}>{enforcement ? 'Turn OFF' : 'Turn ON'}</button>
          </div>
          {dash && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                {[['Active paid subscribers', dash.active_subscribers], ['Gross charges', inr(dash.gross_charges_minor)],
                  ['Refunds', inr(dash.refunds_minor)], ['Net revenue', inr(dash.net_revenue_minor)]].map(([k, v]) => (
                  <div key={String(k)} className={card}><div className="text-xs text-[#6B7280]">{k}</div><div className="text-xl font-bold text-[#1B4332]">{String(v)}</div></div>
                ))}
              </div>
              <div className={card}>
                <div className="font-semibold text-sm mb-1">Active by plan</div>
                {Object.keys(dash.active_by_plan || {}).length === 0 ? <div className="text-sm text-[#6B7280]">No paid subscribers yet.</div> :
                  Object.entries(dash.active_by_plan).map(([k, v]) => <div key={k} className="text-sm">{k}: <b>{String(v)}</b></div>)}
              </div>
              <div className={card}>
                <div className="font-semibold text-sm mb-1">Paid credits used (all time)</div>
                <div className="text-sm">Diagnoses: <b>{dash.paid_credits_used?.diagnose_leaf ?? 0}</b> · AgroGPT: <b>{dash.paid_credits_used?.kisan_chat ?? 0}</b></div>
                <div className="text-xs text-[#6B7280] mt-2">
                  AI cost per diagnosis: {dash.estimated_ai_cost_paise?.per_diagnosis ?? 'not recorded'} paise · per AgroGPT question: {dash.estimated_ai_cost_paise?.per_agrogpt_question ?? 'not recorded'} paise.
                  {' '}{dash.estimated_ai_cost_paise?.note}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'subscribers' && (
        <div className="space-y-4">
          <div className="flex gap-2 items-center flex-wrap">
            <select className={`${input} !w-auto`} value={env} onChange={(e) => setEnv(e.target.value)}>
              <option value="">All (real and test)</option><option value="production">Real only</option><option value="sandbox">Test only</option>
            </select>
            <input className={`${input} !w-64`} placeholder="Farmer id" value={farmerId} onChange={(e) => setFarmerId(e.target.value)} />
            <button className={btn} onClick={openFarmer} disabled={busy}>Open farmer</button>
          </div>
          <div className={`${card} overflow-x-auto`}>
            <table className="w-full text-sm"><thead><tr className="text-left text-xs text-[#6B7280]"><th className="p-1">Farmer</th><th>Plan</th><th>Status</th><th>Period</th><th>Mode</th></tr></thead>
              <tbody>{subs.map((s) => (
                <tr key={s.id} className="border-t border-[#F1EDE1] cursor-pointer" onClick={() => { setFarmerId(s.user_id); }}>
                  <td className="p-1 font-mono text-xs">{s.user_id}</td><td>{s.plan}</td><td>{s.status}{s.cancel_at_period_end ? ' (not renewing)' : ''}</td>
                  <td>{day(s.period_start)} → {day(s.period_end)}</td><td>{s.environment === 'production' ? 'Real' : 'Test'}</td></tr>))}
                {subs.length === 0 && <tr><td colSpan={5} className="p-3 text-[#6B7280]">No subscriptions yet.</td></tr>}
              </tbody></table>
          </div>
          {farmer && (
            <div className={`${card} space-y-3`}>
              <div className="font-semibold">Farmer {farmer.user_id}</div>
              <div className="text-sm">Plan: <b>{farmer.usage?.plan?.name}</b>{farmer.usage?.plan?.period_end ? ` · ends ${day(farmer.usage.plan.period_end)}` : ''}</div>
              <div className="text-sm">Diagnoses today: {farmer.usage?.credits?.diagnose_leaf?.used ?? 0} / {farmer.usage?.credits?.diagnose_leaf?.limit ?? '—'} ·
                {' '}AgroGPT today: {farmer.usage?.credits?.kisan_chat?.used ?? 0} / {farmer.usage?.credits?.kisan_chat?.limit ?? 'full access'}</div>
              <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr className="text-left text-[#6B7280]"><th>Order</th><th>Amount</th><th>Status</th><th>Kind</th><th>Mode</th></tr></thead>
                <tbody>{(farmer.payments || []).map((p: any) => (
                  <tr key={p.order_id} className="border-t border-[#F1EDE1]"><td className="font-mono">{p.order_id}</td><td>{inr(p.amount_minor)}</td><td>{p.status}</td><td>{p.kind || '—'}</td><td>{p.environment === 'production' ? 'Real' : 'Test'}</td></tr>))}</tbody></table></div>
              {isSuperAdmin ? (
                <div className="border-t border-[#E5DFD3] pt-3 space-y-2">
                  <div className="text-xs font-bold uppercase text-[#1B4332]">Manual adjustment (Super Admin, audited)</div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select className={input} value={adj.action} onChange={(e) => setAdj({ ...adj, action: e.target.value })}>
                      <option value="extend_days">Extend plan (days)</option><option value="add_credits">Give back credits</option></select>
                    <input className={input} type="number" min={1} max={365} value={adj.amount} onChange={(e) => setAdj({ ...adj, amount: Number(e.target.value) })} />
                    {adj.action === 'add_credits' && (
                      <select className={input} value={adj.feature} onChange={(e) => setAdj({ ...adj, feature: e.target.value })}>
                        <option value="diagnose_leaf">Diagnoses</option><option value="kisan_chat">AgroGPT</option></select>)}
                  </div>
                  <input className={input} placeholder="Reason (required, at least 8 characters)" value={adj.reason} onChange={(e) => setAdj({ ...adj, reason: e.target.value })} />
                  <button className={btnPrimary} disabled={busy || adj.reason.trim().length < 8} onClick={adjust}>Save adjustment</button>
                </div>
              ) : <div className="text-xs text-[#6B7280]">Manual adjustments are for the Super Admin only.</div>}
            </div>
          )}
        </div>
      )}

      {tab === 'refunds' && (
        <div className="space-y-4">
          <div className={`${card} space-y-2`}>
            <div className="text-xs font-bold uppercase text-[#1B4332]">Request a refund (the Super Admin approves)</div>
            <input className={input} placeholder="Payment order id" value={reqOrder} onChange={(e) => setReqOrder(e.target.value)} />
            <input className={input} placeholder="Reason (at least 8 characters)" value={reqReason} onChange={(e) => setReqReason(e.target.value)} />
            <button className={btnPrimary} disabled={busy || !reqOrder.trim() || reqReason.trim().length < 8} onClick={requestRefund}>Send request</button>
          </div>
          <div className="space-y-3">
            {refunds.map((r) => (
              <div key={r.id} className={card}>
                <div className="flex justify-between gap-2 flex-wrap text-sm"><span className="font-mono text-xs">{r.order_id}</span><b>{inr(r.amount_minor)} · {r.status}</b></div>
                <div className="text-sm text-[#374151] mt-1">Reason: {r.reason}</div>
                {r.environment === 'sandbox' && <div className="text-xs text-amber-700">Test payment</div>}
                {r.status === 'pending' && r.blockers?.length > 0 && (
                  <div className="text-xs text-red-700 mt-1">Refund rule: {r.blockers.join(', ')}. Only a written override reason allows it.</div>)}
                {r.status === 'pending' && isSuperAdmin && (
                  <div className="mt-2 space-y-2">
                    <input className={input} placeholder="Override reason (only if the rule blocks it) or rejection note" value={override[r.id] || ''}
                      onChange={(e) => setOverride({ ...override, [r.id]: e.target.value })} />
                    <div className="flex gap-2"><button className={btnPrimary} disabled={busy} onClick={() => decide(r.id, true)}>Approve and refund</button>
                      <button className={btn} disabled={busy} onClick={() => decide(r.id, false)}>Reject</button></div>
                  </div>)}
              </div>))}
            {refunds.length === 0 && <div className="text-sm text-[#6B7280]">No refund requests.</div>}
          </div>
        </div>
      )}
    </div>
  );
};
