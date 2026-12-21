import React, { useEffect, useState } from 'react';
import { adminFetch } from '../lib/api';

/** Phase 2: bulk CSV upload (check first, then save), recent staff entries with undo, and the
 * publishing thresholds (Super Admin edits; everyone else can read them). */

async function apiJson<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await adminFetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = typeof err.detail === 'string' ? err.detail : err.message || msg;
    } catch {}
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

const SETTING_LABELS: Record<string, string> = {
  hold_change_pct: 'Warn if the modal price differs from the last price by more than (%)',
  max_backdate_days: 'Warn if the price date is older than (days)',
  undo_window_minutes: 'Staff may undo their own entry for (minutes)',
  stale_days: 'Grey a price as old after (days)',
  old_price_days: 'Farmers see "Old price" after (days)',
  anon_reads_per_minute: 'Website visitors who are not signed in: requests per minute',
};

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const MandiPublishPanel: React.FC<{ role: string }> = ({ role }) => {
  const isSuper = role === 'super_admin';
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [confirmFlagged, setConfirmFlagged] = useState(false);
  const [entries, setEntries] = useState<any[]>([]);
  const [undoWindow, setUndoWindow] = useState<number>(30);
  const [mine, setMine] = useState(false);
  const [undoReason, setUndoReason] = useState<Record<string, string>>({});
  const [settings, setSettings] = useState<Record<string, any> | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});

  const loadEntries = () =>
    apiJson(`/api/admin/mandi/recent-entries?mine=${mine}`)
      .then((d) => { setEntries(d.items || []); setUndoWindow(d.undo_window_minutes); })
      .catch((e) => setMsg({ ok: false, text: e.message }));
  const loadSettings = () =>
    apiJson('/api/admin/mandi/publish-settings')
      .then((d) => { setSettings(d); setDraft(Object.fromEntries(Object.keys(SETTING_LABELS).map((k) => [k, String(d[k])]))); })
      .catch((e) => setMsg({ ok: false, text: e.message }));

  useEffect(() => { loadEntries(); }, [mine]);
  useEffect(() => { loadSettings(); }, []);

  async function runBulk(commit: boolean) {
    if (!file) return;
    setBusy(true);
    setMsg(null);
    const fd = new FormData();
    fd.append('file', file);
    try {
      const res = await apiJson(`/api/admin/mandi/bulk/${commit ? `commit?confirm_flagged=${confirmFlagged}` : 'preview'}`, { method: 'POST', body: fd });
      if (commit) {
        setPreview(null);
        setMsg({ ok: true, text: `Saved and published ${res.published} rows. ${res.flagged_not_saved || 0} flagged rows were not saved because you did not confirm them. ${res.errors} rows had errors.` });
        if (res.error_csv) download('mandi-upload-errors.csv', res.error_csv);
        loadEntries();
      } else {
        setPreview(res);
      }
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function undo(id: string) {
    const reason = (undoReason[id] || '').trim();
    if (reason.length < 3) { setMsg({ ok: false, text: 'Write a short reason before undoing.' }); return; }
    try {
      const r = await apiJson(`/api/admin/mandi/prices/${id}/undo`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }),
      });
      setMsg({ ok: true, text: r.outcome === 'withdrawn' ? 'Price withdrawn. Farmers no longer see it.' : 'Previous price restored.' });
      loadEntries();
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    }
  }

  async function saveSettings() {
    const body: Record<string, number> = {};
    for (const k of Object.keys(SETTING_LABELS)) body[k] = Number(draft[k]);
    try {
      const d = await apiJson('/api/admin/mandi/publish-settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      setSettings(d);
      setMsg({ ok: true, text: 'Thresholds saved. The change is in the audit log.' });
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    }
  }

  return (
    <div className="space-y-6">
      {msg && (
        <div className={`p-3 rounded-lg text-sm ${msg.ok ? 'bg-emerald-50 text-emerald-800 border border-emerald-200' : 'bg-red-50 text-red-800 border border-red-200'}`}>{msg.text}</div>
      )}

      <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-3">
        <h2 className="text-lg font-bold text-[#1B4332]">Bulk upload (CSV)</h2>
        <p className="text-xs text-gray-600">
          Columns: market, commodity, unit, min_price, max_price, modal_price, reporting_date (YYYY-MM-DD), source_name; optional
          variety, grade, source_ref, remarks. Up to 2,000 rows and 1 MB. Check the file first; nothing is saved until you press Publish. Rows that look unusual are saved only if you tick the box below.
        </p>
        <input type="file" accept=".csv,text/csv" onChange={(e) => { setFile(e.target.files?.[0] || null); setPreview(null); }} className="text-sm" />
        <div className="flex gap-2">
          <button disabled={!file || busy} onClick={() => runBulk(false)} className="px-3 py-1.5 border rounded text-xs font-semibold disabled:opacity-40">Check file</button>
          <button disabled={!file || busy || !preview || preview.valid === 0} onClick={() => runBulk(true)} className="px-3 py-1.5 bg-[#2D6A4F] text-white rounded text-xs font-semibold disabled:opacity-40">Publish valid rows</button>
          {preview?.error_csv && <button onClick={() => download('mandi-upload-errors.csv', preview.error_csv)} className="px-3 py-1.5 border rounded text-xs">Download error file</button>}
        </div>
        {preview && (
          <div className="text-xs space-y-2">
            <div>
              {preview.total} rows · {preview.valid} valid · {preview.errors} with errors · would publish {preview.would_publish} · flagged (need your tick) {preview.flagged}
            </div>
            {preview.flagged > 0 && <label className="flex items-center gap-2 bg-amber-50 text-amber-900 p-2 rounded"><input type="checkbox" checked={confirmFlagged} onChange={(e) => setConfirmFlagged(e.target.checked)} /> I have checked the {preview.flagged} flagged rows and want to publish them too</label>}
            <div className="max-h-64 overflow-auto border rounded">
              <table className="w-full">
                <thead className="bg-gray-50 sticky top-0"><tr><th className="p-1 text-left">Line</th><th className="p-1 text-left">Market</th><th className="p-1 text-left">Commodity</th><th className="p-1 text-left">Modal</th><th className="p-1 text-left">Date</th><th className="p-1 text-left">Result</th></tr></thead>
                <tbody>
                  {preview.rows.map((r: any) => (
                    <tr key={r.line} className="border-t">
                      <td className="p-1">{r.line}</td><td className="p-1">{r.market}</td><td className="p-1">{r.commodity}</td><td className="p-1">{r.modal_price}</td><td className="p-1">{r.reporting_date}</td>
                      <td className="p-1">{r.errors.length ? <span className="text-red-700">{r.errors.join('; ')}</span> : r.hold.length ? <span className="text-orange-700">Flagged: {r.hold.join('; ')}</span> : <span className="text-emerald-700">Publish</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-3">
        <div className="flex justify-between items-center">
          <h2 className="text-lg font-bold text-[#1B4332]">Recent staff entries</h2>
          <label className="text-xs flex items-center gap-1"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Only mine</label>
        </div>
        <p className="text-xs text-gray-600">
          Staff can undo their own entry for {undoWindow} minutes. Admin, Supervisor and Super Admin can undo at any time. A new price is
          withdrawn; an edited price goes back to its previous value. Every undo is logged.
        </p>
        {entries.length === 0 ? <p className="text-sm text-gray-500">No staff entries yet.</p> : (
          <div className="space-y-2">
            {entries.map((e) => (
              <div key={e.id} className="border rounded p-3 text-xs flex flex-wrap gap-2 items-center justify-between">
                <div>
                  <div className="font-semibold text-sm">{e.commodity} — {e.market}: ₹{e.modal_price} / {e.unit}</div>
                  <div className="text-gray-500">
                    {e.reporting_date} · {e.verification_status === 'verified' ? 'Published' : e.verification_status}
                    {e.hold_reasons?.length ? ` (${e.hold_reasons.join('; ')})` : ''} · by {e.mine ? 'you' : e.entered_by}
                  </div>
                </div>
                {e.verification_status !== 'withdrawn' && (
                  <div className="flex gap-1 items-center">
                    <input placeholder="Reason for undo" value={undoReason[e.id] || ''} onChange={(ev) => setUndoReason({ ...undoReason, [e.id]: ev.target.value })} className="border rounded px-2 py-1 text-xs w-44" />
                    <button onClick={() => undo(e.id)} className="px-2.5 py-1 border border-red-300 text-red-700 rounded text-xs font-semibold">Undo</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="bg-white p-6 rounded-xl border border-gray-200 space-y-3">
        <h2 className="text-lg font-bold text-[#1B4332]">Publishing thresholds</h2>
        <p className="text-xs text-gray-600">
          Prices go live at once. Unusual prices need the staff member's confirmation before saving. {isSuper ? 'Only Super Admin can change these; changes are logged.' : 'Only Super Admin can change these.'}
        </p>
        {settings && (
          <div className="grid md:grid-cols-2 gap-3">
            {Object.entries(SETTING_LABELS).map(([k, label]) => (
              <label key={k} className="text-xs">
                <span className="block font-semibold mb-1">{label}</span>
                <input type="number" disabled={!isSuper} value={draft[k] ?? ''} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} className="w-full border rounded px-2.5 py-1.5 text-sm disabled:bg-gray-50" />
              </label>
            ))}
          </div>
        )}
        {isSuper && <button onClick={saveSettings} className="px-4 py-2 bg-[#2D6A4F] text-white rounded-lg text-sm font-semibold">Save thresholds</button>}
        {settings?.updated_at && <div className="text-xs text-gray-500">Last changed {new Date(settings.updated_at).toLocaleString()}{settings.updated_by ? ` by ${settings.updated_by}` : ''}</div>}
      </div>
    </div>
  );
};
