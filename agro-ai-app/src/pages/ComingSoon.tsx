import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { apiUrl, getAccessToken } from "../lib/api";

type Feature = { key: string; title: string; desc: string };
type Consent = { text: string; version: string };

/** One shared screen for every feature that is not live yet. "Notify me" is optional and needs consent. */
export default function ComingSoon() {
  const { key = "" } = useParams();
  const [feature, setFeature] = useState<Feature | null>(null);
  const [consent, setConsent] = useState<Consent | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(apiUrl("/api/coming-soon"), { cache: "no-store" });
        const data = await res.json();
        if (!alive) return;
        setFeature((data.features as Feature[]).find((f) => f.key === key) || null);
        setConsent(data.consent);
        if (!(data.features as Feature[]).some((f) => f.key === key)) setLoadError(tr("This feature was not found."));
      } catch {
        if (alive) setLoadError(tr("Could not load details. Check your internet connection and try again."));
      }
      try {
        const token = await getAccessToken();
        if (!token) return;
        const res = await fetch(apiUrl("/api/coming-soon/mine"), { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
        if (res.ok && alive) setSubscribed(((await res.json()).subscribed as string[]).includes(key));
      } catch {
        /* not signed in or offline: the button still works later */
      }
    })();
    return () => {
      alive = false;
    };
  }, [key]);

  async function toggle(on: boolean) {
    setBusy(true);
    setMsg("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error(tr("Sign in with your phone or email to get notified."));
      const res = await fetch(apiUrl(`/api/coming-soon/${encodeURIComponent(key)}/notify`), {
        method: on ? "POST" : "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail?.error?.message || tr("Could not save. Please try again."));
      setSubscribed(on);
      setMsg(on ? tr("Done. We will tell you in the app when it is ready.") : tr("Turned off. You will not be notified."));
    } catch (e: any) {
      setMsg(e?.message || tr("Could not save. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-3.5 p-4 lg:py-8">
      <PageHeader title={tr("Coming soon")} />
      <p className="text-sm text-ink-soft">{tr("This service is being built. Turn on the alert and we will message you in the app when it is ready.")}</p>
      <div className="card">
        <div className="flex items-center gap-3">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-leaf-pale text-forest"><Icon name="leaf" size={24} /></span>
          <span className="flex-1">
            <span className="block text-base font-semibold">{feature?.title || (loadError ? tr("Coming soon") : tr("Loading…"))}</span>
            {feature && <span className="text-xs text-ink-soft">{feature.desc}</span>}
          </span>
          <span className="rounded-lg bg-[#F4ECDA] px-2 py-0.5 text-[11px] font-bold text-ink-soft">{tr("Soon")}</span>
        </div>
        {loadError && <p className="text-sm text-red-700 mt-3">{loadError}</p>}

        {feature && consent && (
          <div className="mt-5 border-t border-line pt-4">
            {subscribed ? (
              <button
                disabled={busy}
                onClick={() => toggle(false)}
                className="btn-outline"
              >
                {tr("You will be notified · Turn off")}
              </button>
            ) : (
              <>
                <label className="flex items-start gap-2 text-xs text-ink-soft">
                  <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-0.5" />
                  <span>{consent.text}</span>
                </label>
                <button
                  disabled={!agreed || busy}
                  onClick={() => toggle(true)}
                  className="btn-primary mt-3"
                >
                  {tr("Tell me when it is ready")}
                </button>
              </>
            )}
            {msg && (
              <p role="status" className="text-xs text-ink-soft mt-2 text-center">
                {msg}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
