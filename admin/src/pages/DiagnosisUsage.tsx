import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Clock3, RefreshCw, Save, Users } from 'lucide-react';
import { adminFetch } from '../lib/api';

type UsageData = {
  plan: string; timezone: string; current_date_ist: string; daily_limit: number;
  totals: { requests: number; successful: number; failed: number };
  today: {
    requests: number; successful: number; failed: number; daily_active_users: number;
    remaining_daily_usage: number; provider_failures: number; average_processing_ms: number | null;
    users_reached_limit: Array<{ user_id: string; email?: string; full_name?: string; used: number; remaining: number }>;
  };
  recent_requests: Array<{ request_id: string; user_id: string; email?: string; state: string; error_category?: string; provider?: string; processing_ms?: number; date_ist: string; created_at?: string; report_id?: string }>;
  quota_history: Array<{ action: string; actor_id?: string; created_at?: string; details: { old_limit?: number; new_limit?: number } }>;
};

const card = 'rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-sm';
const label = 'text-xs font-semibold uppercase tracking-wide text-[#6B7280]';

export const DiagnosisUsage: React.FC = () => {
  const [data, setData] = useState<UsageData | null>(null);
  const [limit, setLimit] = useState('10');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [userLookup, setUserLookup] = useState('');
  const [userData, setUserData] = useState<any>(null);

  const load = async () => {
    setBusy(true);
    try {
      const res = await adminFetch('/api/admin/diagnosis-usage');
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail?.error?.message || 'Unable to load diagnosis usage.');
      setData(body);
      setLimit(String(body.daily_limit));
    } catch (error: any) { setNotice(error.message || 'Unable to load usage.'); }
    finally { setBusy(false); }
  };

  useEffect(() => { void load(); }, []);

  const saveLimit = async () => {
    const value = Number(limit);
    if (!Number.isInteger(value) || value < 1 || value > 1000) { setNotice('Enter a whole number from 1 to 1000.'); return; }
    setBusy(true); setNotice('');
    try {
      const res = await adminFetch('/api/admin/diagnosis-usage/daily-limit', { method: 'PUT', body: JSON.stringify({ daily_limit: value }) });
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail?.error?.message || 'Unable to save the limit.');
      setNotice('Free plan daily limit saved and audit logged.');
      await load();
    } catch (error: any) { setNotice(error.message || 'Unable to save the limit.'); }
    finally { setBusy(false); }
  };

  const lookupUser = async () => {
    if (!userLookup.trim()) return;
    setBusy(true); setNotice(''); setUserData(null);
    try {
      const res = await adminFetch(`/api/admin/diagnosis-usage/users/${encodeURIComponent(userLookup.trim())}`);
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail?.error?.message || 'Unable to load this user.');
      setUserData(body);
    } catch (error: any) { setNotice(error.message || 'Unable to load user usage.'); }
    finally { setBusy(false); }
  };

  const stats = data?.today;
  const metrics = [
    ['All requests', data?.totals.requests ?? 0, Activity],
    ['Successful', data?.totals.successful ?? 0, CheckCircle2],
    ['Failed', data?.totals.failed ?? 0, AlertTriangle],
    ['Daily active users', stats?.daily_active_users ?? 0, Users],
    ['Remaining daily usage', stats?.remaining_daily_usage ?? 0, RefreshCw],
    ['Provider failures today', stats?.provider_failures ?? 0, AlertTriangle],
    ['Average processing', stats?.average_processing_ms == null ? '—' : `${stats.average_processing_ms} ms`, Clock3],
    ['Reached daily limit', stats?.users_reached_limit.length ?? 0, Users],
  ] as const;

  return <main className="h-full overflow-y-auto p-5 md:p-8">
    <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div><p className={label}>Free plan · Asia/Kolkata</p><h1 className="mt-1 text-2xl font-bold text-[#081C15]">Diagnosis Usage</h1><p className="mt-1 text-sm text-[#6B7280]">Daily successful diagnoses, request health, and quota audit history.</p></div>
      <button onClick={() => void load()} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm" disabled={busy}><RefreshCw size={15} /> Refresh</button>
    </header>

    {notice && <p role="status" className="mb-4 rounded-lg bg-[#ECFDF3] p-3 text-sm text-[#166534]">{notice}</p>}

    <section className={`${card} mb-5 flex flex-wrap items-end justify-between gap-4`}>
      <div><p className={label}>Free-tier daily limit</p><p className="mt-1 text-sm text-[#4B5563]">Successful diagnoses per authenticated user per IST day</p></div>
      <div className="flex items-center gap-2"><input aria-label="Free daily diagnosis limit" className="w-24 rounded-lg border px-3 py-2" type="number" min="1" max="1000" value={limit} onChange={(e) => setLimit(e.target.value)} /><button onClick={() => void saveLimit()} disabled={busy} className="inline-flex items-center gap-2 rounded-lg bg-[#1B4332] px-4 py-2 text-sm font-semibold text-white"><Save size={15} /> Save limit</button></div>
    </section>

    <div className="mb-3 text-xs text-[#6B7280]">Today: {data?.current_date_ist || '—'} · reset at midnight IST</div>
    <section className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{metrics.map(([title, value, Icon]) => <article key={title} className={card}><div className="flex items-center justify-between"><span className={label}>{title}</span><Icon size={17} className="text-[#2D6A4F]" /></div><p className="mt-3 text-2xl font-bold text-[#081C15]">{value}</p></article>)}</section>

    <section className={`${card} mb-6`}><h2 className="mb-3 font-semibold text-[#081C15]">Users who reached today’s limit</h2>{stats?.users_reached_limit.length ? <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b text-xs text-[#6B7280]"><th className="py-2">User</th><th>Used</th><th>Remaining</th><th>User ID</th></tr></thead><tbody>{stats.users_reached_limit.map((u) => <tr className="border-b last:border-0" key={u.user_id}><td className="py-2">{u.full_name || u.email || 'Farmer'}</td><td>{u.used}</td><td>{u.remaining}</td><td className="font-mono text-xs">{u.user_id}</td></tr>)}</tbody></table></div> : <p className="text-sm text-[#6B7280]">No users have reached the limit today.</p>}</section>

    <section className={`${card} mb-6`}><h2 className="mb-3 font-semibold text-[#081C15]">Individual usage and quota history</h2><div className="flex gap-2"><input aria-label="Farmer user ID or email" value={userLookup} onChange={(e) => setUserLookup(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && void lookupUser()} placeholder="User ID or email" className="min-w-0 flex-1 rounded-lg border px-3 py-2 text-sm" /><button onClick={() => void lookupUser()} disabled={busy} className="rounded-lg bg-[#1B4332] px-4 py-2 text-sm font-semibold text-white">View usage</button></div>
      {userData && <div className="mt-4"><p className="font-medium">{userData.user.full_name || userData.user.email} · {userData.used_today}/{userData.daily_limit} today · {userData.remaining_today} remaining</p><div className="mt-3 grid gap-4 md:grid-cols-2"><div><h3 className="mb-2 text-sm font-semibold">Daily history</h3><ul className="space-y-1 text-sm">{userData.quota_history.map((h: any) => <li key={h.date_ist}>{h.date_ist}: {h.successful}/{userData.daily_limit} used</li>)}</ul></div><div><h3 className="mb-2 text-sm font-semibold">Recent requests</h3><ul className="space-y-1 text-sm">{userData.requests.slice(0, 20).map((r: any) => <li key={r.request_id}>{r.date_ist} · {r.state} · {r.error_category || r.report_id || '—'}</li>)}</ul></div></div></div>}
    </section>

    <section className={`${card} mb-6`}><h2 className="mb-3 font-semibold text-[#081C15]">Recent diagnosis requests</h2><div className="overflow-x-auto"><table className="w-full min-w-[850px] text-left text-sm"><thead><tr className="border-b text-xs text-[#6B7280]"><th className="py-2">Date IST</th><th>User</th><th>Status</th><th>Failure category</th><th>Provider</th><th>Duration</th><th>Report</th></tr></thead><tbody>{data?.recent_requests.map((row) => <tr className="border-b last:border-0" key={row.request_id}><td className="py-2">{row.date_ist}</td><td>{row.email || row.user_id}</td><td>{row.state}</td><td>{row.error_category || '—'}</td><td>{row.provider || '—'}</td><td>{row.processing_ms == null ? '—' : `${row.processing_ms} ms`}</td><td>{row.report_id || '—'}</td></tr>)}</tbody></table></div>{!data?.recent_requests.length && <p className="text-sm text-[#6B7280]">No diagnosis requests logged yet.</p>}</section>

    <section className={card}><h2 className="mb-3 font-semibold text-[#081C15]">Free limit change history</h2>{data?.quota_history.length ? <ul className="space-y-2 text-sm">{data.quota_history.map((item, index) => <li className="border-b pb-2 last:border-0" key={`${item.created_at}-${index}`}>{item.created_at || '—'} · {item.details.old_limit ?? '—'} → {item.details.new_limit ?? '—'} diagnoses/day · {item.actor_id || 'admin'}</li>)}</ul> : <p className="text-sm text-[#6B7280]">No limit changes recorded.</p>}</section>
  </main>;
};
