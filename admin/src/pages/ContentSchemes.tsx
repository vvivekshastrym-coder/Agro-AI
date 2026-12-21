import React, { useEffect, useState } from 'react';
import { adminFetch } from '../lib/api';
import { useAdminAuth } from '../context/AdminAuthContext';

/** Phase 2: schemes checked against their official pages, farmers' "out of date" reports, and the
 * About Us text (drafted by content staff, published by Admin or Super Admin). */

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

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

type Tab = 'schemes' | 'reports' | 'about';
const LOCALE_NAMES: Record<string, string> = { en: 'English', kn: 'Kannada', hi: 'Hindi' };

const ContentSchemes: React.FC = () => {
  const { profile } = useAdminAuth();
  const role = profile?.role || 'staff';
  const canPublish = role === 'super_admin' || role === 'admin';
  const canEdit = role !== 'analyst';
  const [tab, setTab] = useState<Tab>('schemes');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [schemes, setSchemes] = useState<any[]>([]);
  const [due, setDue] = useState(0);
  const [links, setLinks] = useState<Record<string, string>>({});
  const [reports, setReports] = useState<any[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [pages, setPages] = useState<any[]>([]);
  const [drafts, setDrafts] = useState<Record<string, { title: string; body: string }>>({});

  const ok = (text: string) => setMsg({ ok: true, text });
  const fail = (e: any) => setMsg({ ok: false, text: e.message || String(e) });

  const loadSchemes = () => apiJson('/api/admin/content/schemes').then((d) => { setSchemes(d.items); setDue(d.due_for_recheck); }).catch(fail);
  const loadReports = () => apiJson('/api/admin/content/scheme-reports?status=open').then((d) => setReports(d.items)).catch(fail);
  const loadPages = () => apiJson('/api/admin/content/pages/about').then((d) => {
    setPages(d.locales);
    setDrafts(Object.fromEntries(d.locales.map((p: any) => [p.locale, { title: p.draft_title || '', body: p.draft_body || '' }])));
  }).catch(fail);

  useEffect(() => {
    setMsg(null);
    if (tab === 'schemes') loadSchemes();
    if (tab === 'reports') loadReports();
    if (tab === 'about') loadPages();
  }, [tab]);

  async function verify(s: any) {
    const url = (links[s.id] ?? s.official_source_url ?? '').trim();
    try {
      await apiJson(`/api/admin/content/schemes/${s.id}/verify`, json('POST', { official_source_url: url }));
      ok(`Marked "${s.title}" as checked today.`);
      loadSchemes();
    } catch (e) { fail(e); }
  }

  async function toggleActive(s: any) {
    const reason = window.prompt(s.is_active ? 'Why hide this scheme? (e.g. scheme ended)' : 'Why show this scheme again?');
    if (!reason) return;
    try {
      await apiJson(`/api/admin/content/schemes/${s.id}/active`, json('POST', { is_active: !s.is_active, reason }));
      ok(s.is_active ? 'Scheme hidden from farmers.' : 'Scheme shown to farmers.');
      loadSchemes();
    } catch (e) { fail(e); }
  }

  async function resolve(r: any, status: 'resolved' | 'dismissed') {
    const note = (notes[r.id] || '').trim();
    if (note.length < 3) { setMsg({ ok: false, text: 'Write what you checked or changed.' }); return; }
    try {
      await apiJson(`/api/admin/content/scheme-reports/${r.id}/resolve`, json('POST', { status, note }));
      ok('Report closed.');
      loadReports();
    } catch (e) { fail(e); }
  }

  async function saveDraft(locale: string) {
    try {
      await apiJson(`/api/admin/content/pages/about/${locale}`, json('PUT', drafts[locale]));
      ok(`${LOCALE_NAMES[locale]} draft saved. Farmers do not see it until it is published.`);
      loadPages();
    } catch (e) { fail(e); }
  }

  async function publish(locale: string, un = false) {
    try {
      await apiJson(`/api/admin/content/pages/about/${locale}/${un ? 'unpublish' : 'publish'}`, { method: 'POST' });
      ok(un ? 'Unpublished.' : 'Published to the website and the app.');
      loadPages();
    } catch (e) { fail(e); }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-[#1B4332]">Content &amp; Schemes</h1>
        <p className="text-sm text-gray-600">Farmers see the same schemes and About text on the website and in the app.</p>
      </div>
      <div className="flex gap-2 border-b border-gray-200 pb-3">
        {([['schemes', `Schemes${due ? ` (${due} to recheck)` : ''}`], ['reports', 'Out-of-date reports'], ['about', 'About Us']] as [Tab, string][]).map(([id, label]) => (
          <button key={id} onClick={() => setTab(id)} className={`px-3 py-2 rounded-lg text-xs font-semibold ${tab === id ? 'bg-[#2D6A4F] text-white' : 'bg-white border border-gray-200'}`}>{label}</button>
        ))}
      </div>
      {msg && <div className={`p-3 rounded-lg text-sm ${msg.ok ? 'bg-emerald-50 text-emerald-800 border border-emerald-200' : 'bg-red-50 text-red-800 border border-red-200'}`}>{msg.text}</div>}

      {tab === 'schemes' && (
        <div className="bg-white p-5 rounded-xl border border-gray-200 space-y-3">
          <p className="text-xs text-gray-600">Open the official page, compare the details, then record the link. Farmers see "checked on" with the date; after 90 days they are told to recheck.</p>
          {schemes.map((s) => (
            <div key={s.id} className={`border rounded p-3 text-xs space-y-2 ${s.is_active ? '' : 'opacity-60'}`}>
              <div className="flex justify-between gap-2 flex-wrap">
                <div>
                  <div className="font-semibold text-sm">{s.title}</div>
                  <div className="text-gray-500">
                    {s.level === 'state' ? s.state : 'Central'} · {s.last_verified_at ? `checked ${new Date(s.last_verified_at).toLocaleDateString()}` : 'never checked'}
                    {s.needs_recheck && s.is_active ? ' · due for recheck' : ''}{s.open_reports ? ` · ${s.open_reports} open report(s)` : ''}{s.is_active ? '' : ' · hidden'}
                  </div>
                </div>
                {canPublish && <button onClick={() => toggleActive(s)} className="px-2.5 py-1 border rounded">{s.is_active ? 'Hide' : 'Show'}</button>}
              </div>
              {canEdit && (
                <div className="flex gap-2 flex-wrap items-center">
                  <input value={links[s.id] ?? s.official_source_url ?? ''} onChange={(e) => setLinks({ ...links, [s.id]: e.target.value })} placeholder="https://official page" className="border rounded px-2 py-1 flex-1 min-w-[260px]" />
                  <a href={links[s.id] ?? s.official_source_url} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">Open</a>
                  <button onClick={() => verify(s)} className="px-2.5 py-1 bg-[#2D6A4F] text-white rounded font-semibold">I checked it today</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === 'reports' && (
        <div className="bg-white p-5 rounded-xl border border-gray-200 space-y-3">
          {reports.length === 0 ? <p className="text-sm text-gray-500">No open reports.</p> : reports.map((r) => (
            <div key={r.id} className="border rounded p-3 text-xs space-y-2">
              <div className="font-semibold text-sm">{r.scheme_title}</div>
              <div className="text-gray-600">{r.note || 'No note given.'} · {r.from_signed_in_user ? 'signed-in farmer' : 'website visitor'} · {r.created_at ? new Date(r.created_at).toLocaleString() : ''}</div>
              {canEdit && (
                <div className="flex gap-2 flex-wrap">
                  <input value={notes[r.id] || ''} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} placeholder="What you checked or changed" className="border rounded px-2 py-1 flex-1 min-w-[240px]" />
                  <button onClick={() => resolve(r, 'resolved')} className="px-2.5 py-1 bg-[#2D6A4F] text-white rounded font-semibold">Resolved</button>
                  <button onClick={() => resolve(r, 'dismissed')} className="px-2.5 py-1 border rounded">Dismiss</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === 'about' && (
        <div className="space-y-4">
          <p className="text-xs text-gray-600">
            Write only facts about the company that you can stand behind. Nothing appears in the app until Admin or Super Admin publishes it.
            Kannada and Hindi fall back to English when they are not published.
          </p>
          {pages.map((p) => (
            <div key={p.locale} className="bg-white p-5 rounded-xl border border-gray-200 space-y-2 text-xs">
              <div className="flex justify-between">
                <div className="font-semibold text-sm">{LOCALE_NAMES[p.locale]}</div>
                <div className="text-gray-500">
                  {p.published_at ? `Published ${new Date(p.published_at).toLocaleString()}` : 'Not published'}
                  {p.has_unpublished_changes ? ' · draft has unpublished changes' : ''}
                </div>
              </div>
              <input disabled={!canEdit} value={drafts[p.locale]?.title || ''} onChange={(e) => setDrafts({ ...drafts, [p.locale]: { ...drafts[p.locale], title: e.target.value } })} placeholder="Title" className="w-full border rounded px-2.5 py-1.5 text-sm" />
              <textarea disabled={!canEdit} rows={8} value={drafts[p.locale]?.body || ''} onChange={(e) => setDrafts({ ...drafts, [p.locale]: { ...drafts[p.locale], body: e.target.value } })} placeholder="Text (plain text; blank lines start new paragraphs)" className="w-full border rounded px-2.5 py-1.5 text-sm" />
              <div className="flex gap-2">
                {canEdit && <button onClick={() => saveDraft(p.locale)} className="px-3 py-1.5 border rounded font-semibold">Save draft</button>}
                {canPublish && <button disabled={!p.draft_body} onClick={() => publish(p.locale)} className="px-3 py-1.5 bg-[#2D6A4F] text-white rounded font-semibold disabled:opacity-40">Publish</button>}
                {canPublish && p.published_at && <button onClick={() => publish(p.locale, true)} className="px-3 py-1.5 border border-red-300 text-red-700 rounded">Unpublish</button>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default ContentSchemes;
