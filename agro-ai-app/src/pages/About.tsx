import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { AgroLogo } from "../components/AgroLogo";
import { API_BASE_URL } from "../lib/api";
import { useEffect, useState } from "react";
import { getAboutPage, type ContentPage } from "../lib/phase2Api";
import { useApp } from "../lib/AppContext";

/** Phase 2: About Agro AI. The text comes from the admin panel; nothing shows until the team publishes it. */
export default function About() {
  const { language } = useApp();
  const [page, setPage] = useState<ContentPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const locale = (language || "en").toLowerCase().split("-")[0];

  useEffect(() => {
    getAboutPage(locale).then(setPage).catch((e) => setError(e.message));
  }, [locale]);

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:p-8">
      <PageHeader title={tr("About Agro AI")} />
      <div className="flex flex-col items-center gap-1.5 py-2 text-center">
        <AgroLogo className="h-24 w-24 rounded-full bg-white object-cover" />
        <h2 className="page-title">{page?.available && page.title ? page.title : "Agro AI"}</h2>
        <p className="text-sm text-ink-soft">{tr("Building Bharat's Smart Farming OS")}</p>
      </div>
      <div className="card">
        {error && <p className="text-sm text-red-700">{error}</p>}
        {!page && !error && <p className="text-sm text-ink-soft">{tr("Loading…")}</p>}
        {page && !page.available && <p className="text-sm text-ink-soft">{tr("Agro AI helps farmers in India check crop health from a photo, see weather and mandi prices, find government schemes, buy and sell farm produce, and book transport for their harvest. AI answers are estimates and can be wrong.")}</p>}
        {page?.available && <>
          <div className="text-sm whitespace-pre-line leading-relaxed">{page.body}</div>
          {page.updated_at && <p className="mt-3 text-[11px] text-ink-soft">{tr("Updated")}{" "}{new Date(page.updated_at).toLocaleDateString()}</p>}
        </>}
      </div>
      <div className="card divide-y divide-line !py-1">
        {[{ path: "/terms", label: "Terms of use", sub: "Read how Agro AI works" }, { path: "/privacy", label: "Privacy policy", sub: "How we keep your data safe" }].map((row) => (
          <a key={row.path} href={`${API_BASE_URL}${row.path}`} target="_blank" rel="noopener noreferrer" className="flex min-h-[64px] items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-saffron-pale text-forest"><Icon name="shield" /></span>
            <span className="flex-1">
              <span className="block text-sm font-semibold">{tr(row.label)}</span>
              <span className="text-xs text-ink-soft">{tr(row.sub)}</span>
            </span>
            <Icon name="chevron" size={18} className="text-ink-soft" />
          </a>
        ))}
      </div>
      <p className="text-center text-xs text-ink-soft">agroai.live</p>
    </div>
  );
}
