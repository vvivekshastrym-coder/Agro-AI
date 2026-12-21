import React, { useEffect, useState } from 'react';
import { adminFetch } from '../lib/api';

async function apiJson<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await adminFetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const e = await res.json();
      msg = e.detail || e.message || msg;
    } catch {}
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const LogisticsMapsAdmin: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [dailyBudget, setDailyBudget] = useState(250);
  const [monthlyBudget, setMonthlyBudget] = useState(5000);
  const [hardStop, setHardStop] = useState(false);

  const load = async () => {
    try {
      const d = await apiJson('/api/admin/logistics-maps/overview');
      setData(d);
      if (d.budget) {
        setDailyBudget(d.budget.daily_budget_inr);
        setMonthlyBudget(d.budget.monthly_budget_inr);
        setHardStop(Boolean(d.budget.hard_stop_active));
      }
    } catch (e: any) {
      setMsg(e.message || 'Failed to load');
    }
  };

  useEffect(() => {
    load();
  }, []);

  const updateFeature = async (featureKey: string, patch: Record<string, any>) => {
    setMsg(null);
    await apiJson(`/api/admin/logistics-maps/features/${featureKey}`, {
      method: 'POST',
      body: JSON.stringify(patch),
    });
    setMsg(`Updated ${featureKey}`);
    load();
  };

  // Every change asks first and names the old and the new value. One click never moves Web to "full" silently.
  const change = async (f: any, field: string, value: any, label: string, oldLabel: string, newLabel: string) => {
    if (oldLabel === newLabel) return;
    if (!window.confirm(`${f.feature_key}: change ${label} from "${oldLabel}" to "${newLabel}"?\nThis is recorded in the audit log.`)) {
      load();
      return;
    }
    try {
      await updateFeature(f.feature_key, { [field]: value });
    } catch (e: any) {
      setMsg(e.message || 'Change failed');
      load();
    }
  };

  const saveBudget = async () => {
    setMsg(null);
    await apiJson('/api/admin/logistics-maps/budget', {
      method: 'POST',
      body: JSON.stringify({
        daily_budget_inr: dailyBudget,
        monthly_budget_inr: monthlyBudget,
        hard_stop_active: hardStop,
      }),
    });
    setMsg('Map budget settings saved.');
    load();
  };

  const unblock = async (id: string) => {
    await apiJson(`/api/admin/logistics-maps/unblock/${id}`, { method: 'POST' });
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-[#1B4332]">Logistics Maps, App Access &amp; API Security</h1>
        <p className="text-sm text-gray-600">Super Admin controls for Google Maps budget caps, per-feature Web/App modes, and abuse blocks.</p>
      </div>

      {msg && <div className="p-3 rounded-lg bg-emerald-50 text-emerald-800 text-sm font-medium">{msg}</div>}

      {/* Feature Flags */}
      <div className="bg-white p-5 rounded-xl border border-gray-200 space-y-3">
        <h2 className="font-bold text-[#1B4332]">Per-Feature Web &amp; App Modes</h2>
        <div className="space-y-2">
          {(data?.features || []).map((f: any) => (
            <div key={f.feature_key} className="flex flex-wrap items-center justify-between gap-2 border rounded-lg p-3 text-sm">
              <div>
                <div className="font-bold">{f.feature_key}</div>
                <div className="text-xs text-gray-500">
                  Global: {f.enabled_globally ? 'ON' : 'OFF'} · Web: {f.web_mode} · App: {f.app_mode} · Play Verified: {f.play_listing_verified ? 'Yes' : 'No'}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-xs font-semibold">
                  Global{' '}
                  <select
                    value={f.enabled_globally ? 'on' : 'off'}
                    onChange={(e) => change(f, 'enabled_globally', e.target.value === 'on', 'Global', f.enabled_globally ? 'ON' : 'OFF', e.target.value.toUpperCase())}
                    className="border rounded px-1.5 py-1 text-xs"
                  >
                    <option value="off">OFF</option>
                    <option value="on">ON</option>
                  </select>
                </label>
                <label className="text-xs font-semibold">
                  Web{' '}
                  <select
                    value={f.web_mode}
                    onChange={(e) => change(f, 'web_mode', e.target.value, 'Web mode', f.web_mode, e.target.value)}
                    className="border rounded px-1.5 py-1 text-xs"
                  >
                    <option value="off">off</option>
                    <option value="preview_app_required">preview_app_required</option>
                    <option value="full">full</option>
                  </select>
                </label>
                <label className="text-xs font-semibold">
                  App{' '}
                  <select
                    value={f.app_mode}
                    onChange={(e) => change(f, 'app_mode', e.target.value, 'App mode', f.app_mode, e.target.value)}
                    className="border rounded px-1.5 py-1 text-xs"
                  >
                    <option value="disabled">disabled</option>
                    <option value="full">full</option>
                  </select>
                </label>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Budget & Provider Health */}
      <div className="bg-white p-5 rounded-xl border border-gray-200 space-y-3">
        <h2 className="font-bold text-[#1B4332]">Google Maps Budget &amp; Provider Health</h2>
        <div className="text-xs text-gray-600">
          Daily Spent: ₹{data?.budget?.daily_spent_inr ?? 0} · Monthly Spent: ₹{data?.budget?.monthly_spent_inr ?? 0} · Last Request ID: {data?.budget?.last_provider_request_id || '—'} · Last Error: {data?.budget?.last_provider_error || 'None'}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-semibold mb-1">Daily Budget (₹)</label>
            <input type="number" value={dailyBudget} onChange={(e) => setDailyBudget(Number(e.target.value))} className="w-full border rounded px-2.5 py-1.5 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold mb-1">Monthly Budget (₹)</label>
            <input type="number" value={monthlyBudget} onChange={(e) => setMonthlyBudget(Number(e.target.value))} className="w-full border rounded px-2.5 py-1.5 text-sm" />
          </div>
          <label className="flex items-center gap-2 text-sm font-medium mt-5">
            <input type="checkbox" checked={hardStop} onChange={(e) => setHardStop(e.target.checked)} />
            Hard Stop Active
          </label>
        </div>
        <button onClick={saveBudget} className="px-4 py-2 bg-[#2D6A4F] text-white rounded-lg text-sm font-semibold">
          Save Budget Cap
        </button>
      </div>

      {/* Rate-Limit Violations & Abuse Blocks */}
      <div className="bg-white p-5 rounded-xl border border-gray-200 space-y-3">
        <h2 className="font-bold text-[#1B4332]">Active Abuse Blocks ({data?.blocks?.length || 0}) &amp; Recent Violations ({data?.violations?.length || 0})</h2>
        {(data?.blocks || []).map((b: any) => (
          <div key={b.id} className="flex justify-between items-center border rounded p-2.5 text-xs">
            <span><strong>{b.subject_key}</strong> ({b.subject_type}) — {b.reason}</span>
            <button onClick={() => unblock(b.id)} className="px-2 py-1 bg-amber-600 text-white rounded font-semibold">Unblock</button>
          </div>
        ))}
      </div>
    </div>
  );
};
