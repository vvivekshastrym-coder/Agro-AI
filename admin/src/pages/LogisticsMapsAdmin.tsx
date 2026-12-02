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
              <div className="flex gap-2">
                <button
                  onClick={() => updateFeature(f.feature_key, { enabled_globally: !f.enabled_globally })}
                  className="px-2.5 py-1 rounded border text-xs font-semibold"
                >
                  Toggle Global
                </button>
                <button
                  onClick={() =>
                    updateFeature(f.feature_key, {
                      web_mode: f.web_mode === 'full' ? 'preview_app_required' : 'full',
                    })
                  }
                  className="px-2.5 py-1 rounded bg-[#2D6A4F] text-white text-xs font-semibold"
                >
                  Switch Web Mode
                </button>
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
