import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { adminFetch } from '../lib/api';

/**
 * File 20: live Mandi prices. Super Admin, Admin and staff enter prices here and they go live at once.
 * Screens: status board, quick entry grid (with confirm-before-save warnings), history and restore,
 * commodity requests, and (Super Admin only) markets, commodities and staff limits.
 * Every rule is enforced again on the server; nothing here grants a permission.
 */

const API = '/api/admin/mandi';

async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await adminFetch(`${API}${path}`, init);
  let body: any = null;
  try { body = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const d = body?.detail;
    const msg = typeof d === 'string' ? d : d?.error?.message || (Array.isArray(d) ? 'Please check the numbers you entered.' : `HTTP ${res.status}`);
    throw new Error(msg);
  }
  return body as T;
}
const post = (path: string, data: unknown) => api(path, { method: 'POST', body: JSON.stringify(data) });
const put = (path: string, data: unknown) => api(path, { method: 'PUT', body: JSON.stringify(data) });
const patch = (path: string, data: unknown) => api(path, { method: 'PATCH', body: JSON.stringify(data) });

const today = () => new Date().toISOString().slice(0, 10);
const CATEGORIES = ['vegetable', 'fruit', 'cereal', 'pulse', 'oilseed', 'flower', 'other'];
const CATEGORY_KN: Record<string, string> = { vegetable: 'ತರಕಾರಿ', fruit: 'ಹಣ್ಣು', cereal: 'ಧಾನ್ಯ', pulse: 'ಬೇಳೆ', oilseed: 'ಎಣ್ಣೆಬೀಜ', flower: 'ಹೂವು', other: 'ಇತರೆ' };
const FIELD_ORDER = ['min', 'modal', 'max', 'arrival'] as const;
type Field = typeof FIELD_ORDER[number];

type BoardMarket = {
  market_id: string; market: string; name_kn: string | null; district: string; state: string;
  status: 'updated' | 'last_updated' | 'never'; updated_commodities: number; total_commodities: number;
  last_updated_on: string | null; mine: boolean; can_edit: boolean;
};
type PriceView = { id: string; min_price: number; modal_price: number; max_price: number; unit: string; arrival_quantity: number | null; date: string; updated_at: string | null };
type GridItem = { commodity_id: string; name: string; name_kn: string | null; category: string | null; default_unit: string; current: PriceView | null; last: PriceView | null };
type Edit = { unit: string; min: string; modal: string; max: string; arrival: string };
type Warning = { code: string; message: string; message_kn: string };
type RowResult = { index: number; commodity_id: string; commodity?: string; status: 'saved' | 'needs_confirmation' | 'error' | 'ok'; errors: string[]; warnings: Warning[] };

const box = 'bg-white p-4 md:p-6 rounded-xl border border-gray-200 space-y-3';
const btn = 'px-3 py-2 rounded-lg text-xs font-semibold min-h-[40px]';
const btnPrimary = `${btn} bg-[#2D6A4F] text-white disabled:opacity-40`;
const btnGhost = `${btn} border border-gray-300 text-gray-700 bg-white disabled:opacity-40`;
const input = 'w-full border border-gray-300 rounded-lg px-2.5 py-2 text-sm';

function Msg({ m }: { m: { ok: boolean; text: string } | null }) {
  if (!m) return null;
  return <div role="status" className={`p-3 rounded-lg text-sm ${m.ok ? 'bg-emerald-50 text-emerald-800 border border-emerald-200' : 'bg-red-50 text-red-800 border border-red-200'}`}>{m.text}</div>;
}

const ago = (iso: string | null) => {
  if (!iso) return '';
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return mins < 60 ? `${mins} min ago` : mins < 1440 ? `${Math.round(mins / 60)} h ago` : `${Math.round(mins / 1440)} d ago`;
};

// ───────────────────────────── status board ─────────────────────────────

