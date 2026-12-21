import React, { useEffect, useState } from 'react';
import { AlertTriangle, Check, RefreshCw, RotateCcw, ShieldCheck, UserPlus, X } from 'lucide-react';
import { adminFetch } from '../lib/api';
import { useAdminAuth } from '../context/AdminAuthContext';

type Change = {
  id: string; change_type: string; label: string; summary: string; payload: Record<string, any>;
  before: any; current?: any; reason: string; status: string; proposed_level: string; proposed_by: string;
  review_reason?: string; effective_at?: string; applied_at?: string; created_at?: string; error?: string;
};
type Alert = { id: string; kind: string; severity: string; message: string; created_at?: string };

const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50';
const input = 'rounded-lg border border-[#E7E5E4] px-3 py-1.5 text-sm';

const LIMIT_LABELS: Record<string, string> = {
  diagnosis_daily_free: 'Free diagnoses per day',
  agrogpt_daily_messages: 'Agro GPT messages per day',
  agrogpt_hourly_messages: 'Agro GPT messages per hour',
  agrogpt_max_message_chars: 'Agro GPT max message length (characters)',
  guest_ip_hourly_messages: 'Guest messages per hour per network',
  est_cost_agrogpt_message_paise: 'Estimated cost per Agro GPT answer (paise)',
  est_cost_diagnosis_paise: 'Estimated cost per diagnosis (paise)',
  daily_budget_inr: 'Daily AI budget (Rs, 0 = off)',
  monthly_budget_inr: 'Monthly AI budget (Rs, 0 = off)',
  budget_alert_percent: 'Alert me at (% of budget)',
};

const errText = async (res: Response, fallback: string) => {
  const body = await res.json().catch(() => ({}));
  return body?.detail?.error?.message || fallback;
};

const show = (v: any) => (v === undefined || v === null ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v));

