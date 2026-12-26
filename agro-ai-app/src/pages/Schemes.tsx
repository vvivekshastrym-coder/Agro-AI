import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { useEffect, useState } from "react";
import { listSchemes, reportSchemeOutdated, type Scheme } from "../lib/phase2Api";
import { useApp } from "../lib/AppContext";

/** Phase 2: the same scheme records the website shows, with the official link, the last check date and a
 * button to tell the team when something looks out of date. */
export default function Schemes() {
  const { profile } = useApp();
  const [items, setItems] = useState<Scheme[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [sent, setSent] = useState<Record<string, string>>({});

  useEffect(() => {
    listSchemes(profile?.state || undefined).then((r) => setItems(Array.isArray(r) ? r.map((x) => ({ ...x, key_highlights: x.key_highlights || [], required_documents: x.required_documents || [] })) : [])).catch((e) => setError(e.message));
  }, [profile?.state]);

  const [level, setLevel] = useState<"all" | "central" | "state">("all");
  const shown = items?.filter((s) => level === "all" || (level === "state" ? s.level === "state" : s.level !== "state"));

  async function report(s: Scheme) {
    const note = window.prompt(tr("What looks out of date? (optional)")) ?? null;
    if (note === null) return;
    try {
      await reportSchemeOutdated(s.slug, note);
      setSent((m) => ({ ...m, [s.id]: "Thank you. Our team will check the official page." }));
    } catch (e: any) {
      setSent((m) => ({ ...m, [s.id]: e.message }));
    }
  }

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:p-8">
      <PageHeader title={tr("Government Schemes")} />
      <div className="rounded-[18px] bg-forest p-4 text-cream">
        <p className="font-display text-[21px] font-bold leading-tight">{items ? tr("{n} schemes listed for your farm", items.length) : tr("Schemes for your farm")}</p>
        <p className="mt-1.5 text-xs opacity-90">{tr("The same list as the Agro AI website. Always confirm on the official page before you apply.")}</p>
      </div>
      <div className="flex gap-2">
        {([["all", "All"], ["central", "Central"], ["state", profile?.state || "State"]] as const).map(([id, label]) => (
          <button key={id} onClick={() => setLevel(id)} className={`pill ${level === id ? "!border-forest !bg-forest !text-white" : ""}`}>{tr(label)}</button>
        ))}
      </div>
      {error && <p className="text-sm text-red-700">{error}</p>}
      {!items && !error && <p className="text-sm text-ink-soft">{tr("Loading…")}</p>}
      {items && items.length === 0 && <p className="text-sm text-ink-soft">{tr("No schemes are listed for your state yet.")}</p>}
      {shown?.map((s) => (
        <article key={s.id} className="card">
          <button onClick={() => setOpen(open === s.id ? null : s.id)} className="text-left w-full">
            <div className="flex justify-between gap-2">
              <div className="font-semibold">{s.title}</div>
              <span className="text-[10px] rounded-full bg-leaf-pale px-2 py-1 h-fit">{s.level === "state" ? s.state || tr("State") : tr("Central")}</span>
            </div>
            <p className="text-sm mt-1">{s.benefit_summary}</p>
          </button>
          <p className="text-[11px] text-ink-soft mt-1">
            {s.last_verified_at ? tr("Checked by our team on {n}", new Date(s.last_verified_at).toLocaleDateString()) : tr("Not yet checked by our team")}
          </p>
          {s.needs_recheck && s.last_verified_at && <p className="mt-1 rounded-xl bg-saffron-pale p-2 text-xs text-[#6E430A]">{s.recheck_note || tr("Details may have changed.")}{" "}{tr("Please check the official page.")}</p>}
          {open === s.id && <div className="mt-2 text-sm space-y-2">
            <p>{s.short_description}</p>
            {!!s.key_highlights.length && <ul className="list-disc pl-5">{s.key_highlights.map((h, i) => <li key={i}>{h}</li>)}</ul>}
            {!!s.required_documents.length && <div><p className="text-xs font-semibold">{tr("Documents usually needed")}</p><ul className="list-disc pl-5">{s.required_documents.map((d, i) => <li key={i}>{d}</li>)}</ul></div>}
          </div>}
          <div className="mt-3 flex flex-wrap gap-2">
            <a href={s.official_source_url} target="_blank" rel="noopener noreferrer" className="rounded-full bg-forest text-white px-4 py-2 text-xs font-semibold">{tr("Check eligibility →")}</a>
            <button onClick={() => report(s)} className="rounded-full border border-line px-4 py-2 text-xs">{tr("Looks out of date?")}</button>
          </div>
          {sent[s.id] && <p className="mt-2 text-xs text-forest">{sent[s.id]}</p>}
          <p className="mt-2 text-[10px] text-ink-soft">{s.disclaimer}</p>
        </article>
      ))}
    </div>
  );
}
