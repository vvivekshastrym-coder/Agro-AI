import { tr } from "../lib/tr";
import { useEffect, useRef, useState } from "react";
import ReportAnswer from "../components/ReportAnswer";
import { diagnoseLeaf, getDiagnosisQuota, type DiagnosisQuota, type LeafDiagnosisResult } from "../lib/ai";
import { useApp } from "../lib/AppContext";
import { Icon } from "../components/Icon";
import {
  deleteDiagnosis, exportDiagnosisHistory, flushDiagnosisQueue, getDiagnosisHistory, isNetworkError,
  queueDiagnosis, queuedDiagnosisCount, type DiagnosisHistoryItem,
} from "../lib/phase2Api";

const CROPS = ["", "Wheat", "Rice", "Cotton", "Tomato", "Ragi", "Maize", "Sugarcane", "Onion"];

export default function Diagnose() {
  const { language } = useApp();
  const fileRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [base64, setBase64] = useState<string | null>(null);
  const [mediaType, setMediaType] = useState("image/jpeg");
  const [cropHint, setCropHint] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<LeafDiagnosisResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [quota, setQuota] = useState<DiagnosisQuota | null>(null);
  const requestIdRef = useRef("");
  const lang = language?.toLowerCase().split("-")[0] || "en";
  const isKannada = lang === "kn";
  const isHindi = lang === "hi";
  const [history, setHistory] = useState<DiagnosisHistoryItem[] | null>(null);
  const [queued, setQueued] = useState(queuedDiagnosisCount());
  const [notice, setNotice] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  function loadHistory() {
    getDiagnosisHistory().then((r) => setHistory(r.items)).catch(() => setHistory(null));
  }
  useEffect(() => {
    getDiagnosisQuota().then(setQuota).catch(() => setQuota(null));
    loadHistory();
    const flush = () => flushDiagnosisQueue().then((done) => {
      setQueued(queuedDiagnosisCount());
      if (done.length) { loadHistory(); getDiagnosisQuota().then(setQuota).catch(() => undefined); }
    });
    flush();
    window.addEventListener("online", flush);
    return () => window.removeEventListener("online", flush);
  }, []);
  const copy = isKannada ? {
    title: "ಸಸ್ಯ ಆರೋಗ್ಯ ಪರಿಶೀಲನೆ", upload: "ನಿಜವಾದ ಸಸ್ಯ ಅಥವಾ ಎಲೆಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ತೆಗೆದುಕೊಳ್ಳಿ / ಅಪ್‌ಲೋಡ್ ಮಾಡಿ",
    ready: "ಫೋಟೋ ಸಿದ್ಧವಾಗಿದೆ — ಬೆಳೆ ಆಯ್ಕೆಮಾಡಿ ಪರಿಶೀಲಿಸಿ", crop: "ಬೆಳೆ (ಐಚ್ಛಿಕ)", analyze: "ಪರಿಶೀಲಿಸಿ", loading: "ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…",
    newPhoto: "ದಯವಿಟ್ಟು ನಿಜವಾದ ಸಸ್ಯ ಅಥವಾ ಬಾಧಿತ ಎಲೆಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ.", disease: "ಸಂಭಾವ್ಯ ಸಮಸ್ಯೆ", evidence: "ಚಿತ್ರದಲ್ಲಿ ಕಂಡ ಲಕ್ಷಣಗಳು",
    organic: "ಸಾವಯವ / ನೈಸರ್ಗಿಕ ಪರಿಹಾರ", chemical: "ರಾಸಾಯನಿಕ ಪರಿಹಾರ", prevention: "ತಡೆಗಟ್ಟುವಿಕೆ", noChemical: "ಈ ಸಮಸ್ಯೆಗೆ ರಾಸಾಯನಿಕ ಸಿಂಪಡಣೆ ಅಗತ್ಯವಿಲ್ಲ ಅಥವಾ ಖಚಿತವಾಗಿಲ್ಲ.",
    disclaimer: "ಒಂದು ಫೋಟೋ ಆಧಾರಿತ AI ಅಂದಾಜು; ತಜ್ಞರ ದೃಢೀಕರಣವಲ್ಲ. ಔಷಧಿ ಸಿಂಪಡಿಸುವ ಮೊದಲು ಕೃಷಿ ವಿಜ್ಞಾನ ಕೇಂದ್ರ ಅಥವಾ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.",
    history: "ನನ್ನ ಹಿಂದಿನ ಪರಿಶೀಲನೆಗಳು", noHistory: "ಇನ್ನೂ ಯಾವುದೇ ಪರಿಶೀಲನೆ ಇಲ್ಲ.", del: "ಅಳಿಸಿ", exportCsv: "ಡೌನ್‌ಲೋಡ್ (CSV)",
    confirmDelete: "ಈ ಪರಿಶೀಲನೆಯನ್ನು ಅಳಿಸಬೇಕೆ? ಇದು ವೆಬ್‌ಸೈಟ್‌ನಿಂದಲೂ ಅಳಿಸಲ್ಪಡುತ್ತದೆ.",
    queued: "ಸಂಪರ್ಕ ಇಲ್ಲ. ಫೋಟೋ ನಿಮ್ಮ ಫೋನ್‌ನಲ್ಲಿ ಉಳಿದಿದೆ; ಇಂಟರ್ನೆಟ್ ಬಂದಾಗ ಕಳುಹಿಸಲಾಗುತ್ತದೆ.",
    queueFull: "ಸಂಪರ್ಕ ಇಲ್ಲ, ಮತ್ತು 3 ಫೋಟೋಗಳು ಈಗಾಗಲೇ ಕಾಯುತ್ತಿವೆ. ಇಂಟರ್ನೆಟ್ ಬಂದ ನಂತರ ಪ್ರಯತ್ನಿಸಿ.",
    waiting: "ಫೋಟೋಗಳು ಕಳುಹಿಸಲು ಕಾಯುತ್ತಿವೆ"
  } : isHindi ? {
    title: "पौधे की सेहत जाँचें", upload: "असली पौधे या पत्ती की साफ़ फोटो लें / अपलोड करें",
    ready: "फोटो तैयार — फसल चुनें और जाँचें", crop: "फसल (वैकल्पिक)", analyze: "जाँचें", loading: "जाँच हो रही है…",
    newPhoto: "कृपया असली पौधे या प्रभावित पत्ती की साफ़ फोटो अपलोड करें.", disease: "संभावित समस्या", evidence: "फोटो में दिखे लक्षण",
    organic: "जैविक / प्राकृतिक उपचार", chemical: "रासायनिक उपचार", prevention: "बचाव", noChemical: "इस समस्या के लिए रासायनिक छिड़काव की ज़रूरत नहीं है या पक्का नहीं है।",
    disclaimer: "एक फोटो पर आधारित AI अनुमान; विशेषज्ञ से पुष्टि नहीं। छिड़काव से पहले कृषि विज्ञान केंद्र या कृषि अधिकारी से पूछें।",
    history: "मेरी पिछली जाँचें", noHistory: "अभी कोई जाँच नहीं।", del: "हटाएँ", exportCsv: "डाउनलोड (CSV)",
    confirmDelete: "यह जाँच हटाएँ? यह वेबसाइट से भी हट जाएगी।",
    queued: "इंटरनेट नहीं है। फोटो आपके फ़ोन में रखी है; इंटरनेट आने पर भेजी जाएगी।",
    queueFull: "इंटरनेट नहीं है और 3 फोटो पहले से इंतज़ार में हैं। इंटरनेट आने के बाद कोशिश करें।",
    waiting: "फोटो भेजने के लिए इंतज़ार में"
  } : {
    title: "Diagnose your crop", upload: "Upload or capture a photo",
    ready: "Photo ready — select the crop and analyze", crop: "Crop (optional)", analyze: "Analyze", loading: "Analyzing…",
    newPhoto: "Please upload a clear photograph of the actual plant or affected leaf.", disease: "Possible problem", evidence: "Visible symptoms",
    organic: "Organic / natural treatment", chemical: "Chemical (inorganic) treatment", prevention: "Prevention", noChemical: "No chemical spray is suggested for this problem, or the diagnosis is not certain enough.",
    disclaimer: "AI estimate from one photo; not an expert-confirmed diagnosis. Ask your Krishi Vigyan Kendra or agriculture officer before spraying.",
    history: "My past checks", noHistory: "No checks yet.", del: "Delete", exportCsv: "Download (CSV)",
    confirmDelete: "Delete this check? It is removed from the website too.",
    queued: "No connection. The photo is saved on your phone and will be sent when you are online.",
    queueFull: "No connection, and 3 photos are already waiting. Try again when you are online.",
    waiting: "photo(s) waiting to be sent"
  };

  function handleFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 10 * 1024 * 1024) {
      setError(isKannada ? "10 MB ಒಳಗಿನ JPG, PNG ಅಥವಾ WebP ಫೋಟೋ ಆಯ್ಕೆಮಾಡಿ." : isHindi ? "10 MB से छोटी JPG, PNG या WebP फोटो चुनें." : "Choose a JPG, PNG, or WebP photo under 10 MB.");
      e.target.value = "";
      return;
    }
    setMediaType(file.type);
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = reader.result as string;
      setPreview(dataUrl);
      setBase64(dataUrl.split(",")[1]);
      setResult(null);
      setError(null);
      requestIdRef.current = crypto.randomUUID();
    };
    reader.onerror = () => setError(copy.newPhoto);
    reader.readAsDataURL(file);
  }

  async function analyze() {
    if (!base64) return;
    setLoading(true);
    setError(null);
    try {
      if (!requestIdRef.current) requestIdRef.current = crypto.randomUUID();
      const res = await diagnoseLeaf(base64, mediaType, cropHint, lang, requestIdRef.current);
      setResult(res);
      if (res.quota) setQuota(res.quota);
      loadHistory();
    } catch (err: any) {
      if (isNetworkError(err)) {
        const saved = queueDiagnosis({ requestId: requestIdRef.current, base64, mediaType, cropHint, lang });
        setQueued(queuedDiagnosisCount());
        setNotice(saved ? copy.queued : copy.queueFull);
        return;
      }
      setError(err?.message || (isKannada ? "ಸೇವೆಯನ್ನು ಸಂಪರ್ಕಿಸಲು ಆಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ." : isHindi ? "सेवा उपलब्ध नहीं है। फिर कोशिश करें." : "Could not reach the diagnosis service. Please retry."));
    } finally {
      setLoading(false);
    }
  }

  const severityColor: Record<string, string> = {
    healthy: "bg-leaf-pale text-forest", mild: "bg-saffron-pale text-[#8A4E0F]",
    moderate: "bg-saffron-pale text-[#8A4E0F]", critical: "bg-red-100 text-red-700",
  };
  const diagnosisReady = result?.status === "ok" || result?.status === "moderate_confidence";

  return (
    <div className="p-4 flex flex-col gap-3.5 lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:p-8">
      <div className="lg:col-span-2">
        <h1 className="page-title">{copy.title}</h1>
        {lang !== "kn" && lang !== "hi" && <p className="mt-1.5 text-sm text-ink-soft">Take a clear, well-lit photo of the affected leaf or plant.</p>}
      </div>

      {quota && <section className="card !border-l-4 !border-l-forest lg:col-span-2" aria-live="polite">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold">{tr("Free Plan · Daily Allowance")}</p>
            <p className="text-xs text-ink-soft">{tr("{n} used · Resets at", `${quota.successful_diagnoses_used} / ${quota.daily_limit}`)} {new Date(quota.next_reset_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" })} IST</p>
          </div>
          <span className="shrink-0 rounded-full bg-leaf-pale px-3 py-1 text-xs font-bold text-forest">{tr("{n} left", quota.remaining_diagnoses)}</span>
        </div>
        {quota.remaining_diagnoses === 0 && <p className="mt-3 rounded-xl bg-saffron-pale p-3 text-sm text-[#6E430A]">You have completed all {quota.daily_limit} free diagnoses for today. Your daily diagnosis limit will reset at midnight IST. Please come back tomorrow.</p>}
      </section>}

      <div className="flex flex-col gap-3 lg:col-span-2">
        <button type="button" onClick={() => fileRef.current?.click()} className="flex min-h-[194px] flex-col items-center justify-center gap-2 rounded-[18px] border-2 border-dashed border-[#CFC4AA] bg-white p-5 text-center">
          {preview ? <img src={preview} alt="Selected plant photo" className="max-h-44 rounded-2xl" /> : <Icon name="camera" size={32} className="text-forest" />}
          <span className="text-[15px] font-semibold">{preview ? copy.ready : copy.upload}</span>
          {!preview && <span className="text-xs text-ink-soft">JPG, PNG or WebP, up to 10 MB</span>}
        </button>
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" onChange={handleFile} className="hidden" />

        <select aria-label={copy.crop} value={cropHint} onChange={(e) => setCropHint(e.target.value)} className="field">
          {CROPS.map((c) => <option key={c} value={c}>{c ? tr(c) : copy.crop}</option>)}
        </select>
        <button onClick={() => fileRef.current?.click()} className="btn-outline">
          <Icon name="image" />{preview ? tr("Change photo") : tr("Choose photo")}
        </button>
        <button onClick={analyze} disabled={!base64 || loading} className="btn-primary">
          {loading ? copy.loading : copy.analyze}
        </button>

        {(notice || queued > 0) && (
          <div className="mt-4 rounded-2xl bg-saffron-pale p-3 text-sm text-[#6E430A] lg:col-span-2" aria-live="polite">
            {notice && <p>{notice}</p>}
            {queued > 0 && <p className="text-xs mt-1">{queued} {copy.waiting}</p>}
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 lg:col-span-2">
            <p className="font-semibold">⚠️ {isKannada ? "ವಿಶ್ಲೇಷಣೆ ದೋಷ" : isHindi ? "विश्लेषण त्रुटि" : "Analysis Error"}</p>
            <p className="mt-1 text-xs text-red-600">{error}</p>
            <button
              onClick={() => {
                requestIdRef.current = crypto.randomUUID();
                analyze();
              }}
              disabled={loading}
              className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-forest px-4 py-2 text-xs font-semibold text-white hover:bg-forest/90"
            >
              🔄 {isKannada ? "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ" : isHindi ? "फिर कोशिश करें" : "Retry"}
            </button>
          </div>
        )}

        {result && <div className="card">
          {diagnosisReady ? <>
            {result.severity && <span className={`inline-block rounded-full px-3 py-1 text-xs font-bold mb-2 ${severityColor[result.severity.toLowerCase()] || "bg-leaf-pale text-forest"}`}>{result.severity}</span>}
            {result.crop && <p className="font-semibold text-forest">{result.crop}</p>}
            <p className="text-sm font-semibold">{copy.disease}: {result.disease || (isKannada ? "ಗುರುತಿಸಲಾಗಿಲ್ಲ" : isHindi ? "पहचान नहीं हुई" : "not identified")}</p>
            {result.scientific_name && <p className="text-xs italic">{result.scientific_name}</p>}
            {!!result.evidence?.length && <div className="mt-2"><p className="text-xs font-semibold">{copy.evidence}</p><ul className="list-disc pl-5 text-sm">{result.evidence.map((item, i) => <li key={i}>{item}</li>)}</ul></div>}
            {!!result.organic_treatment?.length && <div className="mt-3 rounded-2xl bg-leaf-pale/60 p-3">
              <p className="text-xs font-semibold text-forest">🌿 {copy.organic}</p>
              <ul className="mt-1 list-disc pl-5 text-sm">{result.organic_treatment.map((item, i) => <li key={i}>{item}</li>)}</ul>
            </div>}
            <div className="mt-3 rounded-2xl bg-saffron-pale/60 p-3">
              <p className="text-xs font-semibold text-[#6E430A]">🧪 {copy.chemical}</p>
              {result.chemical_treatment?.length
                ? <ul className="mt-1 list-disc pl-5 text-sm">{result.chemical_treatment.map((item, i) => <li key={i}>{item}</li>)}</ul>
                : <p className="mt-1 text-sm">{copy.noChemical}</p>}
              {result.chemical_guidance && <p className="mt-2 text-xs text-ink-soft">⚠️ {result.chemical_guidance}</p>}
            </div>
            {!!result.prevention?.length && <div className="mt-3">
              <p className="text-xs font-semibold">🛡️ {copy.prevention}</p>
              <ul className="mt-1 list-disc pl-5 text-sm">{result.prevention.map((item, i) => <li key={i}>{item}</li>)}</ul>
            </div>}
            {!!result.alternatives?.length && <p className="mt-2 text-xs text-ink-soft">{result.alternatives.map((a) => a.name).join(" · ")}</p>}
            <p className="text-[11px] text-ink-soft italic mt-2">{copy.disclaimer}</p>
            <ReportAnswer source="Crop diagnosis" text={[result.crop, result.disease, ...(result.organic_treatment || []), ...(result.chemical_treatment || [])].filter(Boolean).join("; ")} />
          </> : <div className="rounded-2xl bg-saffron-pale p-4">
            <p className="text-sm font-semibold text-[#6E430A]">{result.message || copy.newPhoto}</p>
            {result.next_action && <p className="mt-2 text-sm">{result.next_action}</p>}
            <button onClick={() => fileRef.current?.click()} className="mt-3 rounded-full bg-forest px-4 py-2 text-sm font-semibold text-white">{isKannada ? "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ" : isHindi ? "फिर कोशिश करें" : "Try another photo"}</button>
          </div>}
        </div>}
      </div>

      {history && <section className="card lg:col-span-2">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-forest">{copy.history}</h3>
          {history.length > 0 && <button onClick={() => exportDiagnosisHistory().catch((e) => setNotice(e.message))} className="rounded-full border border-line px-3 py-1.5 text-xs">{copy.exportCsv}</button>}
        </div>
        {history.length === 0 ? <p className="mt-2 text-sm text-ink-soft">{copy.noHistory}</p> : <ul className="mt-2 divide-y divide-line">
          {history.map((h) => <li key={h.id} className="py-2">
            <div className="flex items-start justify-between gap-2">
              <button onClick={() => setOpenId(openId === h.id ? null : h.id)} className="text-left flex-1">
                <div className="text-sm font-semibold">{h.disease || "—"}{h.crop ? ` · ${h.crop}` : ""}</div>
                <div className="text-xs text-ink-soft">{h.created_at ? new Date(h.created_at).toLocaleString() : ""}{h.severity ? ` · ${h.severity}` : ""}</div>
              </button>
              <button onClick={() => { if (window.confirm(copy.confirmDelete)) deleteDiagnosis(h.id).then(loadHistory).catch((e) => setNotice(e.message)); }} className="text-xs text-red-700 px-2 py-1">{copy.del}</button>
            </div>
            {openId === h.id && <div className="mt-2 text-sm space-y-1">
              {!!h.evidence.length && <p><span className="text-xs font-semibold">{copy.evidence}:</span> {h.evidence.join("; ")}</p>}
              {!!h.organic_treatment.length && <p><span className="text-xs font-semibold">{copy.organic}:</span> {h.organic_treatment.join("; ")}</p>}
              {!!h.chemical_treatment.length && <p><span className="text-xs font-semibold">{copy.chemical}:</span> {h.chemical_treatment.join("; ")}</p>}
              {!!h.prevention.length && <p><span className="text-xs font-semibold">{copy.prevention}:</span> {h.prevention.join("; ")}</p>}
              <p className="text-[11px] text-ink-soft italic">{copy.disclaimer}</p>
            </div>}
          </li>)}
        </ul>}
      </section>}
    </div>
  );
}