function StatusBoard({ date, setDate, onEnter }: { date: string; setDate: (d: string) => void; onEnter: (m: BoardMarket) => void }) {
  const [rows, setRows] = useState<BoardMarket[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [district, setDistrict] = useState('');
  useEffect(() => { api(`/status-board?price_date=${date}`).then((d) => setRows(d.markets)).catch((e) => setMsg({ ok: false, text: e.message })); }, [date]);
  const districts = useMemo(() => Array.from(new Set(rows.map((r) => r.district))).sort(), [rows]);
  const shown = rows.filter((r) => !district || r.district === district);
  const label = (r: BoardMarket) => r.status === 'updated' ? `Updated today · ಇಂದು ನವೀಕರಿಸಲಾಗಿದೆ (${r.updated_commodities}/${r.total_commodities})`
    : r.status === 'last_updated' ? `Last updated on ${r.last_updated_on} · ಕೊನೆಯ ನವೀಕರಣ` : 'Never · ಇನ್ನೂ ಇಲ್ಲ';
  const tone = (s: string) => s === 'updated' ? 'bg-emerald-100 text-emerald-800' : s === 'last_updated' ? 'bg-amber-100 text-amber-800' : 'bg-gray-100 text-gray-700';
  return (
    <div className={box}>
      <div className="flex flex-wrap gap-3 items-end">
        <label className="text-xs font-semibold">Date · ದಿನಾಂಕ<input type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} className={`${input} mt-1`} /></label>
        <label className="text-xs font-semibold">District · ಜಿಲ್ಲೆ
          <select value={district} onChange={(e) => setDistrict(e.target.value)} className={`${input} mt-1`}>
            <option value="">All districts</option>{districts.map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
      </div>
      <Msg m={msg} />
      {shown.length === 0 && !msg && <p className="text-sm text-gray-500">No markets yet. The Super Admin adds markets under Structure.</p>}
      <div className="grid gap-2 md:grid-cols-2">
        {shown.map((r) => (
          <div key={r.market_id} className="border rounded-lg p-3 flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="font-semibold text-sm truncate">{r.market}{r.name_kn ? ` · ${r.name_kn}` : ''}</div>
              <div className="text-xs text-gray-500">{r.district}{r.mine && rows.some((x) => !x.can_edit) ? ' · yours' : ''}</div>
              <span className={`inline-block mt-1 px-2 py-0.5 rounded-full text-[11px] font-semibold ${tone(r.status)}`}>{label(r)}</span>
            </div>
            <button disabled={!r.can_edit} onClick={() => onEnter(r)} className={btnPrimary} title={r.can_edit ? '' : 'Outside your assigned markets'}>Enter prices</button>
          </div>
        ))}
      </div>
    </div>
  );
}

// ───────────────────────────── quick entry grid ─────────────────────────────

function QuickEntry({ role, date, setDate, marketId, setMarketId }: { role: string; date: string; setDate: (d: string) => void; marketId: string; setMarketId: (id: string) => void }) {
  const [markets, setMarkets] = useState<BoardMarket[]>([]);
  const [district, setDistrict] = useState('');
  const [items, setItems] = useState<GridItem[]>([]);
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [rowErr, setRowErr] = useState<Record<string, string[]>>({});
  const [flagged, setFlagged] = useState<{ item: GridItem; warnings: Warning[]; ok: boolean }[] | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState('');
  const [cat, setCat] = useState('');
  const [source, setSource] = useState('Staff visit');
  const [history, setHistory] = useState<any | null>(null);
  const refs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => { api(`/status-board?price_date=${date}`).then((d) => setMarkets(d.markets)).catch(() => undefined); }, [date]);
  const districts = useMemo(() => Array.from(new Set(markets.map((m) => m.district))).sort(), [markets]);
  const marketsInDistrict = markets.filter((m) => !district || m.district === district);
  const market = markets.find((m) => m.market_id === marketId);

  const load = useCallback(async () => {
    if (!marketId) { setItems([]); return; }
    try {
      const g = await api(`/grid?market_id=${marketId}&price_date=${date}`);
      setItems(g.commodities);
      setEdits({}); setRowErr({}); setHistory(null);
    } catch (e: any) { setMsg({ ok: false, text: e.message }); }
  }, [marketId, date]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (market && !district) setDistrict(market.district); }, [market, district]);

  const draftFor = (it: GridItem): Edit => edits[it.commodity_id] || {
    unit: it.current?.unit || it.default_unit,
    min: it.current ? String(it.current.min_price) : '', modal: it.current ? String(it.current.modal_price) : '',
    max: it.current ? String(it.current.max_price) : '', arrival: it.current?.arrival_quantity != null ? String(it.current.arrival_quantity) : '',
  };
  const isChanged = (it: GridItem) => {
    const e = edits[it.commodity_id];
    if (!e) return false;
    const c = it.current;
    if (!c) return Boolean(e.min || e.modal || e.max);
    return e.unit !== c.unit || e.min !== String(c.min_price) || e.modal !== String(c.modal_price) || e.max !== String(c.max_price) || e.arrival !== (c.arrival_quantity != null ? String(c.arrival_quantity) : '');
  };
  const setField = (it: GridItem, f: keyof Edit, v: string) => setEdits((p) => ({ ...p, [it.commodity_id]: { ...draftFor(it), ...(p[it.commodity_id] || {}), [f]: v } }));

  const shown = items.filter((i) => (!q || `${i.name} ${i.name_kn || ''}`.toLowerCase().includes(q.toLowerCase())) && (!cat || i.category === cat));
  const changed = items.filter(isChanged);

  function onKey(e: React.KeyboardEvent, rowIdx: number, f: Field) {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const fi = FIELD_ORDER.indexOf(f);
    const next = fi < FIELD_ORDER.length - 1 ? `${shown[rowIdx]?.commodity_id}:${FIELD_ORDER[fi + 1]}` : shown[rowIdx + 1] ? `${shown[rowIdx + 1].commodity_id}:min` : '';
    refs.current[next]?.focus();
  }

  async function copyPrevious() {
    try {
      const d = await api(`/grid/copy-previous?market_id=${marketId}&price_date=${date}`);
      const next: Record<string, Edit> = { ...edits };
      for (const r of d.rows) next[r.commodity_id] = { unit: r.unit, min: String(r.min_price), modal: String(r.modal_price), max: String(r.max_price), arrival: '' };
      setEdits(next);
      setMsg({ ok: true, text: `${d.rows.length} earlier prices filled in for editing. Nothing is saved or published until you press Save and publish.` });
    } catch (e: any) { setMsg({ ok: false, text: e.message }); }
  }

  const toRow = (it: GridItem, confirm: boolean) => {
    const e = draftFor(it);
    return { commodity_id: it.commodity_id, unit: e.unit, min_price: e.min, modal_price: e.modal, max_price: e.max, arrival_quantity: e.arrival === '' ? null : e.arrival, confirm };
  };

  async function save(rowsItems: GridItem[], confirmIds: Set<string>) {
    setBusy(true); setMsg(null);
    try {
      const body = { market_id: marketId, price_date: date, source_name: source, rows: rowsItems.map((it) => toRow(it, confirmIds.has(it.commodity_id))) };
      const r = await post('/prices/publish', body);
      const byId = new Map<string, RowResult>(r.results.map((x: RowResult) => [x.commodity_id, x]));
      const errs: Record<string, string[]> = {};
      const waiting: { item: GridItem; warnings: Warning[]; ok: boolean }[] = [];
      for (const it of rowsItems) {
        const res = byId.get(it.commodity_id);
        if (!res) continue;
        if (res.status === 'error') errs[it.commodity_id] = res.errors;
        if (res.status === 'needs_confirmation') waiting.push({ item: it, warnings: res.warnings, ok: false });
      }
      setRowErr(errs);
      setFlagged(waiting.length ? waiting : null);
      setMsg({ ok: r.errors === 0 && waiting.length === 0, text: `${r.saved} saved and live · ${waiting.length} need your confirmation · ${r.errors} with errors (not saved)` });
      if (r.saved) {
        const g = await api(`/grid?market_id=${marketId}&price_date=${date}`);
        setItems(g.commodities);
        setEdits((p) => Object.fromEntries(Object.entries(p).filter(([id]) => byId.get(id)?.status !== 'saved')));
      }
    } catch (e: any) { setMsg({ ok: false, text: e.message }); } finally { setBusy(false); }
  }

  async function openHistory(it: GridItem) {
    if (!it.current) return;
    try { setHistory({ item: it, ...(await api(`/prices/${it.current.id}/versions`)), reason: '' }); } catch (e: any) { setMsg({ ok: false, text: e.message }); }
  }
  async function restore(no: number) {
    try { await post(`/prices/${history.price.id}/restore`, { version_no: no, reason: history.reason }); setMsg({ ok: true, text: `Version ${no} restored.` }); await load(); } catch (e: any) { setMsg({ ok: false, text: e.message }); }
  }
  async function removeEntry() {
    try { await post(`/prices/${history.price.id}/delete`, { reason: history.reason }); setMsg({ ok: true, text: 'Entry withdrawn. Farmers no longer see it; its history is kept.' }); await load(); } catch (e: any) { setMsg({ ok: false, text: e.message }); }
  }

  return (
    <div className={box}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-xs font-semibold">Date · ದಿನಾಂಕ<input type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} className={`${input} mt-1`} /></label>
        <label className="text-xs font-semibold">District · ಜಿಲ್ಲೆ
          <select value={district} onChange={(e) => { setDistrict(e.target.value); setMarketId(''); }} className={`${input} mt-1`}><option value="">All</option>{districts.map((d) => <option key={d}>{d}</option>)}</select>
        </label>
        <label className="text-xs font-semibold sm:col-span-2">Market (APMC) · ಮಾರುಕಟ್ಟೆ
          <select value={marketId} onChange={(e) => setMarketId(e.target.value)} className={`${input} mt-1`}>
            <option value="">Choose a market</option>
            {marketsInDistrict.map((m) => <option key={m.market_id} value={m.market_id} disabled={!m.can_edit}>{m.market}{m.name_kn ? ` · ${m.name_kn}` : ''}{m.can_edit ? '' : ' (not yours)'}</option>)}
          </select>
        </label>
      </div>
      <Msg m={msg} />
      {!marketId ? <p className="text-sm text-gray-500">Choose a market to enter prices.</p> : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search crop · ಹುಡುಕಿ" className={input} aria-label="Search commodity" />
            <select value={cat} onChange={(e) => setCat(e.target.value)} className={input} aria-label="Category">
              <option value="">All categories · ಎಲ್ಲಾ</option>{CATEGORIES.map((c) => <option key={c} value={c}>{c} · {CATEGORY_KN[c]}</option>)}
            </select>
            <input value={source} onChange={(e) => setSource(e.target.value)} className={input} aria-label="Source note" placeholder="Source (Staff visit, APMC notice)" maxLength={100} />
          </div>
          {items.length === 0 ? <p className="text-sm text-gray-500">No commodities yet. The Super Admin adds them under Structure.</p> : (
            <div className="space-y-2">
              {shown.map((it, idx) => {
                const e = draftFor(it);
                const err = rowErr[it.commodity_id];
                const bad = e.min && e.modal && e.max && !(Number(e.min) <= Number(e.modal) && Number(e.modal) <= Number(e.max));
                return (
                  <div key={it.commodity_id} className={`border rounded-lg p-2.5 ${err || bad ? 'border-red-300 bg-red-50' : isChanged(it) ? 'border-[#2D6A4F] bg-emerald-50/40' : 'border-gray-200'}`}>
                    <div className="flex items-baseline justify-between gap-2">
                      <div className="text-sm font-semibold truncate">{it.name}{it.name_kn ? <span className="text-gray-500 font-normal"> · {it.name_kn}</span> : null}</div>
                      <div className="text-[11px] text-gray-500 text-right shrink-0">
                        {it.current ? <>Live ₹{it.current.modal_price}/{it.current.unit} · {ago(it.current.updated_at)}</> : it.last ? <>Last ₹{it.last.modal_price}/{it.last.unit} on {it.last.date}</> : 'Not updated yet · ಇನ್ನೂ ಇಲ್ಲ'}
                      </div>
                    </div>
                    <div className="mt-2 grid grid-cols-4 gap-1.5 sm:grid-cols-[1fr_1fr_1fr_1fr_1fr_auto]">
                      <label className="text-[10px] font-semibold text-gray-600">Unit
                        <select value={e.unit} onChange={(ev) => setField(it, 'unit', ev.target.value)} className={`${input} mt-0.5 px-1`}><option>kg</option><option>quintal</option></select>
                      </label>
                      {(['min', 'modal', 'max'] as const).map((f) => (
                        <label key={f} className="text-[10px] font-semibold text-gray-600">{f === 'min' ? 'Min ಕನಿಷ್ಠ' : f === 'modal' ? 'Modal ಸಾಮಾನ್ಯ' : 'Max ಗರಿಷ್ಠ'}
                          <input ref={(el) => { refs.current[`${it.commodity_id}:${f}`] = el; }} inputMode="decimal" enterKeyHint="next" value={e[f]} onChange={(ev) => setField(it, f, ev.target.value.replace(/[^\d.]/g, ''))} onKeyDown={(ev) => onKey(ev, idx, f)} className={`${input} mt-0.5 px-1.5`} />
                        </label>
                      ))}
                      <label className="text-[10px] font-semibold text-gray-600">Arrival
                        <input ref={(el) => { refs.current[`${it.commodity_id}:arrival`] = el; }} inputMode="decimal" enterKeyHint="next" value={e.arrival} onChange={(ev) => setField(it, 'arrival', ev.target.value.replace(/[^\d.]/g, ''))} onKeyDown={(ev) => onKey(ev, idx, 'arrival')} className={`${input} mt-0.5 px-1.5`} />
                      </label>
                      {it.current && <button type="button" onClick={() => openHistory(it)} className="col-span-4 sm:col-span-1 text-[11px] underline text-[#2D6A4F] self-end pb-2">History</button>}
                    </div>
                    {bad && <p className="mt-1 text-xs text-red-700">Min must not be above modal, and modal must not be above max. ಕನಿಷ್ಠ ≤ ಸಾಮಾನ್ಯ ≤ ಗರಿಷ್ಠ</p>}
                    {err && <p className="mt-1 text-xs text-red-700">{err.join(' ')}</p>}
                  </div>
                );
              })}
            </div>
          )}
          <div className="flex flex-wrap gap-2 sticky bottom-0 bg-white py-2 border-t">
            <button disabled={busy} onClick={copyPrevious} className={btnGhost}>Copy previous prices · ಹಿಂದಿನ ಬೆಲೆ ನಕಲಿಸಿ</button>
            <button disabled={busy || changed.length === 0} onClick={() => save(changed, new Set())} className={btnPrimary}>Save and publish · ಉಳಿಸಿ ಮತ್ತು ಪ್ರಕಟಿಸಿ ({changed.length})</button>
            <button disabled={busy || changed.length === 0} onClick={load} className={btnGhost}>Discard changes</button>
          </div>
        </>
      )}

      {flagged && (
        <div role="dialog" aria-modal="true" aria-label="Check these prices" className="fixed inset-0 z-50 bg-black/40 flex items-end sm:items-center justify-center p-2">
          <div className="bg-white rounded-xl w-full max-w-lg max-h-[90vh] overflow-auto p-4 space-y-3">
            <h3 className="text-lg font-bold text-[#1B4332]">Check these prices · ಈ ಬೆಲೆಗಳನ್ನು ಪರಿಶೀಲಿಸಿ</h3>
            <p className="text-xs text-gray-600">These look unusual. Tick each one you have checked. Unticked rows are not published. ಪರಿಶೀಲಿಸಿದ ಬೆಲೆಗಳನ್ನು ಮಾತ್ರ ಟಿಕ್ ಮಾಡಿ.</p>
            {flagged.map((f, i) => {
              const e = draftFor(f.item);
              return (
                <label key={f.item.commodity_id} className="block border rounded-lg p-3 text-sm">
                  <span className="flex items-start gap-2">
                    <input type="checkbox" className="mt-1 h-5 w-5" checked={f.ok} onChange={(ev) => setFlagged(flagged.map((x, j) => j === i ? { ...x, ok: ev.target.checked } : x))} />
                    <span>
                      <b>{f.item.name}{f.item.name_kn ? ` · ${f.item.name_kn}` : ''}</b>: ₹{e.min} / ₹{e.modal} / ₹{e.max} per {e.unit}
                      {f.warnings.map((w) => <span key={w.code} className="block text-xs text-amber-800">{w.message}<br />{w.message_kn}</span>)}
                    </span>
                  </span>
                </label>
              );
            })}
            <div className="flex flex-wrap gap-2">
              <button className={btnPrimary} disabled={busy || !flagged.some((f) => f.ok)} onClick={() => { const ok = flagged.filter((f) => f.ok); setFlagged(null); save(ok.map((f) => f.item), new Set(ok.map((f) => f.item.commodity_id))); }}>Publish ticked rows ({flagged.filter((f) => f.ok).length})</button>
              <button className={btnGhost} onClick={() => setFlagged(null)}>Go back and fix · ಹಿಂದೆ ಹೋಗಿ</button>
            </div>
          </div>
        </div>
      )}

      {history && (
        <div className="border rounded-lg p-3 space-y-2 bg-gray-50">
          <div className="flex justify-between items-center"><h3 className="font-bold text-sm">History: {history.price.commodity} · {history.price.market} · {history.price.date}</h3><button className="text-xs underline" onClick={() => setHistory(null)}>Close</button></div>
          <ul className="text-xs space-y-1">
            {history.versions.map((v: any) => (
              <li key={v.version_no} className="flex flex-wrap items-center justify-between gap-2 border-b pb-1">
                <span>v{v.version_no} · {v.action.replace(/_/g, ' ')} · {v.new?.modal_price != null ? `₹${v.new.min_price}/${v.new.modal_price}/${v.new.max_price}` : ''} · {v.at ? new Date(v.at).toLocaleString() : ''} · {v.screen || 'n/a'}{v.reason ? ` · ${v.reason}` : ''}</span>
                {role === 'super_admin' && v.new?.modal_price != null && <button className="underline text-[#2D6A4F]" disabled={history.reason.trim().length < 3} onClick={() => restore(v.version_no)}>Restore</button>}
              </li>
            ))}
          </ul>
          {role === 'super_admin' && (
            <div className="flex flex-wrap gap-2 items-center">
              <input value={history.reason} onChange={(e) => setHistory({ ...history, reason: e.target.value })} placeholder="Reason (needed to restore or delete)" className={`${input} max-w-xs`} />
              <button className={`${btn} border border-red-300 text-red-700`} disabled={history.reason.trim().length < 3} onClick={removeEntry}>Delete wrong entry</button>
            </div>
          )}
          <p className="text-[11px] text-gray-500">Restoring or deleting is for the Super Admin only. Nothing is ever erased from this list.</p>
        </div>
      )}
    </div>
  );
}

