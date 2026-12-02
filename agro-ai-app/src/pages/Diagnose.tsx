import { useEffect, useRef, useState } from "react";
import { diagnoseLeaf, getDiagnosisQuota, type DiagnosisQuota, type LeafDiagnosisResult } from "../lib/ai";
import { useApp } from "../lib/AppContext";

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
  useEffect(() => {
    getDiagnosisQuota().then(setQuota).catch(() => setQuota(null));
  }, []);
  const copy = isKannada ? {
    title: "ಸಸ್ಯ ಆರೋಗ್ಯ ಪರಿಶೀಲನೆ", upload: "ನಿಜವಾದ ಸಸ್ಯ ಅಥವಾ ಎಲೆಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ತೆಗೆದುಕೊಳ್ಳಿ / ಅಪ್‌ಲೋಡ್ ಮಾಡಿ",
    ready: "ಫೋಟೋ ಸಿದ್ಧವಾಗಿದೆ — ಬೆಳೆ ಆಯ್ಕೆಮಾಡಿ ಪರಿಶೀಲಿಸಿ", crop: "ಬೆಳೆ (ಐಚ್ಛಿಕ)", analyze: "ಪರಿಶೀಲಿಸಿ", loading: "ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…",
    newPhoto: "ದಯವಿಟ್ಟು ನಿಜವಾದ ಸಸ್ಯ ಅಥವಾ ಬಾಧಿತ ಎಲೆಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ.", disease: "ಸಂಭಾವ್ಯ ಸಮಸ್ಯೆ", evidence: "ಚಿತ್ರದಲ್ಲಿ ಕಂಡ ಲಕ್ಷಣಗಳು",
    organic: "ಸಾವಯವ / ನೈಸರ್ಗಿಕ ಪರಿಹಾರ", chemical: "ರಾಸಾಯನಿಕ ಪರಿಹಾರ", prevention: "ತಡೆಗಟ್ಟುವಿಕೆ", noChemical: "ಈ ಸಮಸ್ಯೆಗೆ ರಾಸಾಯನಿಕ ಸಿಂಪಡಣೆ ಅಗತ್ಯವಿಲ್ಲ ಅಥವಾ ಖಚಿತವಾಗಿಲ್ಲ.",
    disclaimer: "ಒಂದು ಫೋಟೋ ಆಧಾರಿತ AI ಅಂದಾಜು; ತಜ್ಞರ ದೃಢೀಕರಣವಲ್ಲ."
  } : isHindi ? {
    title: "पौधे की सेहत जाँचें", upload: "असली पौधे या पत्ती की साफ़ फोटो लें / अपलोड करें",
    ready: "फोटो तैयार — फसल चुनें और जाँचें", crop: "फसल (वैकल्पिक)", analyze: "जाँचें", loading: "जाँच हो रही है…",
    newPhoto: "कृपया असली पौधे या प्रभावित पत्ती की साफ़ फोटो अपलोड करें.", disease: "संभावित समस्या", evidence: "फोटो में दिखे लक्षण",
    organic: "जैविक / प्राकृतिक उपचार", chemical: "रासायनिक उपचार", prevention: "बचाव", noChemical: "इस समस्या के लिए रासायनिक छिड़काव की ज़रूरत नहीं है या पक्का नहीं है।",
    disclaimer: "एक फोटो पर आधारित AI अनुमान; विशेषज्ञ से पुष्टि नहीं।"
  } : {
    title: "Plant Health Check", upload: "Take or upload a clear photo of the actual plant or leaf",
    ready: "Photo ready — select the crop and analyze", crop: "Crop (optional)", analyze: "Analyze", loading: "Analyzing…",
    newPhoto: "Please upload a clear photograph of the actual plant or affected leaf.", disease: "Possible problem", evidence: "Visible symptoms",
    organic: "Organic / natural treatment", chemical: "Chemical (inorganic) treatment", prevention: "Prevention", noChemical: "No chemical spray is suggested for this problem, or the diagnosis is not certain enough.",
    disclaimer: "AI estimate from one photo; not an expert-confirmed diagnosis."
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
    } catch (err: any) {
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
    <div className="p-4 flex flex-col gap-4 lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:p-8">
      <div className="lg:col-span-2">
        <div className="text-xs text-ink-soft">/diagnose</div>
        <h2 className="text-xl font-semibold text-forest">{copy.title}</h2>
      </div>

      {quota && <section className="lg:col-span-2 rounded-2xl border border-line bg-white p-4 shadow-soft" aria-live="polite">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <strong className="text-sm text-forest">Free Plan — {quota.daily_limit} diagnoses per day</strong>
          <span className="text-sm">Today's diagnosis usage: {quota.successful_diagnoses_used} / {quota.daily_limit}</span>
        </div>
        <p className="mt-1 text-xs text-ink-soft">{quota.remaining_diagnoses} remaining · Resets at {new Date(quota.next_reset_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" })} IST</p>
        {quota.remaining_diagnoses === 0 && <p className="mt-3 rounded-xl bg-saffron-pale p-3 text-sm text-[#6E430A]">You have completed all {quota.daily_limit} free diagnoses for today. Your daily diagnosis limit will reset at midnight IST. Please come back tomorrow.</p>}
      </section>}

      <div className="bg-white rounded-3xl p-4 shadow-soft border border-line lg:grid lg:grid-cols-2 lg:gap-4 lg:p-6">
        <div onClick={() => fileRef.current?.click()} className="border-2 border-dashed border-line rounded-3xl p-7 text-center text-sm text-ink-soft cursor-pointer bg-cream/50 lg:row-start-1">
          {preview ? <img src={preview} alt="Selected plant photo" className="max-h-40 mx-auto rounded-2xl mb-2" /> : copy.upload}
          {preview && <div>{copy.ready}</div>}
        </div>
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" onChange={handleFile} className="hidden" />

        <div className="mt-3 flex gap-2 lg:col-span-2">
          <select value={cropHint} onChange={(e) => setCropHint(e.target.value)} className="flex-1 border border-line rounded-full px-4 py-2.5 text-sm bg-cream">
            {CROPS.map((c) => <option key={c} value={c}>{c || copy.crop}</option>)}
          </select>
          <button onClick={analyze} disabled={!base64 || loading} className="bg-forest text-white rounded-full px-5 py-2.5 text-sm font-semibold disabled:opacity-40">
            {loading ? copy.loading : copy.analyze}
          </button>
        </div>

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

        {result && <div className="mt-4 lg:col-start-2 lg:row-start-1 lg:mt-0">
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
          </> : <div className="rounded-2xl bg-saffron-pale p-4">
            <p className="text-sm font-semibold text-[#6E430A]">{result.message || copy.newPhoto}</p>
            {result.next_action && <p className="mt-2 text-sm">{result.next_action}</p>}
            <button onClick={() => fileRef.current?.click()} className="mt-3 rounded-full bg-forest px-4 py-2 text-sm font-semibold text-white">{isKannada ? "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ" : isHindi ? "फिर कोशिश करें" : "Try another photo"}</button>
          </div>}
        </div>}
      </div>
    </div>
  );
}
