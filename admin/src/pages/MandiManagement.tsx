import React, { useEffect, useState } from 'react';
import { adminFetch } from '../lib/api';

async function apiJson<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await adminFetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || err.message || msg;
    } catch {}
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}
import { useAdminAuth } from '../context/AdminAuthContext';
import { MandiPublishPanel } from './MandiPublishPanel';
import { MandiLivePrices } from './MandiLivePrices';
import {
  TrendingUp,
  PlusCircle,
  AlertTriangle,
  CheckCircle2,
  GitCompare,
  History,
  Activity,
  Clock,
  Download,
  RefreshCw,
  FileText,
} from 'lucide-react';

type SubTab =
  | 'live'
  | 'overview'
  | 'manual_entry'
  | 'issues_queue'
  | 'verification'
  | 'conflicts'
  | 'history'
  | 'monitoring'
  | 'freshness'
  | 'publish';

interface MarketItem {
  id: string;
  market_name: string;
  district: string;
  state: string;
  taluk?: string | null;
}

interface CommodityItem {
  id: string;
  canonical_name: string;
  category?: string | null;
  default_unit: string;
}

export const MandiManagement: React.FC = () => {
  const { profile } = useAdminAuth();
  const role = profile?.role || 'staff';
  const isSuperAdmin = role === 'super_admin';
  const canVerify = role === 'super_admin' || role === 'admin' || role === 'supervisor';

  const [subTab, setSubTab] = useState<SubTab>('live');
  const [statusMsg, setStatusMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  // Overview
  const [overview, setOverview] = useState<Record<string, number> | null>(null);

  // Catalogue
  const [states, setStates] = useState<string[]>([]);
  const [districts, setDistricts] = useState<string[]>([]);
  const [markets, setMarkets] = useState<MarketItem[]>([]);
  const [commodities, setCommodities] = useState<CommodityItem[]>([]);

  // Manual Entry Form
  const [selState, setSelState] = useState('');
  const [selDistrict, setSelDistrict] = useState('');
  const [taluk, setTaluk] = useState('');
  const [selMarket, setSelMarket] = useState('');
  const [selCommodity, setSelCommodity] = useState('');
  const [variety, setVariety] = useState('');
  const [grade, setGrade] = useState('');
  const [minPrice, setMinPrice] = useState('');
  const [maxPrice, setMaxPrice] = useState('');
  const [modalPrice, setModalPrice] = useState('');
  const [unit, setUnit] = useState('quintal');
  const [reportingDate, setReportingDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [sourceName, setSourceName] = useState('APMC Official Bulletin');
  const [sourceRef, setSourceRef] = useState('');
  const [remarks, setRemarks] = useState('');
  const [overrideReason, setOverrideReason] = useState('');
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Queues & Lists
  const [issues, setIssues] = useState<any[]>([]);
  const [issueFilter, setIssueFilter] = useState('');
  const [pendingItems, setPendingItems] = useState<any[]>([]);
  const [rejectReasons, setRejectReasons] = useState<Record<string, string>>({});
  const [conflicts, setConflicts] = useState<any[]>([]);
  const [conflictReasons, setConflictReasons] = useState<Record<string, string>>({});
  const [historyRows, setHistoryRows] = useState<any[]>([]);
  const [historyMarket, setHistoryMarket] = useState('');
  const [historyCommodity, setHistoryCommodity] = useState('');
  const [monitoring, setMonitoring] = useState<any>(null);
  const [rules, setRules] = useState<any[]>([]);
  const [ruleForm, setRuleForm] = useState({
    scope: 'global',
    scope_value: '',
    fresh_hours: 24,
    delayed_hours: 72,
    stale_hours: 168,
    suspicious_change_pct: 40,
  });

  const loadOverview = async () => {
    try {
      const data = await apiJson('/api/admin/mandi/overview');
      setOverview(data);
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Failed to load overview' });
    }
  };

  const loadCatalogue = async (st?: string, dist?: string) => {
    try {
      const params = new URLSearchParams();
      if (st) params.set('state', st);
      if (dist) params.set('district', dist);
      const data = await apiJson(`/api/admin/mandi/catalogue?${params.toString()}`);
      setStates(data.states || []);
      setDistricts(data.districts || []);
      setMarkets(data.markets || []);
      setCommodities(data.commodities || []);
    } catch {
      // handled gracefully
    }
  };

  const loadIssues = async (typeFilter = issueFilter) => {
    const params = new URLSearchParams({ status_filter: 'open' });
    if (typeFilter) params.set('issue_type', typeFilter);
    const data = await apiJson(`/api/admin/mandi/queue/issues?${params.toString()}`);
    setIssues(data.issues || []);
  };

  const loadVerification = async () => {
    const data = await apiJson('/api/admin/mandi/queue/verification');
    setPendingItems(data.items || []);
  };

  const loadConflicts = async () => {
    const data = await apiJson('/api/admin/mandi/conflicts');
    setConflicts(data.conflicts || []);
  };

  const loadHistory = async () => {
    const params = new URLSearchParams();
    if (historyMarket) params.set('market', historyMarket);
    if (historyCommodity) params.set('commodity', historyCommodity);
    const data = await apiJson(`/api/admin/mandi/history?${params.toString()}`);
    setHistoryRows(data.history || []);
  };

  const loadMonitoring = async () => {
    const data = await apiJson('/api/admin/mandi/monitoring');
    setMonitoring(data);
  };

  const loadFreshnessRules = async () => {
    const data = await apiJson('/api/admin/mandi/freshness-rules');
    setRules(data.rules || []);
    const g = (data.rules || []).find((r: any) => r.scope === 'global');
    if (g) {
      setRuleForm({
        scope: 'global',
        scope_value: '',
        fresh_hours: g.fresh_hours,
        delayed_hours: g.delayed_hours,
        stale_hours: g.stale_hours,
        suspicious_change_pct: g.suspicious_change_pct,
      });
    }
  };

  useEffect(() => {
    loadOverview();
    loadCatalogue();
  }, []);

  useEffect(() => {
    if (subTab === 'overview') loadOverview();
    if (subTab === 'issues_queue') loadIssues();
    if (subTab === 'verification') loadVerification();
    if (subTab === 'conflicts') loadConflicts();
    if (subTab === 'history') loadHistory();
    if (subTab === 'monitoring') loadMonitoring();
    if (subTab === 'freshness') loadFreshnessRules();
  }, [subTab]);

  const handleSubmitPrice = async (saveAsDraft: boolean) => {
    setStatusMsg(null);
    const minP = parseFloat(minPrice);
    const maxP = parseFloat(maxPrice);
    const modalP = parseFloat(modalPrice);
    if (!selMarket || !selCommodity) {
      setStatusMsg({ type: 'err', text: 'Please select a valid Market and Commodity.' });
      return;
    }
    if (!(minP > 0 && maxP > 0 && modalP > 0 && minP <= modalP && modalP <= maxP)) {
      setStatusMsg({ type: 'err', text: 'Invalid prices: must be > 0 and satisfy Min <= Modal <= Max.' });
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiJson('/api/admin/mandi/manual-price', {
        method: 'POST',
        body: JSON.stringify({
          market_name: selMarket,
          commodity_name: selCommodity,
          variety,
          grade,
          taluk: taluk || undefined,
          min_price: minP,
          max_price: maxP,
          modal_price: modalP,
          unit,
          reporting_date: reportingDate,
          source_name: sourceName,
          source_ref: sourceRef || undefined,
          remarks: remarks || undefined,
          has_evidence: Boolean(evidenceFile),
          save_as_draft: saveAsDraft,
          override_reason: overrideReason || undefined,
        }),
      });
      if (evidenceFile && res.id) {
        const fd = new FormData();
        fd.append('file', evidenceFile);
        await adminFetch(`/api/admin/mandi/evidence/${res.id}`, { method: 'POST', body: fd });
      }
      setStatusMsg({
        type: 'ok',
        text: res.verification_status === 'verified'
          ? 'Published. Farmers can see this price now. You can undo it from tab I for a short time.'
          : res.verification_status === 'pending_verification'
            ? `Held for a second check: ${(res.hold_reasons || []).join('; ') || 'automatic hold'}.`
            : `Saved (${res.verification_status}).`,
      });
      loadOverview();
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Submission failed' });
    } finally {
      setSubmitting(false);
    }
  };

  const handleReview = async (priceId: string, decision: 'approve' | 'reject') => {
    setStatusMsg(null);
    const reason = rejectReasons[priceId] || '';
    if (decision === 'reject' && !reason.trim()) {
      setStatusMsg({ type: 'err', text: 'A written reason is required to reject a price.' });
      return;
    }
    try {
      await apiJson(`/api/admin/mandi/verification/${priceId}`, {
        method: 'POST',
        body: JSON.stringify({ decision, reason: reason || undefined }),
      });
      setStatusMsg({ type: 'ok', text: `Record ${decision}d successfully.` });
      loadVerification();
      loadOverview();
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Review failed' });
    }
  };

  const handleViewEvidence = async (evidenceId: string) => {
    try {
      const data = await apiJson(`/api/admin/mandi/evidence/${evidenceId}/url`);
      window.open(data.signed_url, '_blank');
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Could not open evidence' });
    }
  };

  const handleResolveConflict = async (conflictId: string, resolution: string) => {
    const reason = conflictReasons[conflictId] || '';
    if (reason.trim().length < 3) {
      setStatusMsg({ type: 'err', text: 'Please enter a written resolution reason.' });
      return;
    }
    try {
      await apiJson(`/api/admin/mandi/conflicts/${conflictId}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ resolution, reason }),
      });
      setStatusMsg({ type: 'ok', text: `Conflict resolved (${resolution}).` });
      loadConflicts();
      loadOverview();
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Failed to resolve conflict' });
    }
  };

  const handleSaveFreshness = async () => {
    try {
      await apiJson('/api/admin/mandi/freshness-rules', {
        method: 'POST',
        body: JSON.stringify(ruleForm),
      });
      setStatusMsg({ type: 'ok', text: 'Freshness rule saved.' });
      loadFreshnessRules();
    } catch (e: any) {
      setStatusMsg({ type: 'err', text: e.message || 'Failed to save rule' });
    }
  };

  const TABS: { id: SubTab; label: string; icon: React.ReactNode }[] = [
    { id: 'live', label: 'Live Prices · ಲೈವ್ ಬೆಲೆ', icon: <TrendingUp size={15} /> },
    { id: 'overview', label: 'A. Overview', icon: <TrendingUp size={15} /> },
    { id: 'manual_entry', label: 'B. Manual Price Update', icon: <PlusCircle size={15} /> },
    { id: 'issues_queue', label: 'C. Missing / Stale Queue', icon: <AlertTriangle size={15} /> },
    { id: 'verification', label: 'D. Verification Queue', icon: <CheckCircle2 size={15} /> },
    { id: 'conflicts', label: 'E. Conflicts', icon: <GitCompare size={15} /> },
    { id: 'history', label: 'F. Price History', icon: <History size={15} /> },
    { id: 'monitoring', label: 'G. Source Monitoring', icon: <Activity size={15} /> },
    { id: 'freshness', label: 'H. Freshness Rules', icon: <Clock size={15} /> },
    { id: 'publish', label: 'I. Bulk Upload, Undo & Holds', icon: <RefreshCw size={15} /> },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-[#1B4332]">Mandi Price Management</h1>
        <p className="text-sm text-gray-600">
          Automatic feed monitoring, maker-checker manual fallback, conflict resolution, and audit history.
        </p>
      </div>

      {/* Sub-tab navigation */}
      <div className="flex flex-wrap gap-2 border-b border-gray-200 pb-3">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setSubTab(t.id)}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold transition ${
              subTab === t.id
                ? 'bg-[#2D6A4F] text-white'
                : 'bg-white text-gray-700 border border-gray-200 hover:bg-gray-50'
            }`}
          >
            {t.icon}
            {t.label}
          </button>
        ))}
      </div>

      {statusMsg && (
        <div
          className={`p-3 rounded-lg text-sm font-medium ${
            statusMsg.type === 'ok'
              ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
              : 'bg-red-50 text-red-800 border border-red-200'
          }`}
        >
          {statusMsg.text}
        </div>
      )}

      {subTab === 'live' && <MandiLivePrices role={role} />}

      {/* A. OVERVIEW */}
      {subTab === 'overview' && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {[
            ['Total Market Records', overview?.total_records],
            ["Today's Fetched", overview?.todays_fetched],
            ['Manually Updated', overview?.manually_updated],
            ['Missing Prices (Open)', overview?.missing_prices],
            ['Stale / Expired', overview?.stale_records],
            ['Failed Fetches', overview?.failed_fetches],
            ['Pending Verification', overview?.pending_verification],
            ['Open Conflicts', overview?.open_conflicts],
          ].map(([label, val]) => (
            <div key={String(label)} className="bg-white p-4 rounded-xl border border-gray-200 shadow-sm">
              <div className="text-xs text-gray-500 font-medium">{label}</div>
              <div className="text-2xl font-bold text-[#1B4332] mt-1">
                {val === undefined || val === null ? 'No data yet' : val}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* B. MANUAL PRICE UPDATE */}
      {subTab === 'manual_entry' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <h2 className="text-lg font-bold text-[#1B4332]">Enter or Update Mandi Price</h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">State</label>
              <select
                value={selState}
                onChange={(e) => {
                  setSelState(e.target.value);
                  setSelDistrict('');
                  setSelMarket('');
                  loadCatalogue(e.target.value);
                }}
                className="w-full border rounded-lg px-3 py-2 text-sm"
              >
                <option value="">All States</option>
                {states.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">District</label>
              <select
                value={selDistrict}
                onChange={(e) => {
                  setSelDistrict(e.target.value);
                  setSelMarket('');
                  loadCatalogue(selState, e.target.value);
                }}
                className="w-full border rounded-lg px-3 py-2 text-sm"
              >
                <option value="">All Districts</option>
                {districts.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Taluk (Optional)</label>
              <input value={taluk} onChange={(e) => setTaluk(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder="Taluk" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Market *</label>
              <select value={selMarket} onChange={(e) => setSelMarket(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm">
                <option value="">Select APMC Market</option>
                {markets.map((m) => (
                  <option key={m.id} value={m.market_name}>{m.market_name} ({m.district})</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Commodity *</label>
              <select value={selCommodity} onChange={(e) => setSelCommodity(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm">
                <option value="">Select Commodity</option>
                {commodities.map((c) => (
                  <option key={c.id} value={c.canonical_name}>{c.canonical_name}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-semibold text-gray-600 mb-1">Variety</label>
                <input value={variety} onChange={(e) => setVariety(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder="e.g. Hybrid" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-gray-600 mb-1">Grade</label>
                <input value={grade} onChange={(e) => setGrade(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder="e.g. FAQ" />
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Min Price *</label>
              <input type="number" min="0.01" step="0.01" value={minPrice} onChange={(e) => setMinPrice(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Modal Price *</label>
              <input type="number" min="0.01" step="0.01" value={modalPrice} onChange={(e) => setModalPrice(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Max Price *</label>
              <input type="number" min="0.01" step="0.01" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Unit *</label>
              <select value={unit} onChange={(e) => setUnit(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm">
                <option value="quintal">Quintal</option>
                <option value="kg">Kg</option>
                <option value="tonne">Tonne</option>
                <option value="other">Other (stored without conversion)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Reporting Date *</label>
              <input type="date" max={new Date().toISOString().slice(0, 10)} value={reportingDate} onChange={(e) => setReportingDate(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Source Name *</label>
              <input value={sourceName} onChange={(e) => setSourceName(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Source URL / Reference</label>
              <input value={sourceRef} onChange={(e) => setSourceRef(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder="https://... or bulletin ref" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Evidence (JPG/PNG/WebP/PDF, max 5 MB)</label>
              <input type="file" accept=".jpg,.jpeg,.png,.webp,.pdf" onChange={(e) => setEvidenceFile(e.target.files?.[0] || null)} className="w-full text-xs" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Remarks</label>
              <input value={remarks} onChange={(e) => setRemarks(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
          </div>
          {isSuperAdmin && (
            <div>
              <label className="block text-xs font-semibold text-gray-600 mb-1">Super Admin Override Reason (only if overriding newer official record)</label>
              <input value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" />
            </div>
          )}
          <div className="flex gap-3 pt-2">
            <button disabled={submitting} onClick={() => handleSubmitPrice(true)} className="px-4 py-2 rounded-lg border border-gray-300 text-sm font-semibold hover:bg-gray-50">
              Save Draft
            </button>
            <button disabled={submitting} onClick={() => handleSubmitPrice(false)} className="px-4 py-2 rounded-lg bg-[#2D6A4F] text-white text-sm font-semibold hover:bg-[#1B4332]">
              Submit for Verification
            </button>
          </div>
        </div>
      )}

      {/* C. MISSING / STALE QUEUE */}
      {subTab === 'issues_queue' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <div className="flex justify-between items-center">
            <h2 className="text-lg font-bold text-[#1B4332]">Missing / Stale / Quality Queue</h2>
            <select value={issueFilter} onChange={(e) => { setIssueFilter(e.target.value); loadIssues(e.target.value); }} className="border rounded-lg px-3 py-1.5 text-sm">
              <option value="">All Issue Types</option>
              <option value="missing_today">Missing Today</option>
              <option value="stale">Stale</option>
              <option value="failed_fetch">Failed Fetch</option>
              <option value="suspicious_change">Suspicious Change (&gt;40%)</option>
            </select>
          </div>
          {issues.length === 0 ? (
            <p className="text-sm text-gray-500">No data yet</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500">
                  <tr>
                    <th className="p-2">Type</th>
                    <th className="p-2">Market</th>
                    <th className="p-2">Commodity</th>
                    <th className="p-2">Detected</th>
                    <th className="p-2">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((iss) => (
                    <tr key={iss.id} className="border-t">
                      <td className="p-2 font-semibold">{iss.issue_type}</td>
                      <td className="p-2">{iss.market_name || '—'}</td>
                      <td className="p-2">{iss.commodity_name || '—'}</td>
                      <td className="p-2 text-xs text-gray-500">{iss.detected_at?.slice(0, 16)}</td>
                      <td className="p-2">
                        {iss.market_name && (
                          <button
                            onClick={() => {
                              setSelMarket(iss.market_name);
                              if (iss.commodity_name) setSelCommodity(iss.commodity_name);
                              setSubTab('manual_entry');
                            }}
                            className="px-2.5 py-1 bg-[#2D6A4F] text-white rounded text-xs font-semibold"
                          >
                            Enter Price
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* D. VERIFICATION QUEUE */}
      {subTab === 'verification' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <h2 className="text-lg font-bold text-[#1B4332]">Pending Verification Queue (Maker-Checker)</h2>
          {pendingItems.length === 0 ? (
            <p className="text-sm text-gray-500">No data yet</p>
          ) : (
            <div className="space-y-4">
              {pendingItems.map((item) => (
                <div key={item.id} className="border rounded-lg p-4 space-y-2">
                  <div className="flex justify-between items-start">
                    <div>
                      <div className="font-bold text-[#1B4332]">
                        {item.commodity} — {item.market} ({item.district}, {item.state})
                      </div>
                      <div className="text-xs text-gray-500">
                        Reported: {item.reporting_date} · Source: {item.source_name} · Entered by: {item.entered_by}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="font-bold text-lg text-[#2D6A4F]">₹{item.modal_price} / {item.unit}</div>
                      <div className="text-xs text-gray-500">Min ₹{item.min_price} · Max ₹{item.max_price}</div>
                    </div>
                  </div>
                  {item.hold_reasons?.length > 0 && (
                    <div className="text-xs bg-orange-50 text-orange-800 p-2 rounded">
                      Held because: {item.hold_reasons.join('; ')}{item.bulk_batch_id ? ` (bulk file ${item.bulk_batch_id})` : ''}
                    </div>
                  )}
                  {item.latest_official_price && (
                    <div className="text-xs bg-amber-50 text-amber-800 p-2 rounded">
                      Latest Official Price: ₹{item.latest_official_price.modal_price} ({item.latest_official_price.source_name}, {item.latest_official_price.reporting_date})
                    </div>
                  )}
                  {item.evidences?.length > 0 && (
                    <div className="flex gap-2">
                      {item.evidences.map((ev: any) => (
                        <button key={ev.id} onClick={() => handleViewEvidence(ev.id)} className="flex items-center gap-1 text-xs text-blue-700 underline">
                          <FileText size={13} /> View Evidence ({ev.mime})
                        </button>
                      ))}
                    </div>
                  )}
                  {canVerify && (
                    <div className="flex flex-wrap gap-2 pt-2 items-center">
                      <input
                        placeholder="Reason (required for reject)"
                        value={rejectReasons[item.id] || ''}
                        onChange={(e) => setRejectReasons({ ...rejectReasons, [item.id]: e.target.value })}
                        className="border rounded px-2.5 py-1 text-xs flex-1 min-w-[200px]"
                      />
                      <button onClick={() => handleReview(item.id, 'approve')} className="px-3 py-1.5 bg-emerald-600 text-white rounded text-xs font-semibold">
                        Approve
                      </button>
                      <button onClick={() => handleReview(item.id, 'reject')} className="px-3 py-1.5 bg-red-600 text-white rounded text-xs font-semibold">
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* E. CONFLICTS */}
      {subTab === 'conflicts' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <h2 className="text-lg font-bold text-[#1B4332]">Open Price Conflicts</h2>
          {conflicts.length === 0 ? (
            <p className="text-sm text-gray-500">No data yet</p>
          ) : (
            conflicts.map((c) => (
              <div key={c.id} className="border rounded-lg p-4 space-y-3">
                <div className="text-sm font-semibold text-red-700">{c.reason}</div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="p-3 bg-gray-50 rounded">
                    <div className="font-bold">Record A ({c.price_a?.source_name})</div>
                    <div>Modal: ₹{c.price_a?.modal_price} (Min ₹{c.price_a?.min_price} - Max ₹{c.price_a?.max_price})</div>
                  </div>
                  <div className="p-3 bg-gray-50 rounded">
                    <div className="font-bold">Record B ({c.price_b?.source_name})</div>
                    <div>Modal: ₹{c.price_b?.modal_price} (Min ₹{c.price_b?.min_price} - Max ₹{c.price_b?.max_price})</div>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2 items-center">
                  <input
                    placeholder="Written resolution reason *"
                    value={conflictReasons[c.id] || ''}
                    onChange={(e) => setConflictReasons({ ...conflictReasons, [c.id]: e.target.value })}
                    className="border rounded px-2.5 py-1 text-xs flex-1 min-w-[200px]"
                  />
                  {['keep_a', 'keep_b', 'keep_both', 'reject_both'].map((res) => (
                    <button key={res} onClick={() => handleResolveConflict(c.id, res)} className="px-2.5 py-1 bg-[#2D6A4F] text-white rounded text-xs font-semibold">
                      {res}
                    </button>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* F. PRICE HISTORY */}
      {subTab === 'history' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <div className="flex flex-wrap gap-2 justify-between items-center">
            <h2 className="text-lg font-bold text-[#1B4332]">Price Change History</h2>
            <div className="flex gap-2">
              <input placeholder="Filter market" value={historyMarket} onChange={(e) => setHistoryMarket(e.target.value)} className="border rounded px-2.5 py-1 text-xs" />
              <input placeholder="Filter commodity" value={historyCommodity} onChange={(e) => setHistoryCommodity(e.target.value)} className="border rounded px-2.5 py-1 text-xs" />
              <button onClick={loadHistory} className="px-3 py-1 bg-gray-100 rounded text-xs font-semibold">Filter</button>
              <a href="/api/admin/mandi/history/export.csv" target="_blank" rel="noreferrer" className="flex items-center gap-1 px-3 py-1 bg-[#2D6A4F] text-white rounded text-xs font-semibold">
                <Download size={13} /> Export CSV
              </a>
            </div>
          </div>
          {historyRows.length === 0 ? (
            <p className="text-sm text-gray-500">No data yet</p>
          ) : (
            <table className="w-full text-xs text-left">
              <thead className="bg-gray-50 uppercase text-gray-500">
                <tr>
                  <th className="p-2">Market / Commodity</th>
                  <th className="p-2">Origin</th>
                  <th className="p-2">Action</th>
                  <th className="p-2">Changed By</th>
                  <th className="p-2">When</th>
                  <th className="p-2">Reason</th>
                </tr>
              </thead>
              <tbody>
                {historyRows.map((h) => (
                  <tr key={h.id} className={`border-t ${h.is_manual ? 'bg-amber-50/40' : ''}`}>
                    <td className="p-2 font-semibold">{h.market} · {h.commodity}</td>
                    <td className="p-2">{h.is_manual ? 'Manually Updated' : 'Auto'}</td>
                    <td className="p-2">{h.action}</td>
                    <td className="p-2">{h.changed_by}</td>
                    <td className="p-2">{h.changed_at?.slice(0, 16)}</td>
                    <td className="p-2">{h.reason || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {/* G. DATA SOURCE MONITORING */}
      {subTab === 'monitoring' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <div className="flex justify-between items-center">
            <div>
              <h2 className="text-lg font-bold text-[#1B4332]">Data Source Monitoring</h2>
              <p className="text-xs text-gray-500">
                Last Successful Fetch: {monitoring?.last_successful_fetch || 'No data yet'} · Latest Source Reporting Date: {monitoring?.latest_source_reporting_date || '—'}
              </p>
            </div>
            <button
              onClick={async () => {
                await adminFetch('/api/admin/mandi/sync', { method: 'POST' });
                loadMonitoring();
                loadOverview();
              }}
              className="flex items-center gap-1 px-3 py-1.5 bg-[#2D6A4F] text-white rounded-lg text-xs font-semibold"
            >
              <RefreshCw size={13} /> Run Sync Now
            </button>
          </div>
          {!monitoring?.runs?.length ? (
            <p className="text-sm text-gray-500">No data yet</p>
          ) : (
            <table className="w-full text-xs text-left">
              <thead className="bg-gray-50 uppercase text-gray-500">
                <tr>
                  <th className="p-2">Provider</th>
                  <th className="p-2">Status</th>
                  <th className="p-2">Fetched / Saved</th>
                  <th className="p-2">Started</th>
                  <th className="p-2">Error</th>
                </tr>
              </thead>
              <tbody>
                {monitoring.runs.map((r: any) => (
                  <tr key={r.id} className="border-t">
                    <td className="p-2 font-semibold">{r.provider_name}</td>
                    <td className="p-2">{r.status}</td>
                    <td className="p-2">{r.records_fetched} / {r.records_saved}</td>
                    <td className="p-2">{r.started_at?.slice(0, 16)}</td>
                    <td className="p-2 text-red-600">{r.error_message || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {subTab === 'publish' && <MandiPublishPanel role={role} />}

      {/* H. FRESHNESS RULES EDITOR */}
      {subTab === 'freshness' && (
        <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-4">
          <h2 className="text-lg font-bold text-[#1B4332]">Freshness &amp; Suspicious-Change Rules</h2>
          <p className="text-xs text-gray-600">Many mandis do not report every day. Configure hours for Fresh, Delayed, Stale, and Suspicious Change %.</p>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-semibold mb-1">Fresh (hours)</label>
              <input type="number" value={ruleForm.fresh_hours} onChange={(e) => setRuleForm({ ...ruleForm, fresh_hours: Number(e.target.value) })} className="w-full border rounded px-2.5 py-1.5 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Delayed (hours)</label>
              <input type="number" value={ruleForm.delayed_hours} onChange={(e) => setRuleForm({ ...ruleForm, delayed_hours: Number(e.target.value) })} className="w-full border rounded px-2.5 py-1.5 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Stale (hours)</label>
              <input type="number" value={ruleForm.stale_hours} onChange={(e) => setRuleForm({ ...ruleForm, stale_hours: Number(e.target.value) })} className="w-full border rounded px-2.5 py-1.5 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Suspicious Change (%)</label>
              <input type="number" value={ruleForm.suspicious_change_pct} onChange={(e) => setRuleForm({ ...ruleForm, suspicious_change_pct: Number(e.target.value) })} className="w-full border rounded px-2.5 py-1.5 text-sm" />
            </div>
          </div>
          {isSuperAdmin && (
            <button onClick={handleSaveFreshness} className="px-4 py-2 bg-[#2D6A4F] text-white rounded-lg text-sm font-semibold">
              Save Global Rule
            </button>
          )}
          <div className="text-xs text-gray-500">Active rules: {rules.length}</div>
        </div>
      )}
    </div>
  );
};
