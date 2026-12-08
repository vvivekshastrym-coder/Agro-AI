import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { apiUrl, getAccessToken } from "../lib/api";

type Feature = { key: string; title: string; desc: string };
type Consent = { text: string; version: string };

/** One shared screen for every feature that is not live yet. "Notify me" is optional and needs consent. */
export default function ComingSoon() {
  const { key = "" } = useParams();
  const navigate = useNavigate();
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
        if (!(data.features as Feature[]).some((f) => f.key === key)) setLoadError("This feature was not found.");
      } catch {
        if (alive) setLoadError("Could not load details. Check your internet connection and try again.");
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
      if (!token) throw new Error("Sign in with your phone or email to get notified.");
      const res = await fetch(apiUrl(`/api/coming-soon/${encodeURIComponent(key)}/notify`), {
        method: on ? "POST" : "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail?.error?.message || "Could not save. Please try again.");
      setSubscribed(on);
      setMsg(on ? "Done. We will tell you in the app when it is ready." : "Turned off. You will not be notified.");
    } catch (e: any) {
      setMsg(e?.message || "Could not save. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-4 p-4 lg:py-8">
      <button onClick={() => navigate(-1)} className="w-fit text-sm text-ink-soft">
        ← Back
      </button>
      <div className="bg-white rounded-3xl p-5 shadow-soft border border-line">
        <span className="bg-saffron-pale text-[#8A4E0F] text-[11px] font-bold px-2 py-0.5 rounded-full">Coming soon</span>
        <h2 className="text-xl font-semibold text-forest mt-3">{feature?.title || (loadError ? "Coming soon" : "Loading…")}</h2>
        {feature && <p className="text-sm text-ink-soft mt-2">{feature.desc}</p>}
        <p className="text-sm text-ink-soft mt-2">
          This is not available yet. Nothing on this screen uses live data.
        </p>
        {loadError && <p className="text-sm text-red-700 mt-3">{loadError}</p>}

        {feature && consent && (
          <div className="mt-5 border-t border-line pt-4">
            {subscribed ? (
              <button
                disabled={busy}
                onClick={() => toggle(false)}
                className="w-full rounded-full border border-forest text-forest py-2.5 text-sm font-semibold disabled:opacity-50"
              >
                ✔ You will be notified · Turn off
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
                  className="mt-3 w-full bg-forest text-white rounded-full py-2.5 text-sm font-semibold disabled:opacity-50"
                >
                  🔔 Notify me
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
