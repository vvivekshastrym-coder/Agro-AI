import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useEffect, useState } from "react";
import { apiUrl, getAccessToken } from "../lib/api";
import { useApp } from "../lib/AppContext";

async function pestRequest(path: string, init?: RequestInit) {
  const token = await getAccessToken();
  const res = await fetch(apiUrl(path), {
    ...init,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = body?.detail?.error?.message;
    throw new Error(typeof msg === "string" ? msg : "");
  }
  return body;
}

interface Report {
  id: string;
  crop: string;
  symptom: string;
  village: string;
  created_at: string;
}

export default function PestRadar() {
  const { location, profile } = useApp();
  // Pest Radar defaults to the saved village from profile
  const initialVillage = profile?.village || location.split(",")[0].trim();

  const [village, setVillage] = useState(initialVillage);
  const [reports, setReports] = useState<Report[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [formOpen, setFormOpen] = useState(false);
  const [crop, setCrop] = useState("");
  const [symptom, setSymptom] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (profile?.village && profile.village !== village) {
      setVillage(profile.village);
    }
  }, [profile?.village]);

  async function scan(targetVillage?: string) {
    const v = targetVillage || village;
    setLoading(true);
    setError(null);
    try {
      if (v.trim().length < 2) {
        setReports([]);
        return;
      }
      const data = await pestRequest(`/api/pest-reports?village=${encodeURIComponent(v.trim())}`);
      setReports(data.reports || []);
    } catch {
      setError(tr("Could not load reports. Please try again."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    scan(village);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [village]);

  async function submitReport(e: React.FormEvent) {
    e.preventDefault();
    if (!crop.trim() || !symptom.trim() || !village.trim()) return;
    setSubmitting(true);
    try {
      await pestRequest("/api/pest-reports", {
        method: "POST",
        body: JSON.stringify({ crop: crop.trim(), symptom: symptom.trim(), village: village.trim() })
      });
      setCrop("");
      setSymptom("");
      setFormOpen(false);
      await scan(village);
    } catch (err) {
      setError((err as Error).message || tr("Could not submit report. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const riskLevel = reports.length >= 5 ? "High" : reports.length >= 2 ? "Medium" : "Low";
  const riskClass =
    riskLevel === "High" ? "bg-red-100 text-red-700" : riskLevel === "Medium" ? "bg-saffron-pale text-[#8A4E0F]" : "bg-leaf-pale text-forest";

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:p-8">
      <PageHeader title={tr("Pest Radar")} />

      <form onSubmit={(e) => { e.preventDefault(); scan(village); }} className="flex gap-2">
        <input value={village} onChange={(e) => setVillage(e.target.value)} aria-label={tr("Village name")} placeholder={tr("Village name")} className="field flex-1" />
        <button type="submit" disabled={loading} className="pill !border-forest !text-forest">{loading ? tr("Scanning…") : tr("Scan")}</button>
      </form>

      {error && <p className="text-sm text-red-700">{error}</p>}

      <div className="card">
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold">{tr("Risk today")}</span>
          <span className={`rounded-full px-3 py-1 text-xs font-bold ${riskClass}`}>{tr(riskLevel)}</span>
        </div>
        <p className="mt-1.5 text-sm text-ink-soft">{reports.length} report{reports.length === 1 ? "" : "s"} near {village || tr("your village")}{" "}{tr("in the last 14 days.")}</p>
      </div>

      <h2 className="section-title">{tr("Reported near you")}</h2>
      {reports.length === 0 && !loading && <p className="card text-sm text-ink-soft">{tr("No verified reports for this village yet — be the first to report.")}</p>}
      {reports.length > 0 && (
        <div className="card divide-y divide-line !py-1">
          {reports.map((r) => (
            <div key={r.id} className="flex items-center gap-3 py-3">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-saffron-pale text-[#8A4E0F]"><Icon name="bug" size={22} /></span>
              <span className="flex-1">
                <span className="block text-sm font-semibold">{r.symptom}</span>
                <span className="text-xs text-ink-soft">{r.crop} · {new Date(r.created_at).toLocaleDateString()}</span>
              </span>
            </div>
          ))}
        </div>
      )}

      {formOpen && (
        <form onSubmit={submitReport} className="card flex flex-col gap-2.5">
          <input value={crop} onChange={(e) => setCrop(e.target.value)} placeholder={tr("Crop (e.g. Tomato)")} required className="field" />
          <input value={symptom} onChange={(e) => setSymptom(e.target.value)} placeholder={tr("What are you seeing? (e.g. yellow leaf spots)")} required className="field" />
          <button type="submit" disabled={submitting} className="btn-primary">{submitting ? tr("Submitting…") : tr("Submit report")}</button>
        </form>
      )}

      <button onClick={() => setFormOpen((v) => !v)} className={formOpen ? "btn-outline" : "flex min-h-[52px] items-center justify-center gap-2 rounded-[14px] bg-saffron font-semibold text-ink"}>
        {formOpen ? tr("Cancel") : <><Icon name="camera" />{tr("Report a pest I found")}</>}
      </button>
    </div>
  );
}