/** Before/after for each field the change touches. */
const Diff: React.FC<{ change: Change }> = ({ change }) => {
  const base = change.status === 'pending' || change.status === 'approved' ? change.current : change.before;
  const keys = Object.keys(change.payload || {});
  const isMap = base && typeof base === 'object' && !Array.isArray(base);
  return (
    <table className="mt-2 w-full text-xs">
      <thead><tr className="text-left text-[#6B7280]"><th className="py-1 pr-3">Field</th><th className="py-1 pr-3">Now</th><th className="py-1">Proposed</th></tr></thead>
      <tbody>
        {keys.map((k) => {
          const now = isMap ? base[k] : undefined;
          const next = change.payload[k];
          const changed = JSON.stringify(now) !== JSON.stringify(next);
          return (
            <tr key={k} className="border-t border-[#F3F4F6]">
              <td className="py-1 pr-3 font-medium">{LIMIT_LABELS[k] || k}</td>
              <td className="py-1 pr-3 text-[#6B7280]">{show(now)}</td>
              <td className={`py-1 ${changed ? 'font-semibold text-[#1B4332]' : ''}`}>{show(next)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
};

export const Governance: React.FC = () => {
  const { isSuperAdmin, profile } = useAdminAuth();
  const [tab, setTab] = useState<'queue' | 'limits' | 'roles' | 'accounts'>('queue');
  const [changes, setChanges] = useState<Change[]>([]);
  const [status, setStatus] = useState('pending');
  const [totp, setTotp] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [limits, setLimits] = useState<Record<string, number> | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [spend, setSpend] = useState<any>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [effectiveAt, setEffectiveAt] = useState('');
  const [reason, setReason] = useState('');
  const [roles, setRoles] = useState<any>(null);
  const [roleSel, setRoleSel] = useState('staff');
  const [roleDraft, setRoleDraft] = useState<Record<string, string[]>>({});
  const [invite, setInvite] = useState({ email: '', full_name: '', requested_role: 'staff', state: '', district: '' });
  const [offboardId, setOffboardId] = useState('');

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setNotice('');
    try { await fn(); } catch (e: any) { setNotice(e.message || 'Something went wrong.'); } finally { setBusy(false); }
  };

  const loadQueue = () => run(async () => {
    const res = await adminFetch(`/api/admin/governance/changes${status ? `?status=${status}` : ''}`);
    if (!res.ok) throw new Error(await errText(res, 'Could not load changes.'));
    setChanges((await res.json()).changes);
  });

  const loadLimits = () => run(async () => {
    const res = await adminFetch('/api/admin/governance/ai-limits');
    if (!res.ok) throw new Error(await errText(res, 'Could not load AI limits.'));
    const body = await res.json();
    setLimits(body.limits); setSpend(body.spend);
    setDraft(Object.fromEntries(Object.entries(body.limits).map(([k, v]) => [k, String(v)])));
    const a = await adminFetch('/api/admin/governance/alerts');
    if (a.ok) setAlerts((await a.json()).alerts);
  });

  const loadRoles = () => run(async () => {
    const res = await adminFetch('/api/admin/governance/role-permissions');
    if (!res.ok) throw new Error(await errText(res, 'Could not load role permissions.'));
    const body = await res.json();
    setRoles(body);
    setRoleDraft(body.roles[roleSel]?.effective || {});
  });

  useEffect(() => {
    if (tab === 'queue') void loadQueue();
    if (tab === 'limits') void loadLimits();
    if (tab === 'roles') void loadRoles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, status]);

  useEffect(() => { if (roles) setRoleDraft(roles.roles[roleSel]?.effective || {}); }, [roleSel, roles]);

  const act = (id: string, action: 'approve' | 'reject' | 'cancel' | 'rollback') => run(async () => {
    let body: any = {};
    if (action === 'reject' || action === 'rollback') {
      const why = prompt(action === 'reject' ? 'Reason for rejecting (sent to the proposer):' : 'Reason for rolling back:');
      if (!why || why.trim().length < 5) throw new Error('Give a reason of at least 5 characters.');
      body.reason = why.trim();
    }
    if (action === 'approve' || action === 'rollback') body.totp_code = totp || undefined;
    const res = await adminFetch(`/api/admin/governance/changes/${id}/${action}`, { method: 'POST', body: JSON.stringify(body) });
    if (!res.ok) throw new Error(await errText(res, `Could not ${action}.`));
    setTotp('');
    setNotice(`Done: ${action}.`);
    const r = await adminFetch(`/api/admin/governance/changes${status ? `?status=${status}` : ''}`);
    if (r.ok) setChanges((await r.json()).changes);
  });

  const propose = (change_type: string, payload: Record<string, any>) => run(async () => {
    if (reason.trim().length < 5) throw new Error('Give a reason of at least 5 characters.');
    const res = await adminFetch('/api/admin/governance/changes', {
      method: 'POST',
      body: JSON.stringify({ change_type, payload, reason: reason.trim(), effective_at: effectiveAt ? new Date(effectiveAt).toISOString() : undefined }),
    });
    if (!res.ok) throw new Error(await errText(res, 'Could not submit the change.'));
    const c = await res.json();
    setReason(''); setEffectiveAt('');
    setNotice(c.status === 'applied' ? 'Saved and applied (Super Admin change). It can be rolled back from Approvals.'
      : c.status === 'approved' ? 'Saved. It will apply on the date you chose.' : 'Sent to the Super Admin for approval. Nothing changes until then.');
  });

  const proposeLimits = () => {
    if (!limits) return;
    const changed: Record<string, number> = {};
    for (const [k, v] of Object.entries(draft)) {
      const n = Number(v);
      if (!Number.isInteger(n)) { setNotice(`${LIMIT_LABELS[k] || k}: enter a whole number.`); return; }
      if (n !== limits[k]) changed[k] = n;
    }
    if (!Object.keys(changed).length) { setNotice('Nothing changed.'); return; }
    void propose('ai_limits', changed);
  };

  const ackAlert = (id: string) => run(async () => {
    const res = await adminFetch(`/api/admin/governance/alerts/${id}/ack`, { method: 'POST', body: '{}' });
    if (!res.ok) throw new Error(await errText(res, 'Could not acknowledge.'));
    setAlerts((a) => a.filter((x) => x.id !== id));
  });

  const sendInvite = () => run(async () => {
    const regions = invite.state || invite.district ? [{ state: invite.state, district: invite.district }] : [];
    const res = await adminFetch('/api/admin/governance/admin-invites', {
      method: 'POST',
      body: JSON.stringify({ email: invite.email, full_name: invite.full_name, requested_role: invite.requested_role, regions }),
    });
    if (!res.ok) throw new Error(await errText(res, 'Could not send the invitation.'));
    setNotice((await res.json()).message);
    setInvite({ email: '', full_name: '', requested_role: 'staff', state: '', district: '' });
  });

  const offboard = () => run(async () => {
    const why = prompt('Reason for offboarding (recorded in the audit log):');
    if (!why || why.trim().length < 5) throw new Error('Give a reason of at least 5 characters.');
    const res = await adminFetch(`/api/admin/governance/admins/${encodeURIComponent(offboardId.trim())}/offboard`, {
      method: 'POST', body: JSON.stringify({ reason: why.trim(), totp_code: totp || undefined }),
    });
    if (!res.ok) throw new Error(await errText(res, 'Could not offboard.'));
    setNotice('Account disabled and every session ended.');
    setOffboardId(''); setTotp('');
  });

  const reasonAndDate = (
    <div className="mt-4 grid gap-2 md:grid-cols-[1fr_220px]">
      <input className={input} placeholder="Reason for this change (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
      <input className={input} type="datetime-local" title="Optional: date the change takes effect" value={effectiveAt} onChange={(e) => setEffectiveAt(e.target.value)} />
    </div>
  );

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-[#1B4332]">Approvals & Governance</h1>
          <p className="text-sm text-[#6B7280]">Every change is proposed, reviewed by the Super Admin, applied on its date, logged, and can be rolled back.</p>
        </div>
        <ShieldCheck className="text-[#2D6A4F]" />
      </div>

      <div className="flex flex-wrap gap-2">
        {([['queue', 'Approvals'], ['limits', 'AI limits & spend'], ['roles', 'Role permissions'], ['accounts', 'Admin accounts']] as const).map(([id, text]) => (
          <button key={id} onClick={() => setTab(id)} className={`${btn} ${tab === id ? 'bg-[#2D6A4F] text-white' : 'border border-[#E7E5E4] bg-white text-[#374151]'}`}>{text}</button>
        ))}
      </div>

      {isSuperAdmin && (
        <div className={`${card} flex flex-wrap items-center gap-3`}>
          <span className="text-xs text-[#6B7280]">Approvals, rollbacks and offboarding ask for a fresh authenticator code:</span>
          <input className={`${input} w-32`} inputMode="numeric" maxLength={6} placeholder="6-digit code" value={totp} onChange={(e) => setTotp(e.target.value.replace(/\D/g, ''))} />
        </div>
      )}

      {notice && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900">{notice}</div>}

      {tab === 'queue' && (
        <div className={card}>
          <div className="mb-3 flex items-center gap-2">
            <select className={input} value={status} onChange={(e) => setStatus(e.target.value)}>
              {['pending', 'approved', 'applied', 'rejected', 'cancelled', 'rolled_back', 'failed', ''].map((s) => <option key={s} value={s}>{s || 'all'}</option>)}
            </select>
            <button className={`${btn} border border-[#E7E5E4]`} onClick={() => void loadQueue()} disabled={busy}><RefreshCw size={13} /> Refresh</button>
          </div>
          {changes.length === 0 && <p className="text-sm text-[#6B7280]">No changes here.</p>}
          <div className="space-y-3">
            {changes.map((c) => (
              <div key={c.id} className="rounded-xl border border-[#E7E5E4] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold uppercase text-[#6B7280]">{c.label} · {c.status}</div>
                    <div className="font-semibold text-[#1F2937]">{c.summary}</div>
                    <div className="text-xs text-[#6B7280]">
                      By {c.proposed_level} · {c.created_at ? new Date(c.created_at).toLocaleString('en-IN') : ''}
                      {c.effective_at && ` · takes effect ${new Date(c.effective_at).toLocaleString('en-IN')}`}
                    </div>
                    <div className="mt-1 text-sm">Reason: {c.reason}</div>
                    {c.review_reason && <div className="text-xs text-[#6B7280]">Review note: {c.review_reason}</div>}
                    {c.error && <div className="text-xs text-red-700">Failed: {c.error}</div>}
                  </div>
                  <div className="flex gap-2">
                    {isSuperAdmin && c.status === 'pending' && <>
                      <button className={`${btn} bg-[#2D6A4F] text-white`} disabled={busy} onClick={() => void act(c.id, 'approve')}><Check size={13} /> Approve</button>
                      <button className={`${btn} border border-red-200 text-red-700`} disabled={busy} onClick={() => void act(c.id, 'reject')}><X size={13} /> Reject</button>
                    </>}
                    {isSuperAdmin && c.status === 'approved' && <button className={`${btn} border border-red-200 text-red-700`} disabled={busy} onClick={() => void act(c.id, 'reject')}><X size={13} /> Cancel schedule</button>}
                    {isSuperAdmin && c.status === 'applied' && <button className={`${btn} border border-[#E7E5E4]`} disabled={busy} onClick={() => void act(c.id, 'rollback')}><RotateCcw size={13} /> Roll back</button>}
                    {!isSuperAdmin && (c.proposed_by === profile?.user_id || c.proposed_by === profile?.id) && ['pending', 'approved'].includes(c.status) &&
                      <button className={`${btn} border border-[#E7E5E4]`} disabled={busy} onClick={() => void act(c.id, 'cancel')}>Withdraw</button>}
                  </div>
                </div>
                {c.change_type !== 'plan_publish' && <Diff change={c} />}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'limits' && limits && (
        <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
          <div className={card}>
            <h2 className="font-semibold text-[#1B4332]">AI limits</h2>
            <p className="text-xs text-[#6B7280]">Enforced by the server for the website and the app. Changes go through approval.</p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {Object.keys(LIMIT_LABELS).filter((k) => k in limits).map((k) => (
                <label key={k} className="text-xs text-[#374151]">
                  {LIMIT_LABELS[k]}
                  <input className={`${input} mt-1 w-full`} inputMode="numeric" value={draft[k] ?? ''} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
                </label>
              ))}
            </div>
            {reasonAndDate}
            <button className={`${btn} mt-3 bg-[#2D6A4F] text-white`} disabled={busy} onClick={proposeLimits}>
              {isSuperAdmin ? 'Save change' : 'Submit for approval'}
            </button>
          </div>
          <div className="space-y-5">
            <div className={card}>
              <h2 className="font-semibold text-[#1B4332]">Estimated spend</h2>
              {spend && <div className="mt-2 space-y-1 text-sm">
                <div>Today: Rs {(spend.spent_today_paise / 100).toFixed(2)} {spend.daily_budget_inr ? `of Rs ${spend.daily_budget_inr}` : '(no daily budget set)'}</div>
                <div>This month: Rs {(spend.spent_month_paise / 100).toFixed(2)} {spend.monthly_budget_inr ? `of Rs ${spend.monthly_budget_inr}` : '(no monthly budget set)'}</div>
                <p className="text-xs text-[#6B7280]">{spend.estimate_note}</p>
              </div>}
            </div>
            <div className={card}>
              <h2 className="font-semibold text-[#1B4332]">Owner alerts</h2>
              {alerts.length === 0 && <p className="mt-2 text-sm text-[#6B7280]">No open alerts.</p>}
              {alerts.map((a) => (
                <div key={a.id} className="mt-2 flex items-start justify-between gap-2 rounded-lg bg-amber-50 p-2 text-xs">
                  <span><AlertTriangle size={12} className="mr-1 inline" />{a.message}</span>
                  <button className={`${btn} border border-[#E7E5E4] bg-white`} onClick={() => void ackAlert(a.id)}>OK</button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === 'roles' && roles && (
        <div className={card}>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold text-[#1B4332]">Role permissions</h2>
            <select className={input} value={roleSel} onChange={(e) => setRoleSel(e.target.value)}>
              {Object.keys(roles.roles).map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
          <p className="text-xs text-[#6B7280]">{roles.note}</p>
          <div className="mt-3 overflow-x-auto">
            <table className="text-xs">
              <thead><tr><th className="pr-3 text-left">Module</th>{roles.actions.map((a: string) => <th key={a} className="px-1">{a}</th>)}</tr></thead>
              <tbody>
                {roles.modules.map((m: string) => (
                  <tr key={m} className="border-t border-[#F3F4F6]">
                    <td className="py-1 pr-3 font-medium">{m}</td>
                    {roles.actions.map((a: string) => {
                      const on = (roleDraft[m] || []).includes(a);
                      const locked = m === 'audit_logs' && a !== 'read';
                      return (
                        <td key={a} className="px-1 text-center">
                          <input type="checkbox" disabled={locked || !isSuperAdmin} checked={on}
                            onChange={() => setRoleDraft({ ...roleDraft, [m]: on ? (roleDraft[m] || []).filter((x) => x !== a) : [...(roleDraft[m] || []), a] })} />
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {isSuperAdmin && <>
            {reasonAndDate}
            <button className={`${btn} mt-3 bg-[#2D6A4F] text-white`} disabled={busy} onClick={() => {
              const before = roles.roles[roleSel]?.effective || {};
              const changed = Object.fromEntries(roles.modules
                .filter((m: string) => JSON.stringify([...(roleDraft[m] || [])].sort()) !== JSON.stringify([...(before[m] || [])].sort()))
                .map((m: string) => [m, roleDraft[m] || []]));
              if (!Object.keys(changed).length) { setNotice('Nothing changed.'); return; }
              void propose('role_permissions', { role: roleSel, permissions: changed });
            }}>Save permissions</button>
          </>}
        </div>
      )}

      {tab === 'accounts' && (
        <div className="grid gap-5 lg:grid-cols-2">
          <div className={card}>
            <h2 className="flex items-center gap-2 font-semibold text-[#1B4332]"><UserPlus size={16} /> Invite staff</h2>
            <p className="text-xs text-[#6B7280]">The account stays inactive until the Super Admin approves it in Access Requests, and it cannot act until two-factor sign-in is set up.</p>
            <div className="mt-3 grid gap-2">
              <input className={input} placeholder="Email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
              <input className={input} placeholder="Full name" value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })} />
              <select className={input} value={invite.requested_role} onChange={(e) => setInvite({ ...invite, requested_role: e.target.value })}>
                {['staff', 'support_agent', 'content_manager', 'listing_reviewer', 'seller_reviewer', 'analyst', 'payment_staff', 'plan_manager', 'payment_manager', 'supervisor'].map((r) => <option key={r}>{r}</option>)}
              </select>
              <div className="grid grid-cols-2 gap-2">
                <input className={input} placeholder="State (optional)" value={invite.state} onChange={(e) => setInvite({ ...invite, state: e.target.value })} />
                <input className={input} placeholder="District (optional)" value={invite.district} onChange={(e) => setInvite({ ...invite, district: e.target.value })} />
              </div>
              <button className={`${btn} bg-[#2D6A4F] text-white`} disabled={busy} onClick={() => void sendInvite()}>Send for approval</button>
            </div>
          </div>
          {isSuperAdmin && (
            <div className={card}>
              <h2 className="font-semibold text-red-800">Offboard an admin</h2>
              <p className="text-xs text-[#6B7280]">Disables the account and ends every session at once. Use the user ID from Users & Roles.</p>
              <input className={`${input} mt-3 w-full`} placeholder="Admin user ID" value={offboardId} onChange={(e) => setOffboardId(e.target.value)} />
              <button className={`${btn} mt-3 bg-red-700 text-white`} disabled={busy || !offboardId.trim()} onClick={() => void offboard()}>Offboard now</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