// ───────────────────────────── commodity requests ─────────────────────────────

function Requests({ role }: { role: string }) {
  const isSuper = role === 'super_admin';
  const [items, setItems] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [f, setF] = useState({ name_en: '', name_kn: '', category: 'vegetable', default_unit: 'kg', note: '' });
  const [kn, setKn] = useState<Record<string, string>>({});
  const load = () => api('/commodity-requests').then((d) => setItems(d.items)).catch((e) => setMsg({ ok: false, text: e.message }));
  useEffect(() => { load(); }, []);
  return (
    <div className={box}>
      <h2 className="text-lg font-bold text-[#1B4332]">Commodity requests · ಹೊಸ ಬೆಳೆ ವಿನಂತಿ</h2>
      <p className="text-xs text-gray-600">Only the Super Admin adds new crops. Ask here and they will approve or decline.</p>
      <Msg m={msg} />
      {!isSuper && (
        <div className="grid gap-2 sm:grid-cols-2">
          <input className={input} placeholder="Name in English" value={f.name_en} onChange={(e) => setF({ ...f, name_en: e.target.value })} />
          <input className={input} placeholder="ಕನ್ನಡ ಹೆಸರು (optional)" value={f.name_kn} onChange={(e) => setF({ ...f, name_kn: e.target.value })} />
          <select className={input} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
          <select className={input} value={f.default_unit} onChange={(e) => setF({ ...f, default_unit: e.target.value })}><option>kg</option><option>quintal</option></select>
          <input className={`${input} sm:col-span-2`} placeholder="Note (optional)" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
          <button className={btnPrimary} disabled={f.name_en.trim().length < 2}
            onClick={() => post('/commodity-requests', f).then(() => { setMsg({ ok: true, text: 'Request sent to the Super Admin.' }); setF({ ...f, name_en: '', name_kn: '', note: '' }); load(); }).catch((e) => setMsg({ ok: false, text: e.message }))}>Send request</button>
        </div>
      )}
      <ul className="space-y-2">
        {items.map((r) => (
          <li key={r.id} className="border rounded-lg p-3 text-sm flex flex-wrap items-center justify-between gap-2">
            <span><b>{r.name_en}</b>{r.name_kn ? ` · ${r.name_kn}` : ''} · {r.category} · {r.default_unit} · <i>{r.status}</i>{r.decision_note ? ` · ${r.decision_note}` : ''}</span>
            {isSuper && r.status === 'pending' && (
              <span className="flex gap-1 items-center">
                <input className="border rounded px-2 py-1 text-xs w-32" placeholder="ಕನ್ನಡ ಹೆಸರು" value={kn[r.id] ?? r.name_kn ?? ''} onChange={(e) => setKn({ ...kn, [r.id]: e.target.value })} />
                <button className={btnPrimary} onClick={() => post(`/commodity-requests/${r.id}/decide`, { approve: true, name_kn: kn[r.id] ?? r.name_kn }).then(load).catch((e) => setMsg({ ok: false, text: e.message }))}>Approve</button>
                <button className={btnGhost} onClick={() => post(`/commodity-requests/${r.id}/decide`, { approve: false, note: 'Declined' }).then(load).catch((e) => setMsg({ ok: false, text: e.message }))}>Decline</button>
              </span>
            )}
          </li>
        ))}
        {items.length === 0 && <li className="text-sm text-gray-500">No requests.</li>}
      </ul>
    </div>
  );
}

