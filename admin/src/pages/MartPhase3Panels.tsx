import React, { useEffect, useState } from 'react';
import { adminFetch } from '../lib/api';
import { useAdminAuth } from '../context/AdminAuthContext';

type Json = Record<string, any>;
const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const btn = 'inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50';
const rupees = (p?: number | null) => (p == null ? '—' : `₹${(p / 100).toLocaleString('en-IN', { minimumFractionDigits: p % 100 ? 2 : 0 })}`);

async function callP3(url: string, method = 'GET', body?: unknown): Promise<Json> {
  const res = await adminFetch(`/api/admin/mart/v1${url}`, {
    method,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || (typeof data?.detail === 'string' ? data.detail : '') || `Request failed (${res.status})`);
  return data;
}

export const SettlementsPanel: React.FC<{ run: (fn: () => Promise<void>) => void }> = ({ run }) => {
  const { isSuperAdmin } = useAdminAuth();
  const [rows, setRows] = useState<Json[]>([]);
  const [status, setStatus] = useState('');
  const load = () => run(async () => {
    const q = status ? `?status=${encodeURIComponent(status)}` : '';
    const d = await callP3(`/settlements${q}`);
    setRows(d.settlements || []);
  });
  useEffect(() => { load(); }, [status]);

  const decide = (id: string, action: 'approve' | 'release' | 'hold') => {
    let reason: string | undefined;
    let payout_reference: string | undefined;
    if (action === 'hold') {
      reason = prompt('Reason for holding settlement:') || '';
      if (!reason.trim()) return;
    } else if (action === 'release') {
      payout_reference = prompt('Online orders are split by Cashfree, which pays the seller directly. Do NOT also send a bank transfer.\nEnter the Cashfree transfer / UTR reference:') || '';
      if (!payout_reference.trim()) return;
    }
    run(async () => {
      await callP3(`/settlements/${id}/decision`, 'POST', { action, reason, payout_reference });
      load();
    });
  };

  return (
    <div className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div>
          <h3 className="font-semibold">Seller Settlement Ledger</h3>
          <p className="text-xs text-[#6B7280]">No auto-payouts: every eligible settlement requires explicit Admin approval before release.</p>
        </div>
        <select value={status} onChange={e => setStatus(e.target.value)} className="rounded-lg border px-3 py-1.5 text-xs">
          <option value="">All statuses</option>
          <option value="eligible">Eligible</option>
          <option value="approved">Approved</option>
          <option value="released">Released</option>
          <option value="held">Held</option>
          <option value="disputed">Disputed</option>
        </select>
      </div>
      {rows.length === 0 ? <p className="text-sm text-[#6B7280]">No settlement entries yet.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b text-left text-xs text-[#6B7280]"><th className="py-2">Settlement #</th><th>Seller</th><th>Order #</th><th>Gross</th><th>Commission</th><th>Net Payout</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
              {rows.map(s => (
                <tr key={s.id} className="border-b last:border-0">
                  <td className="py-2 font-mono text-xs">{s.settlement_number}</td>
                  <td>{s.seller_name || s.seller_code}</td>
                  <td className="font-mono text-xs">{s.order_number}</td>
                  <td>{rupees(s.gross_paise)}</td>
                  <td>{rupees(s.commission_paise)}</td>
                  <td className="font-semibold">{rupees(s.net_payout_paise)}</td>
                  <td><span className="rounded-full bg-[#F3F4F6] px-2 py-0.5 text-xs font-semibold">{s.status}</span></td>
                  <td className="space-x-1">
                    {isSuperAdmin && s.status === 'eligible' && <button onClick={() => decide(s.id, 'approve')} className={`${btn} bg-[#1F4D2B] text-white`}>Approve</button>}
                    {isSuperAdmin && s.status === 'approved' && <button onClick={() => decide(s.id, 'release')} className={`${btn} bg-emerald-700 text-white`}>Release</button>}
                    {['eligible', 'approved'].includes(s.status) && <button onClick={() => decide(s.id, 'hold')} className={`${btn} bg-amber-600 text-white`}>Hold</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export const DisputesPanel: React.FC<{ run: (fn: () => Promise<void>) => void }> = ({ run }) => {
  const [rows, setRows] = useState<Json[]>([]);
  const load = () => run(async () => {
    const d = await callP3('/disputes');
    setRows(d.disputes || []);
  });
  useEffect(() => { load(); }, []);

  const resolve = (id: string, decision: 'resolved_refund' | 'resolved_rejected') => {
    const notes = prompt(`Resolution notes for ${decision}:`) || '';
    if (!notes.trim()) return;
    let approved_refund_paise: number | undefined;
    if (decision === 'resolved_refund') {
      const amt = prompt('Refund amount in ₹ (leave blank for full claimed amount):');
      if (amt && !isNaN(Number(amt))) approved_refund_paise = Math.round(Number(amt) * 100);
    }
    run(async () => {
      await callP3(`/disputes/${id}/resolve`, 'POST', { decision, notes, approved_refund_paise });
      load();
    });
  };

  return (
    <div className={card}>
      <h3 className="font-semibold mb-3">Disputes &amp; Refund Escalations</h3>
      {rows.length === 0 ? <p className="text-sm text-[#6B7280]">No disputes opened yet.</p> : (
        <div className="space-y-3">
          {rows.map(d => (
            <div key={d.id} className="rounded-xl border p-3 text-sm space-y-1">
              <div className="flex justify-between font-semibold">
                <span>{d.dispute_number} · Order {d.order_number} · {d.category}</span>
                <span className="text-xs uppercase">{d.status}</span>
              </div>
              <p className="text-xs text-[#4B5563]">{d.description}</p>
              <p className="text-xs">Claimed: <strong>{rupees(d.claimed_amount_paise)}</strong> {d.seller_response ? `· Seller response: "${d.seller_response}"` : ''}</p>
              {!['resolved_refund', 'resolved_rejected', 'closed'].includes(d.status) && (
                <div className="flex gap-2 pt-1">
                  <button onClick={() => resolve(d.id, 'resolved_refund')} className={`${btn} bg-emerald-700 text-white`}>Approve Refund</button>
                  <button onClick={() => resolve(d.id, 'resolved_rejected')} className={`${btn} bg-red-600 text-white`}>Reject Claim</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const DeliveriesLogisticsPanel: React.FC<{ run: (fn: () => Promise<void>) => void }> = ({ run }) => {
  const [rows, setRows] = useState<Json[]>([]);
  useEffect(() => {
    run(async () => {
      const d = await callP3('/deliveries');
      setRows(d.deliveries || []);
    });
  }, []);
  return (
    <div className={card}>
      <h3 className="font-semibold mb-3">Deliveries &amp; Vehicle Suitability</h3>
      {rows.length === 0 ? <p className="text-sm text-[#6B7280]">No delivery records yet.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b text-left text-xs text-[#6B7280]"><th className="py-2">Order ID</th><th>Mode</th><th>Weight</th><th>Recommended Vehicle</th><th>Assigned</th><th>PoD</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map(r => (
                <tr key={r.id} className="border-b last:border-0">
                  <td className="py-2 font-mono text-xs">{r.order_id?.slice(0, 8)}…</td>
                  <td>{r.fulfilment_mode}</td>
                  <td>{r.total_weight_kg ? `${r.total_weight_kg} kg` : '—'}</td>
                  <td>{r.recommended_vehicle_type || '—'}</td>
                  <td>{r.assigned_vehicle_type || r.courier || '—'}</td>
                  <td>{r.pod_recipient_name ? `✓ ${r.pod_recipient_name}` : '—'}</td>
                  <td>{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export const AnalyticsPanel: React.FC<{ run: (fn: () => Promise<void>) => void }> = ({ run }) => {
  const [data, setData] = useState<Json | null>(null);
  useEffect(() => {
    run(async () => {
      const d = await callP3('/analytics');
      setData(d);
    });
  }, []);
  if (!data) return <div className={card}><p className="text-sm text-[#6B7280]">Loading real-order analytics…</p></div>;
  const f = data.financials_paise || {};
  const o = data.orders || {};
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
      <div className={card}><div className="text-xs text-[#6B7280]">Real Orders</div><div className="text-2xl font-bold text-[#1F4D2B]">{o.total ?? 0}</div><div className="text-xs text-[#6B7280]">Delivered: {o.delivered ?? 0}</div></div>
      <div className={card}><div className="text-xs text-[#6B7280]">Total GMV</div><div className="text-2xl font-bold text-[#1F4D2B]">{rupees(f.gmv)}</div></div>
      <div className={card}><div className="text-xs text-[#6B7280]">Platform Commission</div><div className="text-2xl font-bold text-[#1F4D2B]">{rupees(f.platform_commission)}</div></div>
      <div className={card}><div className="text-xs text-[#6B7280]">Settlements Released</div><div className="text-2xl font-bold text-emerald-700">{rupees(f.settlements_released)}</div><div className="text-xs text-[#6B7280]">Eligible: {rupees(f.settlements_eligible)}</div></div>
    </div>
  );
};