// ───────────────────────────── structure (Super Admin) ─────────────────────────────

function Structure() {
  const [cat, setCat] = useState<any>(null);
  const [staff, setStaff] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [m, setM] = useState({ state: 'Karnataka', district: '', name: '', name_kn: '' });
  const [c, setC] = useState({ name: '', name_kn: '', category: 'vegetable', default_unit: 'kg' });
  const [sel, setSel] = useState<Record<string, string[]>>({});
  const load = () => {
    api('/catalogue').then(setCat).catch((e) => setMsg({ ok: false, text: e.message }));
    api('/staff').then((d) => setStaff(d.items)).catch(() => undefined);
  };
  useEffect(() => { load(); }, []);
  const ok = (text: string) => { setMsg({ ok: true, text }); load(); };
  const fail = (e: any) => setMsg({ ok: false, text: e.message });
  return (
    <div className="space-y-4">
      <Msg m={msg} />
      <div className={box}>
        <h2 className="text-lg font-bold text-[#1B4332]">Add a market · ಮಾರುಕಟ್ಟೆ ಸೇರಿಸಿ</h2>
        <div className="grid gap-2 sm:grid-cols-4">
          <input className={input} placeholder="State" value={m.state} onChange={(e) => setM({ ...m, state: e.target.value })} />
          <input className={input} placeholder="District" value={m.district} onChange={(e) => setM({ ...m, district: e.target.value })} />
          <input className={input} placeholder="Market name (APMC)" value={m.name} onChange={(e) => setM({ ...m, name: e.target.value })} />
          <input className={input} placeholder="ಕನ್ನಡ ಹೆಸರು" value={m.name_kn} onChange={(e) => setM({ ...m, name_kn: e.target.value })} />
        </div>
        <button className={btnPrimary} onClick={() => post('/structure/markets', m).then(() => { setM({ ...m, name: '', name_kn: '' }); ok('Market added.'); }).catch(fail)}>Add market</button>
        <div className="max-h-64 overflow-auto border rounded-lg divide-y">
          {(cat?.markets || []).map((x: any) => (
            <MarketRow key={x.id} m={x} onSaved={() => ok('Saved.')} onError={fail} />
          ))}
        </div>
      </div>

      <div className={box}>
        <h2 className="text-lg font-bold text-[#1B4332]">Add a commodity · ಬೆಳೆ ಸೇರಿಸಿ</h2>
        <div className="grid gap-2 sm:grid-cols-4">
          <input className={input} placeholder="Name in English" value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} />
          <input className={input} placeholder="ಕನ್ನಡ ಹೆಸರು" value={c.name_kn} onChange={(e) => setC({ ...c, name_kn: e.target.value })} />
          <select className={input} value={c.category} onChange={(e) => setC({ ...c, category: e.target.value })}>{CATEGORIES.map((x) => <option key={x}>{x}</option>)}</select>
          <select className={input} value={c.default_unit} onChange={(e) => setC({ ...c, default_unit: e.target.value })}><option>kg</option><option>quintal</option></select>
        </div>
        <button className={btnPrimary} onClick={() => post('/structure/commodities', c).then(() => { setC({ ...c, name: '', name_kn: '' }); ok('Commodity added.'); }).catch(fail)}>Add commodity</button>
        <div className="max-h-64 overflow-auto border rounded-lg divide-y">
          {(cat?.commodities || []).map((x: any) => <CommodityRow key={x.id} c={x} onSaved={() => ok('Saved.')} onError={fail} />)}
        </div>
      </div>

      <div className={box}>
        <h2 className="text-lg font-bold text-[#1B4332]">Staff limits · ಸಿಬ್ಬಂದಿ ಮಿತಿ</h2>
        <p className="text-xs text-gray-600">A staff member with no limit can edit every market. Tick districts to limit them.</p>
        {staff.length === 0 && <p className="text-sm text-gray-500">No admin or staff accounts found.</p>}
        {staff.map((s) => {
          const districts: string[] = sel[s.user_id] ?? s.districts;
          const all: string[] = cat?.districts || [];
          return (
            <div key={s.user_id} className="border rounded-lg p-3 text-sm space-y-2">
              <div className="font-semibold">{s.name} <span className="text-xs text-gray-500">({s.role})</span> {s.limited ? <span className="text-xs px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">Limited</span> : <span className="text-xs px-2 py-0.5 rounded-full bg-gray-100">All markets</span>}</div>
              <div className="flex flex-wrap gap-2">
                {all.map((d) => (
                  <label key={d} className="text-xs flex items-center gap-1 border rounded-full px-2 py-1">
                    <input type="checkbox" checked={districts.includes(d)} onChange={(e) => setSel({ ...sel, [s.user_id]: e.target.checked ? [...districts, d] : districts.filter((x) => x !== d) })} /> {d}
                  </label>
                ))}
              </div>
              <button className={btnPrimary} onClick={() => put(`/scopes/${s.user_id}`, { states: s.states, market_ids: s.market_ids, districts }).then(() => ok('Limit saved.')).catch(fail)}>Save limit</button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function MarketRow({ m, onSaved, onError }: { m: any; onSaved: () => void; onError: (e: any) => void }) {
  const [name, setName] = useState(m.market_name);
  const [kn, setKn] = useState(m.name_kn || '');
  return (
    <div className="p-2 flex flex-wrap gap-2 items-center text-sm">
      <span className="text-xs text-gray-500 w-28 truncate">{m.district}</span>
      <input className={`${input} flex-1 min-w-[140px]`} value={name} onChange={(e) => setName(e.target.value)} aria-label="Market name" />
      <input className={`${input} flex-1 min-w-[120px]`} value={kn} placeholder="ಕನ್ನಡ" onChange={(e) => setKn(e.target.value)} aria-label="Kannada name" />
      <button className={btnGhost} onClick={() => patch(`/structure/markets/${m.id}`, { name, name_kn: kn }).then(onSaved).catch(onError)}>Save</button>
      <button className={btnGhost} onClick={() => patch(`/structure/markets/${m.id}`, { is_active: false }).then(onSaved).catch(onError)}>Hide</button>
    </div>
  );
}

function CommodityRow({ c, onSaved, onError }: { c: any; onSaved: () => void; onError: (e: any) => void }) {
  const [name, setName] = useState(c.canonical_name);
  const [kn, setKn] = useState(c.name_kn || '');
  return (
    <div className="p-2 flex flex-wrap gap-2 items-center text-sm">
      <input className={`${input} flex-1 min-w-[140px]`} value={name} onChange={(e) => setName(e.target.value)} aria-label="Commodity name" />
      <input className={`${input} flex-1 min-w-[120px]`} value={kn} placeholder="ಕನ್ನಡ" onChange={(e) => setKn(e.target.value)} aria-label="Kannada name" />
      <button className={btnGhost} onClick={() => patch(`/structure/commodities/${c.id}`, { name, name_kn: kn }).then(onSaved).catch(onError)}>Save</button>
    </div>
  );
}

// ───────────────────────────── PDF rate sheet (admin only, preview first) ─────────────────────────────
type PdfRow = { line: number; source_text: string; commodity_id: string; commodity: string; name_kn: string | null; unit: string; min_price: number | null; modal_price: number | null; max_price: number | null; ready: boolean; notes: string[]; use: boolean; confirm: boolean; result?: RowResult };

function PdfImport({ date, setDate }: { date: string; setDate: (d: string) => void }) {
  const [markets, setMarkets] = useState<BoardMarket[]>([]);
  const [marketId, setMarketId] = useState('');
  const [rows, setRows] = useState<PdfRow[]>([]);
  const [unmatched, setUnmatched] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { api(`/status-board?price_date=${date}`).then((d) => setMarkets(d.markets.filter((m: BoardMarket) => m.can_edit))).catch(() => undefined); }, [date]);

  async function upload(file: File | undefined) {
    if (!file) return;
    setBusy(true); setMsg(null); setRows([]); setUnmatched([]);
    try {
      const fd = new FormData(); fd.append('file', file);
      const d = await api('/pdf/preview', { method: 'POST', body: fd });
      setRows(d.rows.map((r: any) => ({ ...r, use: r.ready, confirm: false })));
      setUnmatched(d.unmatched_lines || []);
      setMsg({ ok: true, text: `${d.rows.length} crops matched (${d.ready} look complete, ${d.needs_review} need a look). Nothing is saved yet. ಇನ್ನೂ ಏನೂ ಉಳಿಸಿಲ್ಲ.` });
    } catch (e: any) { setMsg({ ok: false, text: e.message }); } finally { setBusy(false); }
  }
  const edit = (i: number, k: 'min_price' | 'modal_price' | 'max_price', v: string) => setRows((rs) => rs.map((r, j) => j === i ? { ...r, [k]: v === '' ? null : Number(v), use: true } : r));

  async function publish() {
    const chosen = rows.filter((r) => r.use);
    if (!marketId) { setMsg({ ok: false, text: 'Choose the market first. ಮೊದಲು ಮಾರುಕಟ್ಟೆ ಆಯ್ಕೆಮಾಡಿ.' }); return; }
    if (!chosen.length) { setMsg({ ok: false, text: 'Tick at least one row. ಕನಿಷ್ಠ ಒಂದು ಸಾಲನ್ನು ಟಿಕ್ ಮಾಡಿ.' }); return; }
    setBusy(true); setMsg(null);
    try {
      const body = { market_id: marketId, price_date: date, source_name: 'PDF rate sheet', source_screen: 'pdf',
        rows: chosen.map((r) => ({ commodity_id: r.commodity_id, unit: r.unit, min_price: r.min_price, modal_price: r.modal_price, max_price: r.max_price, confirm: r.confirm })) };
      const r = await post('/prices/publish', body);
      const byId = new Map<string, RowResult>(r.results.map((x: RowResult) => [x.commodity_id, x]));
      setRows((rs) => rs.map((x) => (byId.has(x.commodity_id) && x.use ? { ...x, result: byId.get(x.commodity_id) } : x)));
      const waiting = r.results.filter((x: RowResult) => x.status === 'needs_confirmation').length;
      setMsg({ ok: r.errors === 0 && waiting === 0, text: `${r.saved} saved and live · ${waiting} need your confirmation (tick Confirm, then publish again) · ${r.errors} with errors (not saved)` });
    } catch (e: any) { setMsg({ ok: false, text: e.message }); } finally { setBusy(false); }
  }

  return (
    <div className={box}>
      <h3 className="font-bold text-[#1B4332]">PDF rate sheet · PDF ದರ ಪಟ್ಟಿ</h3>
      <p className="text-xs text-gray-600">Admin only. The PDF is read into a preview and is not stored. Only crops already in your list are matched; nothing is published until you check the rows and press Publish. Picture-only (scanned) PDFs cannot be read. ನೀವು ಪರಿಶೀಲಿಸಿ ಪ್ರಕಟಿಸುವವರೆಗೆ ಏನೂ ಪ್ರಕಟವಾಗುವುದಿಲ್ಲ.</p>
      <div className="grid sm:grid-cols-3 gap-2">
        <select className={input} value={marketId} onChange={(e) => setMarketId(e.target.value)} aria-label="Market">
          <option value="">Choose market · ಮಾರುಕಟ್ಟೆ</option>
          {markets.map((m) => <option key={m.market_id} value={m.market_id}>{m.market} ({m.district})</option>)}
        </select>
        <input type="date" className={input} value={date} max={today()} onChange={(e) => setDate(e.target.value)} aria-label="Price date" />
        <input type="file" accept="application/pdf,.pdf" className={input} disabled={busy} onChange={(e) => upload(e.target.files?.[0])} aria-label="PDF file" />
      </div>
      <Msg m={msg} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-gray-500"><th className="p-1">Use</th><th className="p-1">Crop</th><th className="p-1">Min</th><th className="p-1">Modal</th><th className="p-1">Max</th><th className="p-1">Unit</th><th className="p-1">Check</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.commodity_id}-${r.line}`} className="border-t align-top">
                  <td className="p-1"><input type="checkbox" checked={r.use} onChange={(e) => setRows((rs) => rs.map((x, j) => j === i ? { ...x, use: e.target.checked } : x))} aria-label={`Use ${r.commodity}`} /></td>
                  <td className="p-1 min-w-[120px]"><div className="font-semibold">{r.commodity}</div><div className="text-gray-500">{r.name_kn}</div><div className="text-[10px] text-gray-400 truncate max-w-[220px]" title={r.source_text}>line {r.line}: {r.source_text}</div></td>
                  {(['min_price', 'modal_price', 'max_price'] as const).map((k) => (
                    <td key={k} className="p-1"><input inputMode="decimal" className={`${input} w-20`} value={r[k] ?? ''} onChange={(e) => edit(i, k, e.target.value)} aria-label={`${r.commodity} ${k}`} /></td>
                  ))}
                  <td className="p-1">{r.unit}</td>
                  <td className="p-1 min-w-[160px] space-y-1">
                    {r.notes.map((n) => <div key={n} className="text-amber-700">{n}</div>)}
                    {r.result?.status === 'saved' && <div className="text-emerald-700 font-semibold">Saved and live</div>}
                    {r.result?.errors.map((e) => <div key={e} className="text-red-700">{e}</div>)}
                    {r.result?.status === 'needs_confirmation' && (
                      <label className="block text-amber-800">{r.result.warnings.map((w) => <div key={w.code}>{w.message}<br />{w.message_kn}</div>)}
                        <input type="checkbox" checked={r.confirm} onChange={(e) => setRows((rs) => rs.map((x, j) => j === i ? { ...x, confirm: e.target.checked } : x))} /> I checked this price · ನಾನು ಪರಿಶೀಲಿಸಿದ್ದೇನೆ</label>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button disabled={busy} onClick={publish} className={`${btnPrimary} mt-3`}>Publish ticked rows · ಟಿಕ್ ಮಾಡಿದ ಸಾಲುಗಳನ್ನು ಪ್ರಕಟಿಸಿ</button>
        </div>
      )}
      {unmatched.length > 0 && (
        <details className="text-xs text-gray-600"><summary>{unmatched.length} lines with numbers did not match any crop in your list (ignored)</summary>
          <ul className="list-disc ml-5">{unmatched.map((u, i) => <li key={i}>{u}</li>)}</ul>
          <p>If a crop is missing, ask the Super Admin to add it, then upload again.</p></details>
      )}
    </div>
  );
}

// ───────────────────────────── page ─────────────────────────────

export const MandiLivePrices: React.FC<{ role: string }> = ({ role }) => {
  const [view, setView] = useState<'board' | 'entry' | 'pdf' | 'requests' | 'structure'>('board');
  const [date, setDate] = useState(today());
  const [marketId, setMarketId] = useState('');
  const tabs: [typeof view, string][] = [['board', 'Status board · ಸ್ಥಿತಿ'], ['entry', 'Quick entry · ತ್ವರಿತ ಪ್ರವೇಶ'], ['requests', 'New crop requests'], ...(role === 'super_admin' || role === 'admin' ? [['pdf', 'PDF upload · PDF'] as [typeof view, string]] : []), ...(role === 'super_admin' ? [['structure', 'Structure & staff limits'] as [typeof view, string]] : [])];
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-bold text-[#1B4332]">Live prices · ಲೈವ್ ಬೆಲೆಗಳು</h2>
        <p className="text-xs text-gray-600">Prices you save here are live for farmers in the app and on the website straight away. ನೀವು ಉಳಿಸಿದ ಬೆಲೆಗಳು ರೈತರಿಗೆ ತಕ್ಷಣ ಕಾಣಿಸುತ್ತವೆ.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {tabs.map(([id, label]) => (
          <button key={id} onClick={() => setView(id)} className={`${btn} ${view === id ? 'bg-[#1B4332] text-white' : 'bg-white border border-gray-300 text-gray-700'}`}>{label}</button>
        ))}
      </div>
      {view === 'board' && <StatusBoard date={date} setDate={setDate} onEnter={(m) => { setMarketId(m.market_id); setView('entry'); }} />}
      {view === 'entry' && <QuickEntry role={role} date={date} setDate={setDate} marketId={marketId} setMarketId={setMarketId} />}
      {view === 'pdf' && (role === 'super_admin' || role === 'admin') && <PdfImport date={date} setDate={setDate} />}
      {view === 'requests' && <Requests role={role} />}
      {view === 'structure' && role === 'super_admin' && <Structure />}
    </div>
  );
};
